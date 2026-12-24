package com.zhixue.diagnosis.service;

import java.util.List;
import java.util.regex.Pattern;

/**
 * 把数据库操作的自然语言表达扩展为检索词。仅用于候选排序，原始题面始终完整保留。
 * 无明确操作、选择题及可能跨领域的题目沿用原文，避免把选项或例子当成提问。
 */
final class MappingQuery {
    private static final int MAX_LENGTH = 3000; // MapRequest.text 与 RagMapRankRequest.text 的共同上限
    private static final Pattern CHOICE = pattern("[（(]\\s*[）)]|(?<![A-Z0-9_,，(（])[A-D][.、．:：)）]");
    private static final Pattern OPTION = pattern("(?<![A-Z0-9_])[A-D](?=\\s)");
    private static final Pattern QUOTED = pattern("'[^']*'|\"[^\"]*\"|“[^”]*”|‘[^’]*’|`[^`]*`");
    private static final Pattern OTHER_TOPIC = pattern(
            "授权|授予|权限|触发器|存储过程|游标|递归|事务|函数依赖|范式|视图.{0,3}作用|JDBC|\\bWITH\\s");
    private static final Pattern NEGATIVE = pattern("禁止|不(?:能|可|得|要)?(?:使用|用)|无需|不允许|避免使用");
    private static final Pattern ALGEBRA = pattern("关系代数\\s*(?:表达式|表示|写出|求解)");
    private static final Pattern SET_OPERATION = pattern("并集|交集|差集|笛卡儿积|笛卡尔积|[∪∩]");
    private static final Pattern DIVISION = pattern("[A-Z]\\s*÷\\s*[A-Z]");
    private static final Pattern WRITE = pattern("写出|编写|请写|请用|(?<!使)用|请给出|先建立|先创建");
    private static final Pattern COMPUTE = pattern("计算|求(?:出|解)?");
    private static final String SQL_COMMAND_MENTION = keyword(
            "(?:CREATE|ALTER|DROP)\\s+TABLE|CREATE\\s+(?:VIEW|INDEX)|INSERT|UPDATE|DELETE|UNION|INTERSECT|EXCEPT"
                    + "|建立视图|创建视图|(?:建立|创建|删除)(?:普通|唯一|聚簇)?索引"
                    + "|(?:建立|创建|定义)\\s*(?:基本表|数据表|[a-z_]\\w{0,63}\\s*[(（])");
    private static final Pattern QUERY_MENTION = pattern(
            "(?:SELECT|SQL).{0,80}" + SQL_COMMAND_MENTION
                    + ".{0,60}(?:出现|次数|数量|记录|日志|操作|命令|备注|字段|说明文本)|"
                    + "(?:日志|备注|字段|说明文本).{0,60}" + SQL_COMMAND_MENTION);
    private static final Pattern EXPLICIT_COMMAND = pattern(
            "^\\s*(?:请\\s*)?(?:写出|编写)\\s*(?:SQL\\s+)?" + SQL_COMMAND_MENTION
                    + "|^\\s*(?:请\\s*)?用\\s*SQL\\s*"
                    + "(?:(?:写出|编写|执行|创建|建立|删除|修改|插入|更新)\\s*)?" + SQL_COMMAND_MENTION);
    private record Operation(Pattern trigger, String terms) {}

    private static final List<Operation> OPERATIONS = List.of(
            new Operation(pattern("建立视图|创建视图|" + keyword("CREATE\\s+VIEW")), "视图定义 CREATE VIEW AS"),
            new Operation(pattern(keyword("(?:CREATE|ALTER|DROP)\\s+TABLE")
                    + "|(?:创建|建立|定义)\\s*(?:基本表|数据表|[a-z_]\\w{0,63}\\s*[(（])"),
                    "数据定义 基本表 CREATE TABLE ALTER TABLE"),
            new Operation(pattern("(?:建立|创建|删除)(?:普通|唯一|聚簇)?索引|" + keyword("CREATE\\s+INDEX")),
                    "数据定义 索引 CREATE INDEX"),
            new Operation(pattern(keyword("INSERT|UPDATE|DELETE")), "数据更新 插入 修改 删除"),
            new Operation(pattern(keyword("UNION|INTERSECT|EXCEPT")), "集合查询 并 交 差"));
    private static final Pattern SCHEMA = pattern("[(（][^()（）。，,]{1,80}[，,][^()（）。]{1,300}[）)]");
    private static final Pattern SQL = pattern(keyword("SQL"));
    private static final Pattern QUERY = pattern("查询|找出|分组|统计");
    private static final Pattern SPECIAL = pattern("视图|空值|建立|创建|" + keyword("NULL"));
    private static final Pattern NESTED = pattern("嵌套|子查询|" + keyword("EXISTS"));
    private static final Pattern JOIN = pattern("连接|" + keyword("JOIN"));
    private static final Pattern GROUP = pattern("分组|聚合");
    private static final Pattern ORDER = pattern("排序|排列|从高到低|从低到高|排在");

    private MappingQuery() {
    }

    private static Pattern pattern(String regex) {
        return Pattern.compile(regex, Pattern.CASE_INSENSITIVE);
    }

    // 中文可以紧接 SQL 关键字，但标识符或其他单词内部不能命中。
    private static String keyword(String alternatives) {
        return "(?<![A-Z0-9_])(?:" + alternatives + ")(?![A-Z0-9_])";
    }

    static String expand(String text) {
        var options = OPTION.matcher(text);
        if (CHOICE.matcher(text).find() || (options.find() && options.find())
                || OTHER_TOPIC.matcher(text).find() || NEGATIVE.matcher(text).find()) {
            return text;
        }
        // 只在识别操作时屏蔽字符串常量和带引号的标识符，送入模型的题面仍保留这些信息。
        String terms = terms(QUOTED.matcher(text).replaceAll(" "));
        if (terms.isEmpty() || terms.length() + 1 + text.length() > MAX_LENGTH) {
            return text;
        }
        return terms + " " + text;
    }

    // “给出”也常用于引入背景材料。只有找不到更明确的指令时才用它定位任务。
    private static int instructionStart(String text, int from) {
        var write = WRITE.matcher(text);
        if (write.find(from)) {
            return write.start();
        }
        var compute = COMPUTE.matcher(text);
        return compute.find(from) ? compute.start() : text.indexOf("给出", from);
    }

    private static boolean explicitCommandInstruction(String task) {
        int start = instructionStart(task, 0);
        return start >= 0 && EXPLICIT_COMMAND.matcher(task.substring(start)).find();
    }

    private static String terms(String text) {
        int start = instructionStart(text, 0);
        if (start < 0) {
            return "";
        }
        // 保留“用 UNION 编写”等前置限定，跳过指令所在分句之前的背景。
        while (start > 0 && "。！？，；\n".indexOf(text.charAt(start - 1)) < 0) {
            start--;
        }
        String task = text.substring(start);
        if (QUERY_MENTION.matcher(task).find() && !explicitCommandInstruction(task)) {
            return ""; // 查询对象中提到的命令不构成当前要求执行的操作。
        }
        if (!QUERY.matcher(task).find() && text.contains("关系") && DIVISION.matcher(task).find()) {
            return "关系运算 除运算 象集";
        }
        if (ALGEBRA.matcher(task).find() && !SET_OPERATION.matcher(task).find()) {
            return "关系运算 选择 投影 连接";
        }
        String operation = "";
        for (Operation candidate : OPERATIONS) {
            if (candidate.trigger().matcher(task).find()) {
                if (!operation.isEmpty()) {
                    return ""; // 多个操作同时出现，交给原文排序。
                }
                operation = candidate.terms();
            }
        }
        if (!operation.isEmpty()) {
            return operation;
        }
        // 普通查询只认先给表结构、再要求写查询的题。建表或装载任务也可能附带查询。
        var schema = SCHEMA.matcher(text);
        if (!schema.find() || instructionStart(text, schema.end()) < 0
                || !SQL.matcher(task).find() || !QUERY.matcher(task).find() || SPECIAL.matcher(task).find()) {
            return "";
        }
        if (NESTED.matcher(task).find()) {
            return "嵌套查询 子查询 父查询";
        }
        if (JOIN.matcher(task).find()) {
            return "连接查询 JOIN";
        }
        String terms = "SELECT 目标列表达式 FROM 表名";
        if (GROUP.matcher(task).find()) {
            terms += " GROUP BY HAVING";
        }
        if (ORDER.matcher(task).find()) {
            terms += " ORDER BY";
        }
        return terms;
    }
}
