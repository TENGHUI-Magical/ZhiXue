package com.zhixue.diagnosis.service;

import tools.jackson.databind.ObjectMapper;
import cn.dev33.satoken.stp.StpUtil;
import com.baomidou.mybatisplus.core.conditions.query.LambdaQueryWrapper;
import com.zhixue.common.api.ErrorCode;
import com.zhixue.common.exception.BizException;
import com.zhixue.course.entity.KnowledgePoint;
import com.zhixue.course.entity.QuestionBank;
import com.zhixue.course.service.KnowledgePointService;
import com.zhixue.course.service.QuestionBankService;
import com.zhixue.diagnosis.config.AiClientProperties;
import com.zhixue.diagnosis.dto.ExplainRequest;
import com.zhixue.diagnosis.dto.UserKpAgg;
import com.zhixue.diagnosis.entity.AiGenerationLog;
import com.zhixue.diagnosis.entity.PracticeRecord;
import com.zhixue.diagnosis.entity.StudentErrorRecord;
import com.zhixue.diagnosis.mapper.AiGenerationLogMapper;
import com.zhixue.diagnosis.mapper.PracticeRecordMapper;
import jakarta.annotation.PreDestroy;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.core.ParameterizedTypeReference;
import org.springframework.http.MediaType;
import org.springframework.http.codec.ServerSentEvent;
import org.springframework.stereotype.Service;
import org.springframework.web.reactive.function.client.WebClient;
import org.springframework.web.servlet.mvc.method.annotation.SseEmitter;
import reactor.core.publisher.Flux;

import java.time.Duration;
import java.time.LocalDateTime;
import java.time.ZoneId;
import java.time.format.DateTimeFormatter;
import java.util.ArrayList;
import java.util.Comparator;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.Set;
import java.util.UUID;
import java.util.concurrent.ArrayBlockingQueue;
import java.util.concurrent.ScheduledThreadPoolExecutor;
import java.util.concurrent.ThreadPoolExecutor;
import java.util.concurrent.ThreadFactory;
import java.util.concurrent.TimeUnit;
import java.util.concurrent.atomic.AtomicInteger;
import java.util.function.Consumer;

/**
 * RAG 流式讲解网关（契约 V2：POST /api/diagnosis/explain，SSE）。
 * <p>
 * 事件序列：meta → source → delta* →（degraded）→ done / error。
 * 职责边界：Java 只做编排与转发，不直连大模型；模型调用全部在 zhixue-ai。
 * 降级与留痕共用 classifyDegrade，只有未产出正文时才能使用本地模板。
 * 连接治理：15 秒 `: heartbeat` 注释帧；整体 60 秒；客户端断开时取消上游订阅。
 */
@Service
public class RagExplainService {

    private static final Logger log = LoggerFactory.getLogger(RagExplainService.class);
    /** 统一时区口径：缓存时间戳与新鲜度判定不能随 JVM 默认时区漂移（docs/13 B 组） */
    private static final ZoneId ZONE = ZoneId.of("Asia/Shanghai");

    /** 整体超时：契约 5.2 节 */
    private static final long TOTAL_TIMEOUT_MS = 60_000L;

    /** meta.model 暂用 auto；接入模型配置同步后改为真实模型名 */
    static final String META_MODEL = "auto";

    /**
     * 降级级别与模型名常量：与 zhixue-ai/app/services/rag_service.py
     * 的 LEVEL_L2 / LEVEL_L3 / MODEL_LOCAL_TEMPLATE 同口径，任一侧改动必须同步另一侧。
     */
    private static final String LEVEL_L2 = "L2";
    static final String LEVEL_L3 = "L3";
    static final String MODEL_LOCAL_TEMPLATE = "local-template";
    static final String MODEL_UNKNOWN = "unknown";

    /** Prompt 模板版本：必须与 zhixue-ai/app/services/rag_service.py 的 PROMPT_VERSION 一致（单测校验）。 */
    static final String PROMPT_VERSION = "v13";
    private static final int PREREQ_MIN_SAMPLES = 3;

    private static final Set<String> ERROR_TYPES = Set.of(
            "CONCEPT_CONFUSION", "METHOD_MISSING", "STEP_OMISSION",
            "CALCULATION_ERROR", "BOUNDARY_ERROR", "UNCLASSIFIED");

    private static final DateTimeFormatter ID_FORMAT = DateTimeFormatter.ofPattern("yyyyMMddHHmmss");

    private final KnowledgePointService knowledgePointService;
    private final StudentErrorRecordService errorRecordService;
    private final QuestionBankService questionBankService;
    private final AiClientProperties aiClientProperties;
    private final ObjectMapper objectMapper;
    private final AiGenerationLogMapper aiGenerationLogMapper;
    private final ExplainCacheService explainCacheService;
    private final PracticeRecordMapper practiceRecordMapper;
    private final PortraitService portraitService;
    private final MasteryCalculator masteryCalculator;
    private final WebClient webClient;

    record ExplanationContext(String myAnswer, int attemptCount, int wrongCount,
                              PrereqWeakness prereqWeakness) {
    }

    record PrereqWeakness(String kpId, String kpName, double mastery,
                          int sampleCount, String conceptText) {
    }

    private record PrereqCandidate(String kpId, double mastery) {
    }

    /**
     * 降级判定结果。
     *
     * @param level    降级级别；null 表示 L1（主模型完整产出，不写降级级别）
     * @param model    落库 model；L3 本地模板为 local-template，L2 保留实际模型名
     * @param degraded 是否降级
     */
    record DegradeOutcome(String level, String model, boolean degraded) {
    }

    /**
     * 降级口径唯一判定处（与 zhixue-ai/app/services/rag_service.py 的 LEVEL_L2/LEVEL_L3 同口径）。
     * <ul>
     *   <li>L1：主模型完整产出，degrade_level=null，model 为实际模型；</li>
     *   <li>L2：有正文但非 L1 完整产出——备用模型完整产出，或远程流中断/超时截断；
     *       保留实际模型名，degrade_level=L2 即截断/降级标记；</li>
     *   <li>L3：本地模板产出（远程零产出），model=local-template；</li>
     *   <li>零正文且未产出模板（首字节超时、客户端过早断开）：仍记 L3，model 保留实际值
     *       或 unknown，不伪造 local-template。</li>
     * </ul>
     *
     * @param hasContent    已收集正文长度 &gt; 0
     * @param streamBroken  流未正常结束（未收到上游 done / 上游异常 / 整体超时 / 客户端断开）
     * @param signaledLevel 上游 degraded 事件声明的级别（L2/L3），无则 null
     * @param actualModel   当前已知的实际模型名
     * @return 统一的降级判定结果
     */
    static DegradeOutcome classifyDegrade(boolean hasContent, boolean streamBroken,
                                          String signaledLevel, String actualModel) {
        String model = actualModel == null || actualModel.isBlank() ? MODEL_UNKNOWN : actualModel;
        if (LEVEL_L3.equals(signaledLevel)) {
            // 上游已产出本地学习卡，或 Java 自己补齐模板：L3 一律记 local-template
            return new DegradeOutcome(LEVEL_L3, MODEL_LOCAL_TEMPLATE, true);
        }
        if (hasContent) {
            if (streamBroken) {
                // 有正文但流被打断/超时：部分产出，绝不能记成 L3 或 local-template
                return new DegradeOutcome(LEVEL_L2, model, true);
            }
            if (signaledLevel != null && !signaledLevel.isBlank()) {
                // 备用模型完整产出（现有 L2 语义），保留实际模型名
                return new DegradeOutcome(signaledLevel, model, true);
            }
            return new DegradeOutcome(null, model, false);
        }
        return new DegradeOutcome(LEVEL_L3, model, true);
    }

    /** 心跳调度：固定 2 线程，取消的任务及时移除，避免高并发 SSE 下队列堆积 */
    private final ScheduledThreadPoolExecutor heartbeatPool =
            new ScheduledThreadPoolExecutor(2, daemonFactory("sse-heartbeat"));
    /** 降级/留痕线程池：有界队列，队列满时由调用线程执行，保证 SSE 一定收尾 */
    private final ThreadPoolExecutor fallbackPool = new ThreadPoolExecutor(
            2, 8, 60L, TimeUnit.SECONDS,
            new ArrayBlockingQueue<>(100),
            daemonFactory("sse-fallback"),
            new ThreadPoolExecutor.CallerRunsPolicy());

    public RagExplainService(KnowledgePointService knowledgePointService,
                             StudentErrorRecordService errorRecordService,
                             QuestionBankService questionBankService,
                             AiClientProperties aiClientProperties,
                             WebClient aiWebClient,
                             ObjectMapper objectMapper,
                             AiGenerationLogMapper aiGenerationLogMapper,
                             ExplainCacheService explainCacheService,
                             PracticeRecordMapper practiceRecordMapper,
                             PortraitService portraitService,
                             @Value("${mastery.half-life-days:30}") double halfLifeDays) {
        this.knowledgePointService = knowledgePointService;
        this.errorRecordService = errorRecordService;
        this.questionBankService = questionBankService;
        this.aiClientProperties = aiClientProperties;
        this.objectMapper = objectMapper;
        this.aiGenerationLogMapper = aiGenerationLogMapper;
        this.explainCacheService = explainCacheService;
        this.practiceRecordMapper = practiceRecordMapper;
        this.portraitService = portraitService;
        this.masteryCalculator = new MasteryCalculator(halfLifeDays);
        this.webClient = aiWebClient;
        this.heartbeatPool.setRemoveOnCancelPolicy(true);
    }

    /**
     * 在订阅前拒绝无效请求或限流请求，沿用前端的 SSE 错误处理路径。
     *
     * @param code      业务错误码
     * @param message   提示
     * @param retryable 是否可重试
     * @return 已发送 error 并关闭的 SSE 发射器
     */
    public SseEmitter reject(int code, String message, boolean retryable) {
        return new ExplanationEvents(objectMapper, 0L, null, null).reject(code, message, retryable);
    }

    /**
     * 建立 SSE 连接并开始转发讲解。
     *
     * @param request 契约 ExplainRequest；logId 必填且记录须为 CONFIRMED
     * @param traceIdFilterTraceId 由 TraceIdFilter 生成的链路 ID（契约 §1.2）；null 时回退本地生成
     * @return SSE 发射器；知识点不存在或 errorType 非法时先发 error 事件再关闭
     */
    public SseEmitter explain(ExplainRequest request, String traceIdFilterTraceId) {
        // 总耗时包含错题校验和知识点查询，前端与落库使用同一计时起点。
        var events = new ExplanationEvents(objectMapper, TOTAL_TIMEOUT_MS, nextExplainId(), traceIdFilterTraceId);
        StudentErrorRecord record;
        KnowledgePoint kp;
        String errorType;
        try {
            record = errorRecordService.getConfirmed(request.getLogId());
            if (!record.getKpId().equals(request.getKpId())) {
                return events.reject(ErrorCode.PARAM_ERROR.getCode(), "kpId 与错题记录不一致", false);
            }
            errorType = record.getErrorType() == null || record.getErrorType().isBlank()
                    ? request.getErrorType() : record.getErrorType();
            kp = knowledgePointService.getById(record.getKpId());
        } catch (BizException e) {
            return events.reject(e.getErrorCode().getCode(), e.getMessage(), false);
        }
        if (errorType == null || !ERROR_TYPES.contains(errorType)) {
            return events.reject(ErrorCode.PARAM_ERROR.getCode(), "errorType 必须为约定错因或 UNCLASSIFIED", false);
        }
        if (kp == null) return events.reject(ErrorCode.NOT_FOUND.getCode(), "知识点不存在", false);

        long userId = StpUtil.getLoginIdAsLong();
        Consumer<ExplanationStream.Result> audit = result ->
                writeLog(events, userId, request.getLogId(), kp.getKpId(), result);
        if (kp.getConceptText() == null || kp.getConceptText().isBlank()) {
            log.warn("知识点原文缺失，L4 拒绝生成 explainId={} kpId={}", events.explainId, kp.getKpId());
            events.meta(META_MODEL);
            events.source(kp);
            events.error(ErrorCode.AI_TIMEOUT.getCode(), "知识点原文缺失，暂无法生成讲解，请联系教师补全", false);
            audit.accept(new ExplanationStream.Result("", new DegradeOutcome("L4", "none", true),
                    MODEL_UNKNOWN, 0, 0, false));
            events.emitter.complete();
            return events.emitter;
        }

        var question = ExplanationQuestion.of(resolveBankQuestion(record), resolveCacheText(record, request), objectMapper);
        String answerText = question.answer(), cacheText = question.text();
        if (cacheText != null && !cacheText.isBlank() && (answerText == null || answerText.isBlank())) {
            String card = LearningCard.render(kp, errorType, cacheText);
            events.meta(MODEL_LOCAL_TEMPLATE);
            events.source(kp);
            events.send("degraded", Map.of("level", LEVEL_L3, "reason", "缺少标准答案，已切换本地学习卡"));
            log.info("讲解降级 level=L3 reason=no_reference_answer explainId={}", events.explainId);
            return replay(events, kp, card, new DegradeOutcome(LEVEL_L3, MODEL_LOCAL_TEMPLATE, true),
                    PROMPT_VERSION, false, audit);
        }

        var context = buildExplanationContext(userId, record, kp);
        String canonical = canonicalContext(userId, record, kp, errorType, cacheText, answerText, context);
        String cacheKey = explainCacheService.key(PROMPT_VERSION, canonical);
        if (!Boolean.TRUE.equals(request.getForceRefresh())) {
            var cached = explainCacheService.get(cacheKey);
            // 已退回的同一正文不得再次冒充新讲解，即使缓存尚未过期。
            if (cached != null && cached.content() != null && !cached.content().isBlank()
                    && aiGenerationLogMapper.selectReviewedByUserAndLogIds(userId, List.of(record.getLogId()))
                    .stream().noneMatch(row -> "RETURN".equals(row.getReviewResult())
                            && cached.content().equals(row.getContentText()))) {
                events.meta("cache");
                if (cached.sources() != null) cached.sources().forEach(source -> events.send("source", source));
                String text = ExplanationEvents.sanitizePageCitations(cached.content(), kp.getTextbookPage());
                return replay(events, kp, text, new DegradeOutcome(null, "cache", false),
                        cached.promptVersion(), true, audit);
            }
        }

        Map<String, Object> payload = buildUpstreamPayload(
                request, kp, errorType, events.traceId, cacheText, answerText, context);
        Flux<ServerSentEvent<String>> stream = webClient.post()
                .uri("/api/rag/explain")
                .contentType(MediaType.APPLICATION_JSON)
                .accept(MediaType.TEXT_EVENT_STREAM)
                .bodyValue(payload)
                .retrieve()
                .bodyToFlux(new ParameterizedTypeReference<ServerSentEvent<String>>() {
                })
                .timeout(Duration.ofSeconds(aiClientProperties.timeoutSeconds()));
        var relay = new ExplanationStream(events, kp, fallbackPool,
                () -> LearningCard.render(kp, errorType, cacheText),
                result -> saveCache(cacheKey, kp, result), audit);
        relay.start(stream, heartbeatPool);
        return events.emitter;
    }

    /** 本地学习卡与缓存回放都已持有完整正文，无需订阅或启动心跳。 */
    private SseEmitter replay(ExplanationEvents events, KnowledgePoint kp, String text, DegradeOutcome outcome,
                              String version, boolean cached, Consumer<ExplanationStream.Result> audit) {
        events.delta(text);
        events.done(0, cached, text, kp);
        audit.accept(new ExplanationStream.Result(text, outcome, version, 0, 0, false));
        events.emitter.complete();
        return events.emitter;
    }

    private void saveCache(String cacheKey, KnowledgePoint kp, ExplanationStream.Result result) {
        var source = new ExplainCacheService.Source(kp.getKpId(), kp.getTextbookPage(), kp.getName());
        explainCacheService.put(cacheKey, new ExplainCacheService.Cached(result.content(), result.outcome().model(),
                result.version(), List.of(source), LocalDateTime.now(ZONE).toString()));
    }

    /** 题目与答案只读取一次。无关联题或题目失效时保留本地学习卡。 */
    private QuestionBank resolveBankQuestion(StudentErrorRecord record) {
        if (record.getQId() == null || record.getQId().isBlank()) {
            return null;
        }
        try {
            return questionBankService.getById(record.getQId());
        } catch (BizException exc) {
            log.warn("题目答案不可用，有题干时仅提供本地学习卡 logId={} qId={}", record.getLogId(), record.getQId());
            return null;
        }
    }

    /**
     * 解析本轮讲解使用的题干文本：CONFIRMED 记录的 correctedText 优先，空则回退请求 questionText。
     * 该值同时用于缓存键和上游 prompt，保证“生成依据”与“缓存键”一致。
     */
    String resolveCacheText(StudentErrorRecord record, ExplainRequest request) {
        String correctedText = record.getCorrectedText();
        return correctedText == null || correctedText.isBlank()
                ? request.getQuestionText() : correctedText;
    }

    /** 只取该题最近一条作答与聚合计数，不把练习历史明细塞进 Prompt。 */
    ExplanationContext buildExplanationContext(long userId, StudentErrorRecord record, KnowledgePoint kp) {
        String myAnswer = null;
        int attemptCount = 0;
        int wrongCount = 0;
        String qId = record.getQId();
        if (qId != null && !qId.isBlank()) {
            PracticeRecord latest = practiceRecordMapper.selectOne(new LambdaQueryWrapper<PracticeRecord>()
                    .eq(PracticeRecord::getUserId, userId)
                    .eq(PracticeRecord::getQId, qId)
                    .orderByDesc(PracticeRecord::getCreatedAt)
                    .orderByDesc(PracticeRecord::getPracticeId)
                    .last("LIMIT 1"));
            myAnswer = latest == null ? null : latest.getMyAnswer();
            attemptCount = practiceRecordMapper.countByUserAndQid(userId, qId);
            Long wrong = practiceRecordMapper.selectCount(new LambdaQueryWrapper<PracticeRecord>()
                    .eq(PracticeRecord::getUserId, userId)
                    .eq(PracticeRecord::getQId, qId)
                    .eq(PracticeRecord::getIsCorrect, 0));
            wrongCount = Math.toIntExact(wrong);
        }
        return new ExplanationContext(myAnswer, attemptCount, wrongCount,
                weakestPrereq(userId, kp.getKpId()));
    }

    /** 直接先修中只选样本数 >=3 且有错误证据的最低掌握度项，同分按 kpId 保证稳定。 */
    private PrereqWeakness weakestPrereq(long userId, String kpId) {
        List<String> prereqIds = knowledgePointService.prerequisites(kpId);
        if (prereqIds.isEmpty()) {
            return null;
        }
        Map<String, UserKpAgg> aggregates = portraitService.userKpAggregates(userId);
        List<PrereqCandidate> candidates = new ArrayList<>();
        for (String prereqId : prereqIds) {
            UserKpAgg agg = aggregates.get(prereqId);
            if (agg == null || agg.getEvents() == null || agg.getEvents() < PREREQ_MIN_SAMPLES
                    || agg.getErrorCount() == null || agg.getErrorCount() == 0) {
                continue;
            }
            double mastery = masteryCalculator.mastery(
                    agg.getSuccessWeight() == null ? 0.0 : agg.getSuccessWeight(),
                    agg.getSeveritySum() == null ? 0.0 : agg.getSeveritySum());
            candidates.add(new PrereqCandidate(prereqId, mastery));
        }
        if (candidates.isEmpty()) {
            return null;
        }
        candidates.sort(Comparator.comparingDouble(PrereqCandidate::mastery)
                .thenComparing(PrereqCandidate::kpId));
        PrereqCandidate weakest = candidates.get(0);
        KnowledgePoint prereq = knowledgePointService.getById(weakest.kpId());
        if (prereq == null) {
            return null;
        }
        UserKpAgg agg = aggregates.get(weakest.kpId());
        return new PrereqWeakness(prereq.getKpId(),
                prereq.getName() == null ? prereq.getKpId() : prereq.getName(),
                weakest.mastery(), agg.getEvents(), prereq.getConceptText());
    }

    String canonicalContext(long userId, StudentErrorRecord record, KnowledgePoint kp,
                            String errorType, String questionText, String answerText,
                            ExplanationContext context) {
        Map<String, Object> canonical = new LinkedHashMap<>();
        canonical.put("userId", userId);
        canonical.put("logId", record.getLogId());
        canonical.put("courseId", kp.getCourseId() == null ? 1L : kp.getCourseId());
        canonical.put("kpId", kp.getKpId());
        canonical.put("kpName", kp.getName());
        canonical.put("qId", record.getQId());
        canonical.put("errorType", errorType);
        canonical.put("questionText", questionText);
        canonical.put("conceptText", kp.getConceptText());
        canonical.put("misconception", kp.getMisconception());
        canonical.put("textbookPage", kp.getTextbookPage());
        canonical.put("answerText", answerText);
        canonical.put("myAnswer", context.myAnswer());
        canonical.put("attemptCount", context.attemptCount());
        canonical.put("wrongCount", context.wrongCount());
        canonical.put("prereqWeakness", prereqPayload(context.prereqWeakness()));
        return objectMapper.writeValueAsString(canonical);
    }

    private Map<String, Object> prereqPayload(PrereqWeakness weakness) {
        if (weakness == null) {
            return null;
        }
        Map<String, Object> payload = new LinkedHashMap<>();
        payload.put("kpId", weakness.kpId());
        payload.put("kpName", weakness.kpName());
        payload.put("mastery", weakness.mastery());
        payload.put("sampleCount", weakness.sampleCount());
        payload.put("conceptText", weakness.conceptText());
        return payload;
    }

    Map<String, Object> buildUpstreamPayload(ExplainRequest request, KnowledgePoint kp,
                                             String errorType, String traceId,
                                             String questionText, String answerText,
                                             ExplanationContext context) {
        Map<String, Object> payload = new LinkedHashMap<>();
        payload.put("traceId", traceId);
        payload.put("kpId", kp.getKpId());
        payload.put("kpName", kp.getName());
        payload.put("conceptText", kp.getConceptText());
        payload.put("misconception", kp.getMisconception());
        payload.put("textbookPage", kp.getTextbookPage());
        payload.put("questionText", questionText);
        payload.put("myAnswer", context.myAnswer());
        payload.put("attemptCount", context.attemptCount());
        payload.put("wrongCount", context.wrongCount());
        payload.put("prereqWeakness", prereqPayload(context.prereqWeakness()));
        payload.put("answerText", answerText);
        payload.put("errorType", errorType);
        payload.put("courseId", kp.getCourseId() == null ? 1L : kp.getCourseId());
        payload.put("logId", request.getLogId());
        // forceRefresh 只控制本地缓存读取，AI 请求体不接收该字段。
        return payload;
    }

    /** 远端流只在终态投递一次快照，客户端断开时仍保留此前已发送的内容。 */
    private void writeLog(ExplanationEvents events, long userId, String logId, String kpId,
                          ExplanationStream.Result result) {
        String explainId = events.explainId;
        String content = result.content();
        DegradeOutcome outcome = result.outcome();
        long latencyMs = System.currentTimeMillis() - events.start;
        try {
            AiGenerationLog row = new AiGenerationLog();
            row.setExplainId(explainId);
            row.setTraceId(events.traceId);
            row.setUserId(userId);
            row.setLogId(logId);
            row.setScene("RAG");
            row.setModel(outcome.model());
            row.setPromptVersion(result.version());
            row.setIsDegraded(outcome.degraded() ? 1 : 0);
            row.setDegradeLevel(outcome.level());
            row.setLatencyMs((int) Math.min(latencyMs, Integer.MAX_VALUE));
            row.setPromptTokens(result.promptTokens());
            row.setCompletionTokens(result.tokens());
            row.setSourceIds(objectMapper.writeValueAsString(List.of(kpId)));
            if (content.length() > 20000) {
                log.warn("讲解正文超 20000 字符，落库截断 explainId={} length={}",
                        explainId, content.length());
                content = content.substring(0, 20000);
            }
            row.setContentText(content);
            row.setIsBlocked(result.blocked() ? 1 : 0);
            aiGenerationLogMapper.insert(row);
        } catch (Exception e) {
            log.warn("AI 讲解留痕写入失败 explainId={}", explainId, e);
        }
    }

    /** UUID 后缀保证同一秒内并发讲解不撞号（explain_id 无唯一键，靠生成侧避免歧义） */
    private String nextExplainId() {
        return "EX_" + LocalDateTime.now(ZONE).format(ID_FORMAT) + "_"
                + UUID.randomUUID().toString().replace("-", "").substring(0, 8);
    }

    private static ThreadFactory daemonFactory(String name) {
        AtomicInteger sequence = new AtomicInteger();
        return runnable -> {
            Thread thread = new Thread(runnable, name + "-" + sequence.incrementAndGet());
            thread.setDaemon(true);
            return thread;
        };
    }

    @PreDestroy
    void shutdownPools() {
        heartbeatPool.shutdownNow();
        fallbackPool.shutdownNow();
    }
}
