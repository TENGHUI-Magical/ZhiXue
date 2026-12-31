package com.zhixue.diagnosis.service;

import com.zhixue.course.entity.QuestionBank;

import java.util.Locale;
import java.util.Optional;
import java.util.Set;
import java.util.regex.Pattern;

/**
 * 练习提交和计划打卡共用错因规则，见 docs/05 §2.7。
 * 客观题忽略客户端自评，主观题只接受约定的错因。答错但证据不足时保留未归类。
 */
public final class ErrorTypeClassifier {

    public static final String UNCLASSIFIED = "UNCLASSIFIED";
    public static final String CONCEPT_CONFUSION = "CONCEPT_CONFUSION";
    public static final String METHOD_MISSING = "METHOD_MISSING";
    public static final String STEP_OMISSION = "STEP_OMISSION";
    public static final String CALCULATION_ERROR = "CALCULATION_ERROR";
    public static final String BOUNDARY_ERROR = "BOUNDARY_ERROR";

    /** 契约允许的错因集合（含显式默认值，保证落库非 null） */
    public static final Set<String> ALLOWED = Set.of(CONCEPT_CONFUSION, METHOD_MISSING,
            STEP_OMISSION, CALCULATION_ERROR, BOUNDARY_ERROR, UNCLASSIFIED);

    private static final String LIMIT_WORDS =
            "至少|至多|最多|最少|不低于|不超过|不高于|不小于|不大于|不少于|不多于|大于|小于|超过|低于";
    private static final Pattern LIMIT = Pattern.compile(LIMIT_WORDS);
    private static final Pattern ENDPOINT = Pattern.compile(
            "(?:" + LIMIT_WORDS + ")\\s*为?\\s*(\\d{1,9})(?![\\d.]|[,，]\\d)"
            + "([^\\d?？。]{0,30}?)(?:刚满|刚好|恰好|等于|正好)\\s*\\1(?![\\d.]|[,，]\\d)");
    private static final Pattern UNIT = Pattern.compile(
            "\\s*(厘米|毫米|千米|公里|万元|千元|小时|分钟|毫秒|千克|公斤|岁|元|件|人|米|克|分|秒|条|行|页|天|个)");
    private static final Pattern AMBIGUOUS = Pattern.compile(
            "不要求|不满足|不符合|不正确|错误|反例|不等于|不包含|不是|并非|[%％]|\\d[.，,]\\d");

    private static boolean asksAboutEndpoint(String text) {
        if (text == null) {
            return false;
        }
        // 选项中的数字不能补全题干。只有一个明确的界限，且比较时量纲相同，才提示端点。
        String stem = text.split("[?？]|(?:^|\\s)[A-H][.、．]", 2)[0];
        if (AMBIGUOUS.matcher(stem).find() || LIMIT.matcher(stem).results().limit(2).count() != 1) {
            return false;
        }
        var match = ENDPOINT.matcher(stem);
        if (!match.find()) {
            return false;
        }
        var bound = UNIT.matcher(match.group(2));
        var actual = UNIT.matcher(stem.substring(match.end()));
        boolean hasUnit = bound.lookingAt();
        return hasUnit == actual.lookingAt()
                && (!hasUnit || bound.group(1).equals(actual.group(1)));
    }

    private ErrorTypeClassifier() {
    }

    /**
     * 推断错因。
     *
     * @param question            题目（含题型/答案/难度）
     * @param myAnswer            学生作答
     * @param isCorrect           服务端最终对错；答对返回 null
     * @param selfReportedErrorType 学生自评错因，仅主观题采用
     * @param priorAttempts       保留旧调用签名，历史次数包含答对记录
     * @param daysSinceLastPractice 保留旧调用签名，间隔不再用于定性
     */
    public static String classify(QuestionBank question, String myAnswer, boolean isCorrect,
                                  String selfReportedErrorType, int priorAttempts,
                                  Integer daysSinceLastPractice) {
        return classify(question, myAnswer, isCorrect, selfReportedErrorType);
    }

    public static String classify(QuestionBank question, String myAnswer, boolean isCorrect,
                                  String selfReportedErrorType) {
        if (isCorrect) {
            return null;
        }
        Optional<String> quick = quickVerdict(question, myAnswer, selfReportedErrorType);
        if (quick.isPresent()) {
            return quick.get();
        }
        if (!"多选".equals(question.getQuestionType().trim()) && asksAboutEndpoint(question.getQuestionText())) {
            return BOUNDARY_ERROR;
        }
        return UNCLASSIFIED;
    }

    /**
     * 只需核对答案是否为空即可处理的分支：
     * 主观题、未作答、题库答案缺失。调用方可在这些分支上跳过 DB 查询。
     * 答对由 {@link #classify} 顶层短路，不在此处。
     */
    public static Optional<String> quickVerdict(QuestionBank question, String myAnswer,
                                                String selfReportedErrorType) {
        if (question == null) {
            return Optional.of(UNCLASSIFIED);
        }
        String type = question.getQuestionType() == null ? "" : question.getQuestionType().trim();
        if (!AnswerGrader.isObjective(type)) {
            return Optional.of(normalizeAllowed(selfReportedErrorType));
        }
        if (AnswerGrader.normalize(myAnswer).isEmpty()) {
            return Optional.of(METHOD_MISSING);
        }
        if (AnswerGrader.normalize(question.getAnswerText()).isEmpty()) {
            return Optional.of(UNCLASSIFIED);
        }
        return Optional.empty();
    }

    /** 大小写/空白归一后只接受契约枚举；非法或空值落 UNCLASSIFIED。 */
    private static String normalizeAllowed(String raw) {
        if (raw == null || raw.isBlank()) {
            return UNCLASSIFIED;
        }
        String key = raw.trim().toUpperCase(Locale.ROOT);
        return ALLOWED.contains(key) ? key : UNCLASSIFIED;
    }
}
