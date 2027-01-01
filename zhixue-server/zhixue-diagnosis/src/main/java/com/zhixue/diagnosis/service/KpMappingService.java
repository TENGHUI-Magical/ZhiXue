package com.zhixue.diagnosis.service;

import com.zhixue.course.dto.KpMatchProfile;
import com.zhixue.course.service.KnowledgePointService;
import com.zhixue.diagnosis.dto.MapCandidate;
import com.zhixue.diagnosis.dto.MapRequest;
import com.zhixue.diagnosis.dto.MapResult;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.stereotype.Service;

import java.math.BigDecimal;
import java.util.ArrayList;
import java.util.Collection;
import java.util.Comparator;
import java.util.HashMap;
import java.util.List;
import java.util.Locale;
import java.util.Map;
import java.util.Optional;
import java.util.function.ToDoubleFunction;
import java.util.regex.Pattern;

/**
 * 知识点映射。排序使用原始余弦或融合余弦，展示分可能饱和，不能拿来排序。
 * 全课程建立 IDF，章节只限制候选。语义服务不可用时用原始题面回退，避免扩展词污染基线。
 * 校准和决策阈值见 application.yml 的 mapping 配置，实验交换默认关闭。
 */
@Service
public class KpMappingService {

    private static final Logger log = LoggerFactory.getLogger(KpMappingService.class);

    /** 二元组 IDF 指数；1.5 比 1.0 更能压住“关系/查询/SQL”这类高频词 */
    private static final double IDF_POWER = 1.5;

    /** 知识点名称在语料中重复次数，提高标题词的区分度 */
    private static final int NAME_REPEAT = 3;
    private static final Pattern SEPARATORS = Pattern.compile("[\\p{P}\\p{Z}\\p{S}]");

    /**
     * hubness 交换的校准分差上限 G。
     * <p>
     * 取 0.08 而不是可配参数：G ≤ margin(0.10) 是「交换集 ∩ AUTO 集 = ∅」的
     * <b>静态保证</b>——分差小于 margin 的两名本来就不可能判 AUTO，所以交换不会
     * 改变任何一题的 AUTO/CONFIRM 归属。若把 G 调到 &gt; margin，该不变量立即失效。
     */
    static final double SWAP_GAP = 0.08;

    /**
     * 交换阈值分位：H = 全量知识点 hubness 升序的第 95 百分位。
     * 81 个点 → {@code (int)(0.95 * 80) = 76}，即第 77 个（从 0 计）。
     */
    static final double HUB_P95_QUANTILE = 0.95;

    private final KnowledgePointService knowledgePointService;
    private final AiMappingRankClient aiMappingRankClient;
    private final double scoreScale;
    private final double autoThreshold;
    private final double margin;
    private final double confirmFloor;
    /** 是否把 misconception（学生典型错因）纳入打分语料；false 即回退到 V0 行为 */
    private final boolean useMisconception;
    /** 语义映射参数；Platt 系数由 U81-233 中排除 U81-66 的 167 题拟合。 */
    private final boolean semanticEnabled;
    private final boolean expandQuery;
    private final double bgeWeight;
    private final double semanticIntercept;
    private final double semanticSlope;
    private final double semanticConfirmFloor;
    private final double semanticAutoThreshold;
    private final double semanticMargin;
    /** 是否启用 hubness top1↔top2 交换实验开关；默认关闭，启用前须复核分数倒挂对决策的影响 */
    private final boolean hubnessSwapEnabled;

    // 画像与派生统计一起发布。每个查询只持有一版，重建不影响已开始的读取。
    private volatile CorpusStats cached;

    public KpMappingService(KnowledgePointService knowledgePointService,
                            AiMappingRankClient aiMappingRankClient,
                            @Value("${mapping.score-scale:0.3}") double scoreScale,
                            @Value("${mapping.auto-threshold:0.60}") double autoThreshold,
                            @Value("${mapping.margin:0.10}") double margin,
                            @Value("${mapping.confirm-floor}") double confirmFloor,
                            @Value("${mapping.misconception-in-corpus:true}") boolean useMisconception,
                            @Value("${mapping.semantic.enabled:true}") boolean semanticEnabled,
                            @Value("${mapping.semantic.expand-query:false}") boolean expandQuery,
                            @Value("${mapping.semantic.bge-weight:0.5}") double bgeWeight,
                            @Value("${mapping.semantic.platt-intercept:-6.342578927564934}") double semanticIntercept,
                            @Value("${mapping.semantic.platt-slope:18.95388682173112}") double semanticSlope,
                            @Value("${mapping.semantic.confirm-floor:0.35}") double semanticConfirmFloor,
                            @Value("${mapping.semantic.auto-threshold:0.60}") double semanticAutoThreshold,
                            @Value("${mapping.semantic.margin:0.10}") double semanticMargin,
                            @Value("${mapping.hubness-swap-enabled:false}") boolean hubnessSwapEnabled) {
        this.knowledgePointService = knowledgePointService;
        this.aiMappingRankClient = aiMappingRankClient;
        this.scoreScale = scoreScale;
        this.autoThreshold = autoThreshold;
        this.margin = margin;
        this.confirmFloor = confirmFloor;
        this.useMisconception = useMisconception;
        this.semanticEnabled = semanticEnabled;
        this.expandQuery = expandQuery;
        this.bgeWeight = bgeWeight;
        this.semanticIntercept = semanticIntercept;
        this.semanticSlope = semanticSlope;
        this.semanticConfirmFloor = semanticConfirmFloor;
        this.semanticAutoThreshold = semanticAutoThreshold;
        this.semanticMargin = semanticMargin;
        this.hubnessSwapEnabled = hubnessSwapEnabled;
        if (!Double.isFinite(bgeWeight) || !Double.isFinite(semanticIntercept)
                || !Double.isFinite(semanticSlope) || !Double.isFinite(semanticConfirmFloor)
                || !Double.isFinite(semanticAutoThreshold) || !Double.isFinite(semanticMargin)
                || bgeWeight < 0.0 || bgeWeight > 1.0 || semanticSlope <= 0.0
                || semanticConfirmFloor < 0.0 || semanticConfirmFloor > 1.0
                || semanticAutoThreshold < 0.0 || semanticAutoThreshold > 1.0
                || semanticMargin < 0.0 || semanticMargin > 1.0) {
            throw new IllegalArgumentException("mapping.semantic 参数超出有效范围");
        }
        if (hubnessSwapEnabled) {
            // 实验开关必须留痕：它改变 top1 且允许分数倒挂，误开后人要能从日志看出来。
            log.warn("mapping.hubness-swap-enabled=true：已启用 hubness top1↔top2 交换实验路径；"
                    + "该路径会改变 top1 并可能使 top1.score < top2.score（分数倒挂），"
                    + "开启前须完成验收集归属裁决，见 spark-output/prototypes/mapping-swap-20261106/README.md");
        }
    }

    /**
     * 将题干映射到候选知识点，并给出 AUTO / CONFIRM / FAILED 决策。
     *
     * @param request 题干、课程、可选章节
     * @return 契约 MapResult；无候选时 decision=FAILED、top1=null
     */
    public MapResult match(MapRequest request) {
        String original = request.getText();
        if (original == null || original.trim().length() < 5) {
            return new MapResult("FAILED", null, List.of(), false);
        }
        List<KpMatchProfile> all = knowledgePointService.listMatchProfiles(request.getCourseId());
        if (all.isEmpty()) {
            return new MapResult("FAILED", null, List.of(), false);
        }

        // 1) 统计口径固定：df / N / 文档向量一律在【全量画像】上建一次，与是否传章无关
        CorpusStats stats = statsFor(all);

        // 2) 候选范围受 chapterId 影响；空值一律视为「不传章」，不误报降级 warn
        Long chapterId = normalizeChapterId(request.getChapterId());
        List<KpMatchProfile> scope = all;
        if (chapterId != null) {
            List<KpMatchProfile> scoped = all.stream()
                    .filter(profile -> chapterId.equals(profile.chapterId()))
                    .toList();
            if (!scoped.isEmpty()) {
                scope = scoped;
            } else {
                // 降级必须留痕：chapterId 是 course_chapter 主键而非章序号，配错时静默回退
                // 会让线上"看起来在跑、其实没生效"（AGENTS §3.10 降级记原因）。
                log.warn("知识点映射章过滤降级 courseId={} chapterId={} reason=该章无知识点，回退全量候选",
                        request.getCourseId(), chapterId);
            }
        }

        // 3) 优先请求 BGE；AI 服务不可用时保持 TF-IDF 基线并标记降级。
        Map<String, Double> semanticScores = null;
        String rankingText = semanticEnabled && expandQuery ? MappingQuery.expand(original) : original;
        if (semanticEnabled) {
            Optional<Map<String, Double>> ranked = aiMappingRankClient.rank(
                    rankingText, all, useMisconception);
            if (ranked.isPresent() && hasCompleteSemanticScores(all, ranked.get())) {
                semanticScores = ranked.get();
            }
        }
        boolean useSemantic = semanticScores != null;
        // 融合通道共用同一份检索文本，故障回退时按原文恢复既有 TF-IDF 结果。
        Map<String, Integer> queryTerms = termCounts(useSemantic ? rankingText : original);
        Map<String, Double> queryVector = stats.vectorize(queryTerms);

        // 4) 在指定范围内按原始余弦或融合余弦排序。
        List<Scored> scored = new ArrayList<>(scope.size());
        for (KpMatchProfile profile : scope) {
            double cosine = stats.cosine(queryVector, profile.kpId());
            if (!useSemantic && cosine <= 0) continue;
            double rank = useSemantic
                    ? bgeWeight * semanticScores.get(profile.kpId()) + (1.0 - bgeWeight) * cosine
                    : cosine;
            scored.add(new Scored(profile, rank));
        }
        scored.sort(Comparator.comparingDouble(Scored::rankScore).reversed()
                .thenComparing(item -> item.profile().kpId()));

        List<MapCandidate> candidates = new ArrayList<>(scored.size());
        for (Scored item : scored) {
            candidates.add(new MapCandidate(item.profile().kpId(), item.profile().name(),
                    useSemantic ? calibrateSemantic(item.rankScore()) : calibrate(item.rankScore()),
                    useSemantic ? "FUSED" : "VECTOR"));
        }
        // 实验开关（默认关闭）：关闭时这里什么都不做，candidates 与上一版逐位相同。
        // 注意：开关开启且传了 chapterId 时，candidates 是章过滤后的子集，而阈值 H 仍按
        // 全量 81 点算——该组合未经 Python 原型验证（原型只跑全量候选），开启前须补测。
        if (hubnessSwapEnabled && !useSemantic) {
            applyHubnessSwapWithLog(candidates, stats);
        }

        String decision = useSemantic
                ? decide(candidates, semanticConfirmFloor, semanticAutoThreshold, semanticMargin)
                : decide(candidates, confirmFloor, autoThreshold, margin);
        MapCandidate top1 = candidates.isEmpty() ? null : candidates.get(0);
        // 只读诊断指标：不参与排序与决策、不进响应体，仅用于解释候选与定位 hubness 型错分。
        if (top1 != null && log.isDebugEnabled()) {
            double gap = candidates.size() > 1 ? top1.score() - candidates.get(1).score() : 1.0;
            log.debug("映射诊断 kpId={} decision={} hubness={} scoreGap={} queryGrams={} candidates={} expanded={}",
                    top1.kpId(), decision, round4(stats.hubnessOf(top1.kpId())),
                    round4(gap), queryTerms.size(), candidates.size(), useSemantic && !original.equals(rankingText));
        }
        // List.copyOf 保持与上一版 .toList() 相同的不可变语义（调用方不可改候选列表）
        return new MapResult(decision, top1, List.copyOf(candidates), semanticEnabled && !useSemantic);
    }

    private boolean hasCompleteSemanticScores(List<KpMatchProfile> profiles,
                                              Map<String, Double> scores) {
        return scores.size() == profiles.size()
                && profiles.stream().allMatch(profile -> scores.containsKey(profile.kpId()));
    }

    /** 零和负数与未传章同义，无需记录降级。 */
    private static Long normalizeChapterId(Long raw) {
        return raw == null || raw <= 0L ? null : raw;
    }

    /** 普通散列值相同不能证明语料相同。画像为不可变记录，逐项比较且只在重建时复制列表。 */
    CorpusStats statsFor(List<KpMatchProfile> profiles) {
        CorpusStats snapshot = cached;
        if (snapshot != null && snapshot.profiles.equals(profiles)) {
            return snapshot;
        }
        CorpusStats rebuilt = buildStats(List.copyOf(profiles));
        cached = rebuilt;
        return rebuilt;
    }

    /**
     * 语料质心 hubness：知识点向量与「全体知识点向量均值方向」的余弦。
     * 值越高代表越靠近语料分布中心、越容易成为通用近邻（吸引子）。
     * 只读诊断量，<b>不参与排序</b>，避免改变决策标尺；理论依据为 score centering / CSLS。
     */
    private Map<String, Double> computeHubness(Map<String, Map<String, Double>> vectors) {
        Map<String, Double> centroid = new HashMap<>();
        for (Map<String, Double> vector : vectors.values()) {
            for (Map.Entry<String, Double> entry : vector.entrySet()) {
                centroid.merge(entry.getKey(), entry.getValue(), Double::sum);
            }
        }
        double norm = Math.sqrt(centroid.values().stream().mapToDouble(v -> v * v).sum());
        if (norm > 0) {
            centroid.replaceAll((gram, weight) -> weight / norm);
        }
        Map<String, Double> hubness = new HashMap<>(vectors.size() * 2);
        for (Map.Entry<String, Map<String, Double>> entry : vectors.entrySet()) {
            hubness.put(entry.getKey(), cosine(centroid, entry.getValue()));
        }
        return hubness;
    }

    /** 在全量画像上一次性建立 df / N 与每个知识点的 TF-IDF 向量 */
    private CorpusStats buildStats(List<KpMatchProfile> profiles) {
        List<Map<String, Integer>> docTermCounts = new ArrayList<>(profiles.size());
        Map<String, Double> idf = new HashMap<>();
        for (KpMatchProfile profile : profiles) {
            Map<String, Integer> counts = termCounts(corpusOf(profile));
            docTermCounts.add(counts);
            for (String gram : counts.keySet()) {
                idf.merge(gram, 1.0, Double::sum);
            }
        }
        int docCount = profiles.size();
        // IDF 只随全课程画像变化，文档和查询共用，章节筛选不改变权重。
        idf.replaceAll((gram, df) -> Math.pow(Math.log((docCount + 1.0) / (df + 1.0)) + 1.0, IDF_POWER));
        Map<String, Map<String, Double>> vectors = new HashMap<>(docCount * 2);
        for (int i = 0; i < docCount; i++) {
            vectors.put(profiles.get(i).kpId(), vectorize(docTermCounts.get(i), idf));
        }
        return new CorpusStats(profiles, idf, vectors, computeHubness(vectors));
    }

    /** 把词法余弦归一到契约标度（0—1） */
    private double calibrate(double cosine) {
        double scaled = scoreScale <= 0 ? cosine : cosine / scoreScale;
        return round4(Math.min(1.0, Math.max(0.0, scaled)));
    }

    /**
     * 交换判定的纯函数形式：<b>只回答“要不要交换”，不产生副作用</b>。
     * <p>
     * 与 Python 原型 {@code swap_eval.py:324} 的表达式逐字对应：
     * {@code hub > threshold && (score1 - score2) < SWAP_GAP}。写成纯函数是为了让
     * 单测能拿原型导出的 233 条中间量逐条比对，而不必构造 81 点语料。
     * <p>
     * 注意 {@code threshold} 为 {@link Double#POSITIVE_INFINITY}（空语料）时恒为 false。
     *
     * @param hubness    交换前 top1 知识点与语料质心的余弦（未 round 的原值）
     * @param top1Score  交换前 top1 的校准分（已 round4）
     * @param top2Score  交换前 top2 的校准分（已 round4）
     * @param threshold  全量 hubness 的 p95 阈值
     */
    static boolean shouldSwap(double hubness, double top1Score, double top2Score, double threshold) {
        return hubness > threshold && (top1Score - top2Score) < SWAP_GAP;
    }

    /**
     * 全量 hubness 的 p95 阈值；空集合返回正无穷（永不交换）。
     * 与 Python {@code int(0.95 * (len - 1))} 同式，避免分位定义漂移。
     */
    static double percentile95(Collection<Double> values) {
        if (values == null || values.isEmpty()) {
            return Double.POSITIVE_INFINITY;
        }
        List<Double> sorted = new ArrayList<>(values);
        sorted.sort(Double::compare);
        int index = (int) (HUB_P95_QUANTILE * (sorted.size() - 1));
        return sorted.get(Math.min(Math.max(index, 0), sorted.size() - 1));
    }

    /**
     * 实验路径：仅交换候选列表前两位，其余顺序不动。
     * <p>
     * <b>score 跟候选走</b>——每个候选的 {@code score} 仍是它自己的校准分，不重算；
     * 因此交换后可能出现 {@code top1.score < candidates[1].score}（分数倒挂）。
     * 这是该路径的已知代价，不是 bug；docs/05 §1.6 的隐含不变量会因此失效。
     * <p>
     * 写成「列表 + 阈值 + hubness 取值函数」的静态形式，是为了让单测能直接喂构造好的
     * 候选与 hubness，而不必搭 81 点语料；生产调用传 {@code stats::hubnessOf}。
     *
     * @return 是否发生了交换（供单测与 debug 日志使用）
     */
    static boolean applyHubnessSwap(List<MapCandidate> candidates, double threshold,
                                    ToDoubleFunction<String> hubnessOf) {
        if (candidates == null || candidates.size() < 2) {
            return false;
        }
        MapCandidate first = candidates.get(0);
        MapCandidate second = candidates.get(1);
        double hubness = hubnessOf.applyAsDouble(first.kpId());
        if (!shouldSwap(hubness, first.score(), second.score(), threshold)) {
            return false;
        }
        candidates.set(0, second);
        candidates.set(1, first);
        return true;
    }

    /**
     * 生产调用点：做交换并写 debug 诊断（记录倒挂事实，便于线上定位）。
     * 包级可见，便于单测用真实 {@link CorpusStats} 直接验证接线，不必构造命中语料。
     */
    void applyHubnessSwapWithLog(List<MapCandidate> candidates, CorpusStats stats) {
        MapCandidate first = candidates.isEmpty() ? null : candidates.get(0);
        if (!applyHubnessSwap(candidates, stats.hubnessThreshold(), stats::hubnessOf)) {
            return;
        }
        if (log.isDebugEnabled() && first != null) {
            MapCandidate swappedIn = candidates.get(0);
            log.debug("映射交换 top1<->top2 from={} to={} hubness={} gap={} "
                            + "score1={} score2={}（分数倒挂={}）",
                    first.kpId(), swappedIn.kpId(), round4(stats.hubnessOf(first.kpId())),
                    round4(first.score() - swappedIn.score()),
                    first.score(), swappedIn.score(), swappedIn.score() < first.score());
        }
    }

    /** 契约 05-算法 1.4 的决策规则；阈值全部来自构造注入（application.yml） */
    private String decide(List<MapCandidate> candidates, double floor,
                          double auto, double minimumMargin) {
        if (candidates.isEmpty() || candidates.get(0).score() < floor) {
            return "FAILED";
        }
        double top1 = candidates.get(0).score();
        double top2 = candidates.size() > 1 ? candidates.get(1).score() : 0.0;
        // 比较实际返回的十进制分数。直接做二进制减法会把 0.60 与 0.50 的差判为不足 0.10。
        if (top1 >= auto && BigDecimal.valueOf(top1).subtract(BigDecimal.valueOf(top2))
                .compareTo(BigDecimal.valueOf(minimumMargin)) >= 0) {
            return "AUTO";
        }
        return "CONFIRM";
    }

    /** Platt 概率校准，保持与融合余弦相同的排序方向。 */
    private double calibrateSemantic(double fusedCosine) {
        double logit = semanticIntercept + semanticSlope * fusedCosine;
        if (logit >= 0.0) {
            return 1.0 / (1.0 + Math.exp(-logit));
        }
        double exp = Math.exp(logit);
        return exp / (1.0 + exp);
    }

    /**
     * 语料 = 概念切片 + 名称重复 3 次 +（可选）学生典型错因。
     * <p>
     * 错因只追加**一次**：重复会引入新的权重旋钮，而错题映射的输入正是学生写错的表述，
     * 用"错法"匹配"错法"本身就是语义正确的先验（见设计文档 §6.3）。
     */
    private String corpusOf(KpMatchProfile profile) {
        String concept = nullToEmpty(profile.conceptText());
        String name = nullToEmpty(profile.name());
        StringBuilder sb = new StringBuilder(concept.length() + name.length() * NAME_REPEAT + 64);
        sb.append(concept);
        for (int i = 0; i < NAME_REPEAT; i++) {
            sb.append(' ').append(name);
        }
        if (useMisconception) {
            sb.append(' ').append(nullToEmpty(profile.misconception()));
        }
        return sb.toString();
    }

    private String nullToEmpty(String value) {
        return value == null ? "" : value;
    }

    /** 小写、去标点/空白/符号后切成字符二元组，统计词频 */
    private Map<String, Integer> termCounts(String raw) {
        Map<String, Integer> counts = new HashMap<>();
        if (raw == null || raw.isBlank()) {
            return counts;
        }
        String text = SEPARATORS.matcher(raw.toLowerCase(Locale.ROOT)).replaceAll("");
        for (int i = 0; i + 2 <= text.length(); i++) {
            counts.merge(text.substring(i, i + 2), 1, Integer::sum);
        }
        return counts;
    }

    /** TF-IDF 向量：tf = 1 + ln(count)，idf = (ln((N+1)/(df+1)) + 1)^1.5，最后做 L2 归一化 */
    private Map<String, Double> vectorize(Map<String, Integer> counts, Map<String, Double> idf) {
        Map<String, Double> vector = new HashMap<>();
        counts.forEach((gram, count) -> {
            Double weight = idf.get(gram);
            if (weight != null) {
                vector.put(gram, (1.0 + Math.log(count)) * weight);
            }
        });
        double norm = Math.sqrt(vector.values().stream().mapToDouble(v -> v * v).sum());
        if (norm == 0) {
            return Map.of();
        }
        Map<String, Double> normalized = new HashMap<>(vector.size());
        for (Map.Entry<String, Double> entry : vector.entrySet()) {
            normalized.put(entry.getKey(), entry.getValue() / norm);
        }
        return normalized;
    }

    private double cosine(Map<String, Double> a, Map<String, Double> b) {
        if (a.isEmpty() || b.isEmpty()) {
            return 0.0;
        }
        Map<String, Double> smaller = a.size() <= b.size() ? a : b;
        Map<String, Double> larger = smaller == a ? b : a;
        double sum = 0.0;
        for (Map.Entry<String, Double> entry : smaller.entrySet()) {
            Double other = larger.get(entry.getKey());
            if (other != null) {
                sum += entry.getValue() * other;
            }
        }
        return sum;
    }

    private double round4(double value) {
        return Math.round(value * 10000.0) / 10000.0;
    }

    private record Scored(KpMatchProfile profile, double rankScore) {
    }

    /** 只保留最近一版课程快照。画像、词权重和向量构造完成后不再修改。 */
    final class CorpusStats {
        private final List<KpMatchProfile> profiles;
        private final Map<String, Double> idf;
        private final Map<String, Map<String, Double>> vectors;
        private final Map<String, Double> hubness;
        /**
         * 全量 hubness 的 p95 阈值，构造时算一次。
         * 必须基于<b>全量</b>知识点而非章过滤后的子集——否则阈值随 chapterId 漂移，
         * 同一道题在传章/不传章时交换判定会不一致（与 IDF 的 df/N 口径同源）。
         */
        private final double hubnessThreshold;

        private CorpusStats(List<KpMatchProfile> profiles, Map<String, Double> idf,
                            Map<String, Map<String, Double>> vectors,
                            Map<String, Double> hubness) {
            this.profiles = profiles;
            this.idf = idf;
            this.vectors = vectors;
            this.hubness = hubness;
            this.hubnessThreshold = percentile95(hubness.values());
        }

        /** 只读诊断：知识点与语料质心的余弦，值越高越可能是通用近邻（吸引子） */
        double hubnessOf(String kpId) {
            return hubness.getOrDefault(kpId, 0.0);
        }

        /** 交换阈值（全量 p95）；空语料为正无穷，等价于“永不交换” */
        double hubnessThreshold() {
            return hubnessThreshold;
        }

        private Map<String, Double> vectorize(Map<String, Integer> counts) {
            return KpMappingService.this.vectorize(counts, idf);
        }

        private double cosine(Map<String, Double> queryVector, String kpId) {
            Map<String, Double> documentVector = vectors.get(kpId);
            if (documentVector == null) {
                return 0.0;
            }
            return KpMappingService.this.cosine(queryVector, documentVector);
        }
    }
}
