package com.zhixue.diagnosis.service;

import com.sun.net.httpserver.HttpServer;
import com.zhixue.course.dto.KpMatchProfile;
import com.zhixue.diagnosis.config.AiClientProperties;
import org.junit.jupiter.api.AfterEach;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;
import org.slf4j.MDC;
import org.springframework.web.reactive.function.client.WebClient;

import java.io.IOException;
import java.net.InetSocketAddress;
import java.nio.charset.StandardCharsets;
import java.util.List;
import java.util.Map;
import java.util.Optional;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertTrue;

class AiMappingRankClientTest {

    private HttpServer server;
    private volatile String responseBody;
    private volatile int responseStatus;
    private volatile long responseDelayMillis;
    private volatile String requestBody;
    private volatile String internalToken;
    private volatile String traceId;

    @BeforeEach
    void startServer() throws IOException {
        responseBody = "{\"mode\":\"bge\",\"scores\":[{\"kpId\":\"KP0201\",\"score\":0.81}]}";
        responseStatus = 200;
        server = HttpServer.create(new InetSocketAddress("127.0.0.1", 0), 0);
        server.createContext("/api/rag/map-rank", exchange -> {
            requestBody = new String(exchange.getRequestBody().readAllBytes(), StandardCharsets.UTF_8);
            internalToken = exchange.getRequestHeaders().getFirst("X-Internal-Token");
            traceId = exchange.getRequestHeaders().getFirst("X-Trace-Id");
            if (responseDelayMillis > 0) {
                try {
                    Thread.sleep(responseDelayMillis);
                } catch (InterruptedException interrupted) {
                    Thread.currentThread().interrupt();
                    exchange.close();
                    return;
                }
            }
            byte[] body = responseBody.getBytes(StandardCharsets.UTF_8);
            exchange.getResponseHeaders().set("Content-Type", "application/json");
            try {
                exchange.sendResponseHeaders(responseStatus, body.length);
                exchange.getResponseBody().write(body);
            } catch (IOException clientDisconnected) {
                exchange.close();
            } finally {
                exchange.close();
            }
        });
        server.start();
    }

    @AfterEach
    void stopServer() {
        if (server != null) {
            server.stop(0);
        }
    }

    @Test
    void sendsInternalRequestAndReturnsBgeScores() {
        MDC.put("traceId", "trace-map-001");
        Optional<Map<String, Double>> result;
        try {
            result = client().rank("关系模型题干文本", profiles(), false);
        } finally {
            MDC.remove("traceId");
        }

        assertEquals(Map.of("KP0201", 0.81), result.orElseThrow());
        assertTrue(requestBody.contains("\"text\":\"关系模型题干文本\""));
        assertTrue(requestBody.contains("\"conceptText\":\"关系模型使用二维表描述数据。\""));
        assertTrue(requestBody.contains("\"misconception\":null"));
        assertEquals("test-internal-token", internalToken);
        assertEquals("trace-map-001", traceId);
    }

    @Test
    void nonBgeModeFallsBackToTfidf() {
        responseBody = "{\"mode\":\"hash-bigram\",\"scores\":[{\"kpId\":\"KP0201\",\"score\":0.81}]}";

        assertTrue(client().rank("关系模型题干文本", profiles(), true).isEmpty());
    }

    @Test
    void incompleteOrInvalidScoreListsFallBackToTfidf() {
        responseBody = "{\"mode\":\"bge\",\"scores\":[{\"kpId\":\"KP0202\",\"score\":0.81}]}";
        assertTrue(client().rank("关系模型题干文本", profiles(), true).isEmpty());

        responseBody = "{\"mode\":\"bge\",\"scores\":[{\"kpId\":\"KP0201\"}]}";
        assertTrue(client().rank("关系模型题干文本", profiles(), true).isEmpty());

        responseBody = "{\"mode\":\"bge\",\"scores\":[{\"kpId\":\"KP0201\",\"score\":1.5}]}";
        assertTrue(client().rank("关系模型题干文本", profiles(), true).isEmpty());

        responseBody = "{\"mode\":\"bge\",\"scores\":[]}";
        assertTrue(client().rank("关系模型题干文本", profiles(), true).isEmpty());
    }

    @Test
    void duplicateKnowledgePointIdsFallBackToTfidf() {
        responseBody = "{\"mode\":\"bge\",\"scores\":["
                + "{\"kpId\":\"KP0201\",\"score\":0.81},"
                + "{\"kpId\":\"KP0201\",\"score\":0.72}]}";
        List<KpMatchProfile> twoProfiles = List.of(
                profiles().getFirst(),
                new KpMatchProfile("KP0202", "实体联系图", 2L, "实体联系图描述实体与联系。", "", List.of()));

        assertTrue(client().rank("关系模型题干文本", twoProfiles, true).isEmpty());
    }

    @Test
    void requestTimeoutFallsBackToTfidf() {
        responseDelayMillis = 1_500;

        assertTrue(client().rank("关系模型题干文本", profiles(), true).isEmpty());
    }

    @Test
    void httpFailureFallsBackToTfidf() {
        responseStatus = 503;

        assertTrue(client().rank("关系模型题干文本", profiles(), true).isEmpty());
    }

    private AiMappingRankClient client() {
        String baseUrl = "http://127.0.0.1:" + server.getAddress().getPort();
        WebClient webClient = WebClient.builder()
                .baseUrl(baseUrl)
                .defaultHeader("X-Internal-Token", "test-internal-token")
                .build();
        return new AiMappingRankClient(webClient,
                new AiClientProperties(baseUrl, 1, "test-internal-token"));
    }

    private List<KpMatchProfile> profiles() {
        return List.of(new KpMatchProfile(
                "KP0201", "关系模型", 2L, "关系模型使用二维表描述数据。", "", List.of()));
    }
}
