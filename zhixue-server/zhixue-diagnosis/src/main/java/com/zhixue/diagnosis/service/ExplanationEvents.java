package com.zhixue.diagnosis.service;

import com.zhixue.course.entity.KnowledgePoint;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.http.MediaType;
import org.springframework.web.servlet.mvc.method.annotation.SseEmitter;
import tools.jackson.core.type.TypeReference;
import tools.jackson.databind.ObjectMapper;

import java.util.HashSet;
import java.util.LinkedHashMap;
import java.util.Map;
import java.util.Set;
import java.util.regex.Matcher;
import java.util.regex.Pattern;

/** 单次讲解的协议适配。只处理帧格式、结构化正文及引用，不决定降级和缓存。 */
final class ExplanationEvents {
    private static final Logger log = LoggerFactory.getLogger(ExplanationEvents.class);
    private static final TypeReference<Map<String, Object>> JSON_OBJECT = new TypeReference<>() {};
    private static final Pattern SECTION_PATTERN = Pattern.compile(
            "\\A\\s*【错因定位】\\s*(.*?)\\s*【完整讲解】\\s*(.*?)\\s*【自查】\\s*(.*?)\\s*\\z",
            Pattern.DOTALL);

    private static final Pattern PAGE_CITATION = Pattern.compile(
            "(?<![A-Za-z0-9])P\\s*(\\d+)(?:\\s*[—–-]\\s*(\\d+))?"
                    + "|第\\s*(\\d+)(?:\\s*[—–-]\\s*(\\d+))?\\s*页",
            Pattern.CASE_INSENSITIVE);

    /** 教材页码上限位数：4 位（9999 页）足够覆盖任何教材，更长数字串按脏数据忽略。 */
    private static final int MAX_PAGE_DIGITS = 4;

    /** 单条引用区间上限：500 页；超过视为脏数据，防止数亿级区间撑爆内存或长时间占满 CPU。 */
    private static final int MAX_PAGE_SPAN = 500;

    /** SSE 帧显式 UTF-8：TEXT_PLAIN 默认 ISO-8859-1 会把中文写成问号 */
    private static final MediaType TEXT_PLAIN_UTF8 =
            MediaType.parseMediaType("text/plain;charset=UTF-8");

    final SseEmitter emitter;
    final String explainId;
    final String traceId;
    final long start = System.currentTimeMillis();
    private final ObjectMapper mapper;

    ExplanationEvents(ObjectMapper mapper, long timeout, String explainId, String traceId) {
        this.emitter = new SseEmitter(timeout);
        this.mapper = mapper;
        this.explainId = explainId;
        this.traceId = traceId != null ? traceId : "t-" + explainId;
    }

    /** 一个事件只解码一次。JSON null 和畸形元数据都不能中断后续有效的正文。 */
    Map<String, Object> decode(String data) {
        if (data == null || data.isBlank()) return Map.of();
        try {
            var value = mapper.readValue(data, JSON_OBJECT);
            return value == null ? Map.of() : value;
        } catch (Exception e) {
            log.debug("上游事件格式异常 explainId={} type={}", explainId, e.getClass().getSimpleName());
            return Map.of();
        }
    }

    void meta(String model) {
        Map<String, Object> meta = new LinkedHashMap<>();
        meta.put("explainId", explainId);
        meta.put("traceId", traceId);
        meta.put("model", model);
        meta.put("degraded", false);
        send("meta", meta);
    }

    void source(KnowledgePoint kp) {
        send("source", new ExplainCacheService.Source(kp.getKpId(), kp.getTextbookPage(), kp.getName()));
    }

    void delta(String text) {
        send("delta", Map.of("text", text));
    }

    SseEmitter reject(int code, String message, boolean retryable) {
        error(code, message, retryable);
        emitter.complete();
        return emitter;
    }

    void error(int code, String message, boolean retryable) {
        Map<String, Object> error = new LinkedHashMap<>();
        error.put("code", code);
        error.put("message", message);
        error.put("retryable", retryable);
        send("error", error);
    }

    void done(int tokens, boolean cached, String content, KnowledgePoint kp) {
        Map<String, Object> done = new LinkedHashMap<>();
        done.put("explainId", explainId);
        done.put("latencyMs", System.currentTimeMillis() - start);
        done.put("tokens", tokens);
        if (cached) {
            done.put("cached", true);
        }
        done.putAll(structuredOutput(content, kp));
        send("done", done);
    }

    /** 正常讲解返回三段字段；学习卡返回定位、页码、最多三条误区与练习提示。 */
    static Map<String, Object> structuredOutput(String content, KnowledgePoint kp) {
        Map<String, Object> output = new LinkedHashMap<>();
        if (content == null) {
            return output;
        }
        if (content.strip().startsWith("【学习卡】")) {
            Map<String, Object> card = new LinkedHashMap<>();
            card.put("kpName", kp.getName() == null ? kp.getKpId() : kp.getName());
            card.put("textbookPage", kp.getTextbookPage() == null ? "页码待确认" : kp.getTextbookPage());
            card.put("misconceptions", LearningCard.mistakes(kp.getMisconception()));
            card.put("practiceHint", LearningCard.hintFrom(content));
            output.put("learningCard", card);
            return output;
        }
        Matcher matcher = SECTION_PATTERN.matcher(content);
        if (!matcher.matches()) {
            return output;
        }
        Map<String, Object> sections = new LinkedHashMap<>();
        sections.put("errorLocation", matcher.group(1).trim());
        sections.put("explanation", matcher.group(2).trim());
        sections.put("selfCheck", matcher.group(3).trim());
        if (sections.values().stream().allMatch(value -> !String.valueOf(value).isBlank())) {
            output.put("sections", sections);
        }
        return output;
    }

    /** 缓存整文回放前按当前知识点页码白名单清洗，避免旧缓存绕过 AI 侧校验。 */
    static String sanitizePageCitations(String content, String textbookPage) {
        if (content == null || content.isEmpty()) {
            return content;
        }
        Set<Integer> allowed = pageNumbers(textbookPage);
        Matcher matcher = PAGE_CITATION.matcher(content);
        StringBuilder out = new StringBuilder();
        while (matcher.find()) {
            if (!allowed.containsAll(pageNumbers(matcher.group()))) {
                int pos = matcher.start();
                String replacement = content.startsWith("教材", pos - 2) || content.startsWith("》", pos - 1)
                        ? "相关章节" : "教材相关章节";
                matcher.appendReplacement(out, replacement);
            }
        }
        matcher.appendTail(out);
        return out.toString();
    }

    /** 解析引用页码（包级可见，便于单测覆盖脏数据边界）。 */
    static Set<Integer> pageNumbers(String text) {
        Set<Integer> pages = new HashSet<>();
        if (text == null) {
            return pages;
        }
        Matcher matcher = PAGE_CITATION.matcher(text);
        while (matcher.find()) {
            String startValue = matcher.group(1) != null ? matcher.group(1) : matcher.group(3);
            String endValue = matcher.group(2) != null ? matcher.group(2) : matcher.group(4);
            // 缓存正文与教材页码都不是受控输入：先按位数筛掉超长数字串，
            // 否则裸 parseInt 抛 NumberFormatException 会直接打挂讲解接口。
            if (!isPageNumber(startValue) || (endValue != null && !isPageNumber(endValue))) {
                continue;
            }
            // 全部转 long 计算，避免 int 自增在上界 Integer.MAX_VALUE 处回绕造成死循环。
            long start = Long.parseLong(startValue);
            long end = endValue == null ? start : Long.parseLong(endValue);
            long lo = Math.min(start, end);
            long hi = Math.max(start, end);
            // 单条引用区间超过阈值视为脏数据并忽略整段：正常教材引用远小于该跨度，
            // 不设上限时 1—20 亿的区间会向 HashSet 塞数亿整数（OOM）或长时间占满 CPU。
            if (hi - lo + 1 > MAX_PAGE_SPAN) {
                log.warn("讲解页码引用区间异常，已忽略 text={}", matcher.group());
                continue;
            }
            for (long page = lo; page <= hi; page++) {
                pages.add((int) page);
            }
        }
        return pages;
    }

    /** 教材页码最多 4 位（9999 页）；超长数字串不是页码，按脏数据拒绝。 */
    private static boolean isPageNumber(String value) {
        return value != null && value.length() <= MAX_PAGE_DIGITS;
    }

    /** 上游 ref 形如「《数据库系统概论（第6版）》P38」，只取页码部分回给前端。 */
    static String pageFromRef(Object ref) {
        if (ref == null) {
            return null;
        }
        String text = String.valueOf(ref);
        int index = text.lastIndexOf('》');
        return index >= 0 ? text.substring(index + 1).trim() : text;
    }

    /** 发送对象并按 JSON 序列化；任何 IO 异常都不能影响后续事件。 */
    void send(String event, Object data) {
        try {
            String json = mapper.writeValueAsString(data);
            sendRaw(event, json);
        } catch (Exception e) {
            log.debug("SSE 序列化失败：{}", e.toString());
        }
    }

    void sendRaw(String event, String data) {
        try {
            synchronized (emitter) {
                emitter.send(SseEmitter.event().name(event).data(data, TEXT_PLAIN_UTF8));
            }
        } catch (Exception e) {
            log.debug("SSE 发送失败（客户端可能已断开）：{}", e.toString());
        }
    }

    /** 契约 5.2：心跳是注释帧 `: heartbeat`，不是 event/data */
    void heartbeat() {
        try {
            synchronized (emitter) {
                emitter.send(SseEmitter.event().comment("heartbeat"));
            }
        } catch (Exception e) {
            log.debug("SSE 心跳发送失败：{}", e.toString());
        }
    }

}
