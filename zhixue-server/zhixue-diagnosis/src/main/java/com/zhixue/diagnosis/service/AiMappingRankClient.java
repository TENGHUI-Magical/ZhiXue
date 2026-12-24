package com.zhixue.diagnosis.service;

import com.zhixue.course.dto.KpMatchProfile;
import com.zhixue.diagnosis.config.AiClientProperties;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.slf4j.MDC;
import org.springframework.stereotype.Service;
import org.springframework.web.reactive.function.client.WebClient;

import java.time.Duration;
import java.util.HashMap;
import java.util.List;
import java.util.Map;
import java.util.Optional;

/**
 * zhixue-ai 内部语义排序客户端。BGE 不可用或响应不完整时返回空值，
 * 由知识点映射服务保留现有 TF-IDF 降级路径。
 */
@Service
public class AiMappingRankClient {

    private static final Logger log = LoggerFactory.getLogger(AiMappingRankClient.class);

    private final WebClient webClient;
    private final int timeoutSeconds;

    public AiMappingRankClient(WebClient aiWebClient, AiClientProperties properties) {
        this.webClient = aiWebClient;
        this.timeoutSeconds = Math.max(1, properties.timeoutSeconds());
    }

    /** 返回完整的 BGE 余弦分映射；非 BGE 模式不会冒充语义模型结果。 */
    public Optional<Map<String, Double>> rank(String text, List<KpMatchProfile> profiles,
                                               boolean includeMisconception) {
        if (text == null || text.isBlank() || profiles == null || profiles.isEmpty()) {
            return Optional.empty();
        }
        List<ProfileRequest> requestProfiles = profiles.stream()
                .map(profile -> new ProfileRequest(profile.kpId(), profile.name(),
                        profile.conceptText(), includeMisconception ? profile.misconception() : null))
                .toList();
        String traceId = MDC.get("traceId");
        try {
            RankResponse response = webClient.post()
                    .uri("/api/rag/map-rank")
                    .header("X-Trace-Id", traceId == null ? "" : traceId)
                    .bodyValue(new RankRequest(text, requestProfiles))
                    .retrieve()
                    .bodyToMono(RankResponse.class)
                    .block(Duration.ofSeconds(timeoutSeconds));
            if (response == null || !"bge".equals(response.mode())
                    || response.scores() == null || response.scores().size() != profiles.size()) {
                log.info("BGE 映射不可用，降级为 TF-IDF reason=empty_or_non_bge_response");
                return Optional.empty();
            }

            Map<String, Double> scores = new HashMap<>(response.scores().size() * 2);
            for (RankScore score : response.scores()) {
                if (score == null || score.kpId() == null || score.kpId().isBlank()
                        || score.score() == null || !Double.isFinite(score.score())
                        || score.score() < -1.0 || score.score() > 1.0
                        || scores.putIfAbsent(score.kpId(), score.score()) != null) {
                    log.warn("BGE 映射响应无效，降级为 TF-IDF reason=invalid_score_list");
                    return Optional.empty();
                }
            }
            boolean complete = profiles.stream().allMatch(profile -> scores.containsKey(profile.kpId()));
            if (!complete) {
                log.warn("BGE 映射响应缺少知识点，降级为 TF-IDF reason=incomplete_score_list");
                return Optional.empty();
            }
            return Optional.of(Map.copyOf(scores));
        } catch (RuntimeException failure) {
            log.warn("BGE 映射调用失败，降级为 TF-IDF cause={}",
                    failure.getClass().getSimpleName());
            return Optional.empty();
        }
    }

    private record RankRequest(String text, List<ProfileRequest> profiles) {
    }

    private record ProfileRequest(String kpId, String name, String conceptText, String misconception) {
    }

    private record RankResponse(String mode, List<RankScore> scores) {
    }

    private record RankScore(String kpId, Double score) {
    }
}
