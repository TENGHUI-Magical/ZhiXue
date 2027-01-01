package com.zhixue.diagnosis.service;

import com.zhixue.course.entity.KnowledgePoint;

import java.util.ArrayList;
import java.util.List;
import java.util.regex.Pattern;

/** L3 只展示课程材料与固定自查动作。学生题干只用来选提示，绝不拼回学习卡。 */
final class LearningCard {
    private static final String HINT = "【练习提示】";
    private static final String DEFAULT_HINT = "请完成下方同类练习，检验自己是否真正掌握。";
    private static final Pattern SPLIT = Pattern.compile("(?:\\r?\\n|\\\\n|(?<!\\|)\\|(?!\\|))");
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
        if ("UNCLASSIFIED".equals(type)) {
            String action = topicAction(text);
            if (action != null) return action;
        }
        return GROUP.matcher(text).find() ? "用两组记录分别检查条件作用于单条记录还是整组结果。" : DEFAULT_HINT;
    }

    private static String topicAction(String text) {
        String s = text.toUpperCase(java.util.Locale.ROOT).replaceAll("\\s+", " ");
        if (s.contains("DISTINCT") || s.contains("重复元组")) return "构造两行目标列重复的数据，比较去重前后各返回几行。";
        if (s.contains("关系代数")) return "先列出要保留的列，再用两条记录检查筛选条件，核对投影后是否有重复行。";
        if (s.contains("没有使用") || s.contains("没有选修") || s.contains("NOT EXISTS"))
            return "用一条从未匹配的记录和一条匹配的记录分别验证排除条件。";
        if (s.contains("CREATE TABLE") || s.contains("联合主码")) return "分别试一组重复的键值和一组空值，检查触发哪条约束。";
        if (s.contains("建立视图") || s.contains("创建视图") || s.contains("CREATE VIEW"))
            return "画出视图的输出列，检查分组后每一行代表什么。";
        if (s.contains("BCNF") || s.contains("函数依赖") || s.contains("候选码"))
            return "计算决定因素的属性闭包，再与全部属性比较，逐项检查依赖。";
        if (s.contains("GRANT") || s.contains("授权")) return "按用户列出对象、操作和能否转授，检查有没有额外权限。";
        if (s.contains("CURRENT_DATE") || s.contains("日期函数")) return "取一个接近年末的日期，先手算七天后的日期，再比较数据库结果。";
        return null;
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
