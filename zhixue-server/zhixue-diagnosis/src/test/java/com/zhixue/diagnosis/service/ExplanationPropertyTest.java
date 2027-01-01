package com.zhixue.diagnosis.service;

import com.zhixue.course.entity.KnowledgePoint;
import com.zhixue.diagnosis.config.AiClientProperties;
import com.zhixue.diagnosis.config.AiWebClientConfig;
import com.zhixue.diagnosis.dto.ExplainRequest;
import com.zhixue.diagnosis.entity.StudentErrorRecord;
import org.junit.jupiter.api.AfterEach;
import org.junit.jupiter.api.Test;
import tools.jackson.databind.ObjectMapper;

import java.util.HashSet;
import java.util.List;
import java.util.Set;
import java.util.stream.Collectors;
import java.util.stream.IntStream;

import static org.junit.jupiter.api.Assertions.*;

class ExplanationPropertyTest {
    private final ObjectMapper json = new ObjectMapper();
    private final ExplainCacheService cache = new ExplainCacheService(null, json);
    private final AiClientProperties ai = new AiClientProperties("http://127.0.0.1:1", 1, "");
    private final RagExplainService service = new RagExplainService(null, null, null,
            ai, new AiWebClientConfig(ai).aiWebClient(), json, null, cache, null, null, 30);

    @AfterEach
    void close() {
        service.shutdownPools();
    }

    @Test
    void rangesAreOrderIndependentBoundedAndLocalToEachCitation() {
        for (int first : new int[]{1, 12, 300, 9100}) {
            for (int count : new int[]{1, 2, 17, 499, 500, 501, 700}) {
                int last = first + count - 1;
                Set<Integer> expected = count > 500 ? Set.of()
                        : IntStream.rangeClosed(first, last).boxed().collect(Collectors.toSet());
                assertEquals(expected, ExplanationEvents.pageNumbers("P" + first + "-" + last));
                assertEquals(expected, ExplanationEvents.pageNumbers("第" + last + "-" + first + "页"));
            }
        }
        for (String digits : List.of("10000", "999999", "2147483647", "9".repeat(30))) {
            for (String range : List.of(digits, "1-" + digits, digits + "-2")) {
                assertEquals(Set.of(12), ExplanationEvents.pageNumbers("KP0201 P12 和 P" + range), range);
            }
        }
    }

    @Test
    void partialRemoteOutputNeverBecomesALocalTemplate() {
        for (String model : List.of("main", "fallback", "m-27")) {
            for (boolean broken : List.of(false, true)) {
                for (String signal : new String[]{null, "", "L2"}) {
                    boolean degraded = broken || "L2".equals(signal);
                    assertEquals(new RagExplainService.DegradeOutcome(degraded ? "L2" : null, model, degraded),
                            RagExplainService.classifyDegrade(true, broken, signal, model));
                }
                for (boolean content : List.of(false, true)) {
                    assertEquals(new RagExplainService.DegradeOutcome("L3", "local-template", true),
                            RagExplainService.classifyDegrade(content, broken, "L3", model));
                }
            }
        }
    }

    @Test
    void cacheAndUpstreamUseTheSameConfirmedEvidenceAndExcludeTransportFlags() {
        // fd573ea / e29347c / 4f6ca89。每次只改变一项语义输入，重试和强刷不改变身份。
        var record = new StudentErrorRecord();
        var kp = new KnowledgePoint();
        kp.setKpId("K");
        var req = new ExplainRequest();
        req.setQuestionText("请求原文");
        var keys = new HashSet<String>();
        for (String correction : List.of(" ", "已核对", "甲\n乙", "更正\"题干")) {
            record.setCorrectedText(correction);
            String text = service.resolveCacheText(record, req);
            assertEquals(correction.isBlank() ? "请求原文" : correction, text);
            for (String name : List.of("关系模型", "关系模型（修订）")) {
                kp.setName(name);
                for (String answer : List.of("A", "B")) {
                    for (String attempt : List.of("C", "D")) {
                        var ctx = new RagExplainService.ExplanationContext(attempt, 2, 1, null);
                        for (long user : List.of(1L, 2L)) {
                            String canonical = service.canonicalContext(user, record, kp, "UNCLASSIFIED", text, answer, ctx);
                            for (String version : List.of("v2", "v3", "v4")) {
                                String key = cache.key(version, canonical);
                                assertTrue(keys.add(key), canonical);
                                assertTrue(key.matches("zhixue:explain:cache:" + version + ":[0-9a-f]{64}"));
                            }
                            for (boolean force : List.of(false, true)) {
                                req.setForceRefresh(force);
                                var payload = service.buildUpstreamPayload(req, kp, "UNCLASSIFIED", "t-" + user,
                                        text, answer, ctx);
                                assertFalse(payload.containsKey("forceRefresh"));
                                assertEquals("t-" + user, payload.get("traceId"));
                                assertEquals(answer, payload.get("answerText"));
                                assertEquals(text, payload.get("questionText"));
                                assertEquals(attempt, payload.get("myAnswer"));
                                var tree = json.readTree(canonical);
                                for (String field : List.of("questionText", "kpName", "answerText", "myAnswer", "errorType")) {
                                    assertEquals(tree.get(field).asString(), payload.get(field), field);
                                }
                            }
                        }
                    }
                }
            }
        }
    }
}
