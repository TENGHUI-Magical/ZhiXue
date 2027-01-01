package com.zhixue.diagnosis.service;

import com.zhixue.common.api.ErrorCode;
import com.zhixue.common.exception.BizException;
import com.zhixue.course.entity.QuestionBank;

import java.text.Normalizer;
import java.util.LinkedHashSet;
import java.util.Locale;
import java.util.Map;
import java.util.Set;

/**
 * 客观题服务端判分：单选/多选按 answerText 比对，不信任客户端 isCorrect。
 * 填空/简答/编程等无法自动判分的题型保留自评，由调用方读取 SELF 模式并校验自评值。
 */
public final class AnswerGrader {

    public static final String AUTO = "AUTO";
    public static final String SELF = "SELF";

    private static final Set<String> OBJECTIVE_TYPES = Set.of("单选", "多选", "判断", "判断题");

    /** 判断题等价写法 → T/F；先做整串映射，再退回字母数字归一。TRUE/FALSE 整串先于字母归一命中。 */
    private static final Map<String, String> JUDGE_ALIASES = Map.ofEntries(
            Map.entry("对", "T"), Map.entry("正确", "T"), Map.entry("√", "T"),
            Map.entry("是", "T"), Map.entry("Y", "T"), Map.entry("YES", "T"),
            Map.entry("TRUE", "T"),
            Map.entry("错", "F"), Map.entry("错误", "F"), Map.entry("×", "F"),
            Map.entry("否", "F"), Map.entry("N", "F"), Map.entry("NO", "F"),
            Map.entry("FALSE", "F"));

    private AnswerGrader() {
    }

    /** 判分结果：mode=AUTO/SELF；correct 在 SELF 模式下等于客户端自评。 */
    public record Grading(String mode, boolean correct) {
    }

    public static boolean isObjective(String questionType) {
        return questionType != null && OBJECTIVE_TYPES.contains(questionType.trim());
    }

    /**
     * 服务端判分。
     * 客观题忽略 selfReported，只比较 myAnswer 与 answerText；
     * 主观题无法自动判分，correct 取客户端自评（是否允许为空由调用方决定）。
     */
    public static Grading grade(QuestionBank question, String myAnswer, Boolean selfReported) {
        if (question == null || !isObjective(question.getQuestionType())) {
            return new Grading(SELF, Boolean.TRUE.equals(selfReported));
        }
        String type = question.getQuestionType().trim();
        boolean judge = type.startsWith("判断");
        String answer = judge ? normalize(question.getAnswerText()) : choiceKeys(question.getAnswerText());
        if (answer.isEmpty() || (judge && !Set.of("T", "F").contains(answer))
                || ("单选".equals(type) && answer.length() != 1)) {
            throw new BizException(ErrorCode.BIZ_ERROR, "此题标准答案缺失或格式异常，未计入成绩，请换题练习");
        }
        if ("多选".equals(question.getQuestionType().trim())) {
            return new Grading(AUTO, optionSet(answer).equals(optionSet(myAnswer)));
        }
        return new Grading(AUTO, answer.equals(judge ? normalize(myAnswer) : choiceKeys(myAnswer)));
    }

    /**
     * 单选/判断：NFKC 归一全角字符后转大写；判断题先映射 对/错、正确/错误、√/×、T/F
     * 等等价写法到 T/F，其余只保留字母数字，避免 “B ”/“b”/“B.” 这类格式差异。
     */
    static String normalize(String raw) {
        if (raw == null) {
            return "";
        }
        String text = Normalizer.normalize(raw, Normalizer.Form.NFKC)
                .trim().toUpperCase(Locale.ROOT);
        String alias = JUDGE_ALIASES.get(text);
        if (alias != null) {
            return alias;
        }
        return choiceKeys(text);
    }

    /** 只接受选项键与分隔符。删掉任意汉字会把“不选 A”误判成 A。 */
    private static String choiceKeys(String value) {
        if (value == null) return "";
        String text = Normalizer.normalize(value, Normalizer.Form.NFKC).strip().toUpperCase(Locale.ROOT);
        return text.matches("[A-Z0-9\\s,、.;()]+") ? text.replaceAll("[^A-Z0-9]", "") : "";
    }

    /** 多选：忽略顺序与分隔符，按选项键集合比较；部分选中即错误。 */
    static Set<String> optionSet(String raw) {
        String cleaned = choiceKeys(raw);
        Set<String> keys = new LinkedHashSet<>();
        for (int i = 0; i < cleaned.length(); i++) {
            keys.add(String.valueOf(cleaned.charAt(i)));
        }
        return keys;
    }
}
