package com.zhixue.diagnosis.service;

import com.zhixue.common.api.ErrorCode;
import com.zhixue.course.entity.KnowledgePoint;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.http.codec.ServerSentEvent;
import reactor.core.Disposable;
import reactor.core.publisher.Flux;

import java.util.HashSet;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.Set;
import java.util.concurrent.Executor;
import java.util.concurrent.ScheduledExecutorService;
import java.util.concurrent.ScheduledFuture;
import java.util.concurrent.TimeUnit;
import java.util.function.Consumer;
import java.util.function.Supplier;

import static com.zhixue.diagnosis.service.RagExplainService.*;

/**
 * 每次请求持有一个转发器。上游事件按序到达，容器超时、断连和工作线程可同时要求结束。
 * 只有第一个结束原因能接管正文、释放订阅和生成留痕，后续回调不再修改这次结果。
 */
final class ExplanationStream {
    private static final Logger log = LoggerFactory.getLogger(ExplanationStream.class);
    private static final long HEARTBEAT_SECONDS = 15L;

    private enum End { COMPLETE, FAILURE, ERROR_FRAME, BLOCKED, TIMEOUT, DOWNSTREAM_ERROR, DISCONNECT }

    /** 异步写日志前冻结正文及用量，避免日志线程读到另一个时刻的状态。 */
    record Result(String content, DegradeOutcome outcome, String version,
                  int promptTokens, int tokens, boolean blocked) {}

    private final ExplanationEvents events;
    private final KnowledgePoint kp;
    private final Executor worker;
    private final Supplier<String> localCard;
    private final Consumer<Result> save;
    private final Consumer<Result> audit;
    private final StringBuilder content = new StringBuilder();
    private final Set<String> sources = new HashSet<>();
    private String model = MODEL_UNKNOWN;
    private String version = MODEL_UNKNOWN;
    private String level;
    private int tokens;
    private int promptTokens;
    private boolean receivedDone;
    private boolean signaled;
    private boolean degraded;
    private boolean blocked;
    private volatile boolean closed;
    private ScheduledFuture<?> heartbeat;
    private Disposable subscription;

    ExplanationStream(ExplanationEvents events, KnowledgePoint kp, Executor worker,
                      Supplier<String> localCard, Consumer<Result> save, Consumer<Result> audit) {
        this.events = events;
        this.kp = kp;
        this.worker = worker;
        this.localCard = localCard;
        this.save = save;
        this.audit = audit;
        sources.add(kp.getKpId());
    }

    void start(Flux<ServerSentEvent<String>> stream, ScheduledExecutorService timer) {
        heartbeat = timer.scheduleAtFixedRate(this::heartbeat, HEARTBEAT_SECONDS, HEARTBEAT_SECONDS, TimeUnit.SECONDS);
        events.emitter.onCompletion(() -> finish(End.DISCONNECT, null));
        events.emitter.onError(error -> finish(End.DOWNSTREAM_ERROR, null));
        events.emitter.onTimeout(() -> finish(End.TIMEOUT, null));
        events.meta(META_MODEL);
        events.source(kp);
        Disposable handle = stream.subscribe(this::accept, error -> {
            Throwable cause = error.getCause() == null ? error : error.getCause();
            log.warn("讲解上游中断 explainId={} type={}", events.explainId, cause.getClass().getSimpleName());
            worker.execute(() -> finish(End.FAILURE, null));
        }, () -> {
            if (needsCard()) worker.execute(() -> finish(End.COMPLETE, null));
            else finish(End.COMPLETE, null);
        });
        // 同步结束或订阅尚未返回时就断开，必须由注册方补做释放。
        synchronized (this) {
            if (!closed) {
                subscription = handle;
                return;
            }
        }
        handle.dispose();
    }

    private synchronized boolean needsCard() {
        return !closed && !blocked && content.isEmpty();
    }

    private void heartbeat() {
        synchronized (events.emitter) {
            if (!closed) events.heartbeat();
        }
    }

    private void accept(ServerSentEvent<String> frame) {
        String name = frame.event();
        if (name == null) return;
        if ("error".equals(name)) {
            finish(End.ERROR_FRAME, frame.data());
            return;
        }
        var data = events.decode(frame.data());
        Runnable send;
        synchronized (this) {
            if (closed) return;
            switch (name) {
                case "meta" -> {
                    String actual = string(data.get("model"), META_MODEL);
                    if (!META_MODEL.equals(actual)) model = actual;
                    send = () -> sources(data);
                }
                case "chunk" -> {
                    String text = data.get("content") == null ? "" : data.get("content").toString();
                    if (text.isEmpty()) return;
                    content.append(text);
                    send = () -> events.delta(text);
                }
                case "degraded" -> {
                    degraded = signaled = true;
                    level = string(data.get("level"), level);
                    model = string(data.get("modelUsed"), model);
                    Map<String, Object> info = new LinkedHashMap<>();
                    info.put("level", level);
                    if (data.get("reason") != null) info.put("reason", data.get("reason").toString());
                    send = () -> events.send("degraded", info);
                }
                case "done" -> {
                    receivedDone = true;
                    tokens = count(data.get("tokens"));
                    promptTokens = count(data.get("promptTokens"));
                    model = string(data.get("modelUsed"), model);
                    version = string(data.get("promptVersion"), version);
                    degraded |= Boolean.TRUE.equals(data.get("degraded"));
                    if (!Boolean.TRUE.equals(data.get("blocked"))) return;
                    blocked = true;
                    send = null;
                }
                default -> { return; }
            }
        }
        if (send == null) {
            finish(End.BLOCKED, null);
            return;
        }
        // 慢客户端可能阻塞发送。仅对帧排序，绝不能持有状态锁等待网络。
        synchronized (events.emitter) {
            if (!closed) send.run();
        }
    }

    private void sources(Map<String, Object> data) {
        if (!(data.get("sources") instanceof List<?> list)) return;
        for (Object item : list) {
            if (closed) return;
            if (!(item instanceof Map<?, ?> source)) continue;
            String id = string(source.get("kpId"), null);
            if (id == null || !sources.add(id)) continue;
            Map<String, Object> out = new LinkedHashMap<>();
            out.put("kpId", id);
            out.put("title", source.get("name"));
            out.put("textbookPage", ExplanationEvents.pageFromRef(source.get("ref")));
            events.send("source", out);
        }
    }

    private void finish(End end, String errorFrame) {
        synchronized (this) {
            if (closed) return;
            closed = true;
        }
        // 取消订阅和下游 I/O 可触发完成回调，必须在状态锁外执行。
        heartbeat.cancel(false);
        try {
            if (subscription != null) subscription.dispose();
        } catch (RuntimeException e) {
            log.warn("取消讲解订阅失败 explainId={}", events.explainId, e);
        }
        boolean broken = !receivedDone || content.isEmpty() || (end != End.COMPLETE && end != End.DISCONNECT);
        boolean emitDone = end == End.COMPLETE || end == End.FAILURE;
        if (end == End.ERROR_FRAME) {
            blocked |= count(events.decode(errorFrame).get("code")) == ErrorCode.CONTENT_BLOCKED.getCode();
        }
        // 合规拦截优先于重试和学习卡，不能用本地内容绕过上游判定。
        if (blocked) content.setLength(0);
        boolean card = emitDone && !blocked && content.isEmpty();
        if (card) {
            log.warn("讲解降级 level=L3 reason=empty_upstream explainId={}", events.explainId);
            level = LEVEL_L3;
        }
        DegradeOutcome outcome = blocked ? new DegradeOutcome(null, model, false)
                : classifyDegrade(!content.isEmpty(), broken, level, model);
        Result result = null;
        try {
            String text = card ? localCard.get() : content.toString();
            result = new Result(text, outcome, version, promptTokens, tokens, blocked);
            if (end == End.DISCONNECT || end == End.DOWNSTREAM_ERROR) return;
            if (end == End.ERROR_FRAME) {
                events.sendRaw("error", errorFrame);
            } else if (blocked) {
                events.error(ErrorCode.CONTENT_BLOCKED.getCode(), ErrorCode.CONTENT_BLOCKED.getMsg(), false);
            } else if (emitDone) {
                if (broken && !signaled) {
                    events.send("degraded", Map.of("level", outcome.level(),
                            "reason", card ? "AI 服务不可用，已切换本地学习卡" : "上游流中断，已返回部分内容"));
                }
                if (card) events.delta(text);
                if (!broken && !degraded && PROMPT_VERSION.equals(version)) {
                    save.accept(result);
                }
                events.done(end == End.FAILURE ? 0 : tokens, false, text, kp);
            } else {
                events.error(ErrorCode.AI_TIMEOUT.getCode(), "讲解超时，请重试", true);
            }
            events.emitter.complete();
        } catch (Exception e) {
            log.warn("结束讲解失败 explainId={}", events.explainId, e);
            events.emitter.completeWithError(e);
        } finally {
            Result snapshot = result != null ? result : new Result(content.toString(), outcome, version, promptTokens, tokens, blocked);
            worker.execute(() -> audit.accept(snapshot));
        }
    }

    private static String string(Object value, String fallback) {
        return value == null || value.toString().isBlank() ? fallback : value.toString();
    }

    private static int count(Object value) {
        if (value instanceof Number number) return number.intValue();
        try {
            return Integer.parseInt(String.valueOf(value));
        } catch (NumberFormatException ignored) {
            return 0;
        }
    }
}
