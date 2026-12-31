package com.zhixue.diagnosis.service;

import com.zhixue.course.entity.KnowledgePoint;

import java.util.ArrayList;
import java.util.List;
import java.util.regex.Pattern;

/** L3 只展示课程材料与固定自查动作。学生题干只用来选提示，绝不拼回学习卡。 */
final class LearningCard {
    private static final String HINT = "【练习提示】";
    private static final String DEFAULT_HINT = "请完成下方同类练习，检验自己是否真正掌握。";
    private static final Pattern SPLIT = Pattern.compile("(?:\\r?\\n|\\\\n)");
    private static final Pattern GROUP = Pattern.compile("(?i)\\b(?:HAVING|GROUP\\s+BY)\\b|分组");
    private static final Pattern BOUND = Pattern.compile("不低于|不高于|至少|至多|[<>]|之间");

    private LearningCard() {}

    static String selfCheck(String type, String question) {
        String text = question == null ? "" : question;
        if ("BOUNDARY_ERROR".equals(type) && BOUND.matcher(text).find()) {
            return "各取一个小于、等于和大于阈值的值，核对哪些记录应保留。";
        }
        if ("STEP_OMISSION".equals(type)) return "按题目顺序列出每个条件，检查哪一步使用了它。";
        if ("CALCULATION_ERROR".equals(type)) return "用两条记录手算一遍中间结果，核对单位和计数。";
        if ("METHOD_MISSING".equals(type)) return "先写出输入和预期结果，再选能完成这一步的运算。";
        return GROUP.matcher(text).find() ? "用两组记录分别检查条件作用于单条记录还是整组结果。" : DEFAULT_HINT;
    }

    static List<String> mistakes(String text) {
        if (text == null || text.isBlank()) return List.of();
        return SPLIT.splitAsStream(text).map(String::trim).filter(s -> !s.isBlank())
                .limit(3).map(s -> s.substring(0, Math.min(s.length(), 90))).toList();
    }

    static String hintFrom(String content) {
        String last = content.stripTrailing();
        int index = last.lastIndexOf("\n" + HINT);
        if (index < 0) return DEFAULT_HINT;
        String hint = last.substring(index + HINT.length() + 1).strip();
        return hint.isEmpty() || hint.contains("\n") ? DEFAULT_HINT : hint;
    }

    static String render(KnowledgePoint kp, String type, String question) {
        String name = kp.getName() == null ? kp.getKpId() : kp.getName();
        String page = kp.getTextbookPage() == null ? "页码待确认" : kp.getTextbookPage();
        List<String> mistakes = mistakes(kp.getMisconception());
        List<String> lines = new ArrayList<>();
        lines.add("【学习卡】");
        lines.add("【知识点】" + name + "；教材" + page);
        lines.add("【常见误区】");
        if (mistakes.isEmpty()) lines.add("暂未登记常见误区，请对照教材概念自查。");
        for (int i = 0; i < mistakes.size(); i++) lines.add((i + 1) + ". " + mistakes.get(i));
        lines.add(HINT + selfCheck(type, question));
        return String.join("\n", lines);
    }
}
