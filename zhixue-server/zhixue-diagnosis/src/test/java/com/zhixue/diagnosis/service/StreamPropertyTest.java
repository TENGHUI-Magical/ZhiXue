package com.zhixue.diagnosis.service;

import cn.dev33.satoken.stp.StpUtil;
import com.sun.net.httpserver.HttpServer;
import com.zhixue.course.entity.KnowledgePoint;
import com.zhixue.course.entity.QuestionBank;
import com.zhixue.course.service.KnowledgePointService;
import com.zhixue.course.service.QuestionBankService;
import com.zhixue.diagnosis.config.AiClientProperties;
import com.zhixue.diagnosis.controller.DiagnosisController;
import com.zhixue.diagnosis.entity.StudentErrorRecord;
import com.zhixue.diagnosis.mapper.AiGenerationLogMapper;
import com.zhixue.diagnosis.mapper.PracticeRecordMapper;
import org.junit.jupiter.api.AfterEach;
import org.junit.jupiter.api.Test;
import org.springframework.http.MediaType;
import org.springframework.test.util.ReflectionTestUtils;
import org.springframework.test.web.servlet.MockMvc;
import org.springframework.test.web.servlet.setup.MockMvcBuilders;
import tools.jackson.databind.ObjectMapper;

import java.net.InetSocketAddress;
import java.nio.charset.StandardCharsets;
import java.util.List;
import java.util.concurrent.CountDownLatch;
import java.util.concurrent.ScheduledFuture;
import java.util.concurrent.ScheduledThreadPoolExecutor;
import java.util.concurrent.TimeUnit;
import java.util.concurrent.atomic.AtomicReference;

import static org.assertj.core.api.Assertions.assertThat;
import static org.junit.jupiter.api.Assertions.*;
import static org.mockito.ArgumentMatchers.*;
import static org.mockito.Mockito.*;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.asyncDispatch;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.post;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.request;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.status;

class StreamPropertyTest {
    private final QuestionBank question = new QuestionBank();
    private final StudentErrorRecord record = new StudentErrorRecord();
    private final ExplainCacheService cache = mock(ExplainCacheService.class);
    private RagExplainService service;

    private MockMvc mvc(int port) {
        var points = mock(KnowledgePointService.class);
        var errors = mock(StudentErrorRecordService.class);
        var bank = mock(QuestionBankService.class);
        var limiter = mock(ExplainRateLimiter.class);
        var kp = new KnowledgePoint();
        kp.setKpId("KP0201");
        kp.setName("关系模型");
        kp.setConceptText("筛选时核对边界和条件");
        kp.setTextbookPage("P34");
        record.setKpId(kp.getKpId());
        record.setLogId("EL_1");
        record.setCorrectedText("查询金额不低于 200 的记录");
        record.setErrorType("BOUNDARY_ERROR");
        when(points.getById("KP0201")).thenReturn(kp);
        when(errors.getConfirmed("EL_1")).thenReturn(record);
        when(bank.getById("Q")).thenReturn(question);
        when(limiter.acquire(2L)).thenReturn(new ExplainRateLimiter.Decision(true, 0L));
        var client = new AiClientProperties("http://127.0.0.1:" + port, 10, "fixture");
        service = new RagExplainService(points, errors, bank, client, new ObjectMapper(),
                mock(AiGenerationLogMapper.class), cache, mock(PracticeRecordMapper.class), mock(PortraitService.class), 30);
        var controller = new DiagnosisController(mock(KpMappingService.class), service,
                mock(RecommendationService.class), mock(OcrService.class), limiter, mock(ExplainQueryService.class));
        return MockMvcBuilders.standaloneSetup(controller).build();
    }

    @AfterEach
    void close() {
        if (service != null) service.shutdownPools();
    }

    private String explain(MockMvc mvc, Runnable pending) throws Exception {
        try (var stp = mockStatic(StpUtil.class)) {
            stp.when(StpUtil::getLoginIdAsLong).thenReturn(2L);
            var result = mvc.perform(post("/api/diagnosis/explain").contentType(MediaType.APPLICATION_JSON)
                    .content("""
                            {"logId":"EL_1","kpId":"KP0201","errorType":"CONCEPT_CONFUSION","questionText":"原始问题"}
                            """)).andExpect(request().asyncStarted()).andReturn();
            pending.run();
            return mvc.perform(asyncDispatch(result)).andExpect(status().isOk()).andReturn()
                    .getResponse().getContentAsString(StandardCharsets.UTF_8);
        }
    }

    @Test
    void unavailableUpstreamYieldsOneLocalCardEvenForUnlinkedOrBlankReferences() throws Exception {
        var server = HttpServer.create(new InetSocketAddress("127.0.0.1", 0), 0);
        server.createContext("/api/rag/explain", exchange -> {
            try (exchange) {
                exchange.getRequestBody().readAllBytes();
                exchange.sendResponseHeaders(503, -1);
            }
        });
        server.start();
        try {
            var mvc = mvc(server.getAddress().getPort());
            for (String id : new String[]{null, "", "Q"}) {
                for (String answer : new String[]{null, "", " ", "\n"}) {
                    record.setQId(id);
                    question.setAnswerText(answer);
                    var body = explain(mvc, () -> {});
                    assertThat(body).containsSubsequence("event:degraded", "L3", "event:delta",
                            "【学习卡】", "关系模型", "P34", "event:done").doesNotContain("event:error");
                    assertEquals(1, body.lines().filter("event:done"::equals).count(), body);
                    assertEquals(1, body.lines().filter("event:delta"::equals).count(), body);
                }
            }
        } finally {
            server.stop(0);
        }
    }

    @Test
    void anyNumberOfHeartbeatTicksBeforeTheFirstDeltaPreservesTheStream() throws Exception {
        // 仅手动触发已注册的定时回调。真实 TCP、WebClient、SseEmitter 和 MVC 协商保持不变。
        var server = HttpServer.create(new InetSocketAddress("127.0.0.1", 0), 0);
        var tick = new AtomicReference<Runnable>();
        var started = new AtomicReference<CountDownLatch>();
        var release = new AtomicReference<CountDownLatch>();
        var timer = mock(ScheduledThreadPoolExecutor.class);
        doAnswer(invocation -> {
            tick.set(invocation.getArgument(0));
            return mock(ScheduledFuture.class);
        }).when(timer).scheduleAtFixedRate(any(Runnable.class), anyLong(), anyLong(), any(TimeUnit.class));
        var mvc = mvc(server.getAddress().getPort());
        ReflectionTestUtils.setField(service, "heartbeatPool", timer);
        record.setQId("Q");
        question.setAnswerText("B");
        server.createContext("/api/rag/explain", exchange -> {
            try (exchange) {
                exchange.getRequestBody().readAllBytes();
                exchange.getResponseHeaders().set("Content-Type", "text/event-stream; charset=utf-8");
                exchange.sendResponseHeaders(200, 0);
                started.get().countDown();
                if (!release.get().await(8, TimeUnit.SECONDS)) return;
                exchange.getResponseBody().write("""
                        event: chunk
                        data: {"content":"流式正文"}

                        event: done
                        data: {"degraded":false,"blocked":false,"modelUsed":"fixture","tokens":3}

                        """.getBytes(StandardCharsets.UTF_8));
            } catch (InterruptedException interrupted) {
                Thread.currentThread().interrupt();
            }
        });
        server.start();
        try {
            for (int count : List.of(0, 1, 2, 7)) {
                started.set(new CountDownLatch(1));
                release.set(new CountDownLatch(1));
                tick.set(null);
                String body = explain(mvc, () -> {
                    try {
                        assertTrue(started.get().await(6, TimeUnit.SECONDS), "讲解未抵达模拟上游");
                        assertNotNull(tick.get());
                        for (int i = 0; i < count; i++) tick.get().run();
                    } catch (InterruptedException e) {
                        Thread.currentThread().interrupt();
                        fail(e);
                    } finally {
                        release.get().countDown();
                    }
                });
                assertEquals(count, body.lines().filter(line -> line.matches(":\\s*heartbeat")).count(), body);
                assertThat(body).containsSubsequence("event:meta", "event:source", "event:delta", "流式正文", "event:done")
                        .doesNotContain("event:error", "event:degraded");
                assertEquals(1, body.lines().filter("event:done"::equals).count());
            }
        } finally {
            server.stop(0);
        }
    }
}
