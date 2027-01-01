package com.zhixue.diagnosis.service;

import java.util.List;
import java.util.regex.Pattern;

/**
 * 把数据库操作的自然语言表达扩展为检索词。仅用于候选排序，原始题面始终完整保留。
 * 概念题仅从题干找证据。操作类扩展跳过选择题，避免误用选项。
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
    private static final Pattern COMMAND = pattern(SQL_COMMAND_MENTION);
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

    // 只从题干提取相互排斥的概念。保留原文和选项供融合排序，不向模型提供题号或答案。
    private static final Pattern BLANK = pattern("[（(]\\s*[）)]");
    private static final Pattern OPTION_START = pattern("(?:^|[\\s？?。；])A(?:[.．:：)）]|、(?![A-Z]\\s*(?:决定|→|->)))\\s*");
    private static final Pattern MIXED_FORM = pattern("第三范式|3NF|BCNF|4NF|第四范式|第二范式|2NF");
    private static final Pattern REFERENCING = pattern(
            "(?:取自|来自|引用|参照|存在于|对应于|匹配).{0,24}(?:主码|主键|候选码)");
    private static final Pattern REFERENTIAL_ACTION = pattern(
            "级联|违约|删除|更新|撤销|置空|置为空|REFERENCES|CREATE\\s+TABLE");
    private static final Pattern NAME_CONSTRAINT = pattern(
            "(?:约束|CHECK|检查规则).{0,12}(?:命名|起名|指定名|取名)|(?:命名|起名|指定名).{0,10}约束");
    private static final Pattern NULL_COMPARISON = pattern(
            "(?:<>|!=|=)\\s*NULL(?![A-Z0-9_])");
    private static final Pattern CLOSURE = pattern("属性(?:集|集合)?.{0,12}闭包|闭包算法");
    private static final Pattern GROUP_FILTER = pattern(
            "筛选分组|(?:计数|总量|总数|平均值|合计).{0,14}(?:超过|不足|大于|小于|至少).{0,10}(?:组|分组)");
    private static final Pattern STORAGE = pattern(
            "(?:文件组织|存储位置|磁盘存放).{0,15}(?:存取路径|访问路径)");
    private static final Pattern SECOND_NORMAL = pattern("第二范式|2NF");
    private static final Pattern FOURTH_NORMAL = pattern("第四范式|4NF");

    // 区分任务要求和题目背景。选项、字符串内容以及多个相互冲突的目标不能充当检索证据。
    private static final Pattern INDEX_PURPOSE = pattern(
            "(?:创建|建立|设置|使用|定义|建)?索引.{0,9}(?:目的|用途|作用|用处|为了)|为什么.{0,8}(?:建|建立|创建)索引");
    private static final Pattern PHYSICAL = pattern("物理设计|物理结构|聚簇|哈希|存储结构|B\\+?树|存取方法");
    private static final Pattern DISTINCT = pattern(keyword("DISTINCT"));
    private static final Pattern SELECT = pattern(keyword("SELECT"));
    private static final Pattern SET_QUERY = pattern(keyword("UNION|INTERSECT|EXCEPT|JOIN|COUNT|SUM|AVG")
            + "|集合查询|子查询|派生表|并集|交集|差集");
    private static final Pattern DEFAULT_ROWS = pattern("省略|默认|缺省|不写|不指定|重复(?:行|元组|记录)");
    private static final Pattern ACCESS = pattern("授权|授予|权限|" + keyword("GRANT"));
    private static final Pattern LIMITED = pattern("只能|只允许|仅能|仅允许|自己|本人|无权|不能查|隐藏|限制|保密");
    private static final Pattern ROUTINE = pattern("(?:编写|创建|写出|定义|设计|实现)\\s*(?:一个|一个带参数的)?存储(?:过程|函数)"
            + "|" + keyword("CREATE\\s+(?:PROCEDURE|FUNCTION)"));
    private static final Pattern CALL = pattern("调用|输入参数|输出参数|传出参数|返回参数|" + keyword("CALL|INOUT|OUT"));
    private static final Pattern FORBID = pattern("不(?:要|得|能|允许|可)?(?:使用|用|创建|建立)|不属于|哪项错误|禁止|无需|不要求");

    private static final Pattern FD_CONTEXT = pattern("函数依赖|依赖集|(?<![A-Z0-9_])F\\s*=\\s*[\\{｛]");
    private static final Pattern CLOSURE_TASK = pattern(
            "(?:求出?|计算)\\s*(?:属性集)?\\s*(?:[（(][A-Z,， ]{1,32}[）)]\\s*[+⁺](?!\\s*\\w)|[A-Z]{1,12}的闭包)");
    private static final Pattern KEY_TASK = pattern("(?:求出?|计算|列出)\\s*(?:[A-Z]{1,12}\\s*的)?(?:全部|所有)?候选(?:码|键)");
    private static final Pattern LEVEL_TASK = pattern("三级模式|外模式|内模式");
    private static final Pattern SQL_OBJECT = pattern("视图|基本表|存储文件");
    private static final Pattern BCNF = pattern(keyword("BCNF"));
    private static final Pattern DEFINE_ENTITY = pattern(
            "(?:建表|创建表|创建基本表|CREATE\\s+TABLE).{0,40}(?:定义|实现|保证|设置).{0,12}实体完整性");
    private static final Pattern MISSING_COLUMN = pattern(
            "(?:查询|找出|筛选|查出|选出|列出).{0,24}(?:缺少|缺失|未填写|为空值).{1,16}(?:行|记录|元组)");
    private static final Pattern COMMON_TABLE = pattern(keyword("WITH"));
    private static final Pattern NONRECURSIVE_USE = pattern("命名|中间结果|复用|临时结果");
    private static final Pattern WITH_MODIFIER = pattern("递归|RECURSIVE|CHECK\\s+OPTION|ROLLUP|授权|GRANT|视图");
    private static final Pattern UNION_QUERY = pattern("(?:使用|用|利用)\\s*UNION(?![A-Z0-9_]).{0,12}(?:查询|编写|写出)");
    private static final Pattern CURSOR_TASK = pattern(
            "(?:使用|用|打开|声明|定义)\\s*游标.{0,16}(?:统计|逐行|遍历|提取|循环|读取|处理)");
    private static final Pattern DEFINE_REFERENCE = pattern(
            "(?:建表|创建表|创建基本表|CREATE\\s+TABLE).{0,38}(?:定义|设置|声明|实现).{0,30}参照完整性");
    private static final Pattern INFER_FD = pattern("(?:推出|推断|确定|得到).{0,12}(?:哪条|哪些|哪个)函数依赖");
    private static final Pattern ANALYZE_REQUIREMENTS = pattern("访谈|调查用户|收集.{0,6}需求|业务流程");
    private static final Pattern TABLE_SCHEMA = pattern(keyword("CREATE\\s+TABLE") + "\\s+\\w+\\s*[(（]");
    private static final Pattern LOSSLESS_TASK = pattern(
            "(?:给出|求出?|进行|完成|实施|执行|写出|构造).{0,24}(?:无损(?:连接)?(?:的?\\s*BCNF\\s*)?分解|分解到.{0,8}BCNF)");
    private static final Pattern THIRD_TARGET = pattern(
            "分解(?:到|至|为|成)\\s*(?:(?:第二范式|2NF)\\s*[、,，和及]\\s*)?(?:第三范式|3NF)");
    private static final Pattern VIEW_QUERY = pattern(
            "(?:建立|创建|定义)\\s*(?:一个)?视图.{0,100}(?:再|随后|然后|并).{0,25}(?:查询|查出|检索)"
                    + "|(?:创建|定义).{0,40}(?:命名查询|虚表).{0,25}(?:后续|引用|查询)"
                    + "|查询结果.{0,30}定义.{0,30}虚表");
    private static final Pattern MULTIPLE_TABLES = pattern(
            "[A-Z_]\\w*\\s*[(（][\\w\\s,，]+[)）].{0,100}?[A-Z_]\\w*\\s*[(（][\\w\\s,，]+[)）]");
    private static final Pattern NO_MATCH = pattern(
            "(?:查询|找出|查出|列出).{0,24}(?:从未|未曾|没有).{0,16}(?:过|出现|参与|使用|参加|选修|借阅)");
    private static final Pattern ER_RELATIONSHIP = pattern(
            "(?:画出|绘制|写出|描述|标明|标出).{0,30}E\\s*[-－]?\\s*R\\s*图.{0,70}联系的?(?:类型|基数|属性)");
    private static final Pattern RELATION_SCHEMA = pattern("关系\\s*[A-Z]\\s*[(（][A-Z0-9_,，\\s]{1,80}[)）]");
    private static final Pattern DEFINITIONS = pattern("含义|概念|分别是什么|定义|各指什么");
    private static final Pattern DESIGN_CHOICE = pattern(
            "作为属性.{0,12}(?:还是|或是).{0,8}实体|作为实体.{0,12}(?:还是|或是).{0,8}属性");
    private static final Pattern INDEPENDENCE = pattern(
            "数据(?:与|和)(?:应用)?程序.{0,8}独立性|(?:应用)?程序(?:与|和)数据.{0,8}独立性");
    private static final Pattern SYSTEM_DIFFERENCE = pattern("(?:根本|本质)(?:差异|区别|不同)");

    private static final Pattern MULTI_ROW_NULL = pattern(
            "多行子查询.{0,24}\\bNOT\\s+IN\\b.{0,12}(?:空值|NULL)");
    private static final Pattern DESIGN_STAGES = pattern(
            "概念结构设计.{0,10}物理设计.{0,15}(?:形成|对应|产生).{0,10}模式");
    private static final Pattern ANTI_JOIN = pattern(
            "(?:使用|用|通过|利用)\\s*NOT\\s+EXISTS\\s*(?:来|子查询)?(?:查询|查找|找出|查出)");
    private static final Pattern DB_PAIR = pattern(
            "(?<![a-z0-9_])(?:(?:数据库|DB)\\s*[和与及、]\\s*(?:数据库管理系统|DBMS)"
                    + "|(?:数据库管理系统|DBMS)\\s*[和与及、]\\s*(?:数据库|DB)(?!系统|管理))(?![a-z0-9_])");
    private static final Pattern DISTINGUISH_DB = pattern("区分|区别|辨析|异同|差别|互换|同一概念");
    private static final Pattern SYSTEM_CORE = pattern(
            "数据库系统(?:的|以(?:什么|何种模型|哪种模型|什么模型)为)?(?:核心(?:和|与|及)基础|基础(?:和|与|及)核心)");
    private static final Pattern OVERVIEW = pattern(
            "(?:试述|简述|概述|列举|说明|叙述|列出|阐述).{0,10}关系模型.{0,10}完整性(?:约束|规则|限制)"
                    + "|关系模型.{0,8}完整性(?:约束|规则|限制).{0,8}(?:几类|几种|哪些)");
    private static final Pattern REFERENCE_VALUE = pattern(
            "(?:外码|外键).{0,20}(?:为空|非空|空值|取值|为\\s*NULL)");
    private static final Pattern VIEW_COMPARISON = pattern(
            "(?:普通)?视图.{0,5}基本表|基本表.{0,5}(?:普通)?视图");
    private static final Pattern VIEW_STORAGE = pattern("叙述|说法|比较|区别|存储|保存|存放|虚表|描述");
    private static final Pattern VIEW_OTHER = pattern(
            "作用|好处|用途|优点|优势|安全|权限|授权|保护|独立性|简化|物化|模式|对应|索引");
    private static final Pattern BUSINESS_SCOPE = pattern("子系统|业务需求|业务模块|业务流程|业务场景|管理系统");
    private static final Pattern IDENTIFY_ENTITIES = pattern(
            "(?:识别|划分|提取|列出|确定|找出).{0,20}实体.{0,20}属性.{0,20}联系");
    private static final Pattern SPLIT_AXIS = pattern(
            "(?:垂直|水平)(?:分解|拆分)|按(?:属性列|元组|行|列)(?:拆分|分解|划分)|拆成子表");
    private static final Pattern SPLIT_OTHER = pattern(
            "函数依赖|多值依赖|关系代数|分解算法|物理存储|磁盘|分区表|分布式|分片");

    // 同一术语可出现在不同章节。先区分模型的通用规则和在具体系统中执行的操作。
    private static void compareConcepts(String stem, List<String> intents) {
        if (stem.contains("不要讨论") || stem.contains("不考虑") || stem.contains("不涉及")
                || stem.contains("排除") || stem.contains("不讨论")) {
            return;
        }
        if (BCNF.matcher(stem).find() && (stem.contains("定义") || stem.contains("条件"))
                && (stem.contains("决定因素") || stem.contains("非平凡函数依赖"))
                && !stem.contains("分解") && !stem.contains("3NF") && !stem.contains("第三范式")
                && !FOURTH_NORMAL.matcher(stem).find() && !stem.contains("不要")) {
            intents.add("BCNF 决定因素 包含码 每个决定因素都包含码 非主属性 完全函数依赖 BCNF 条件");
        }
        if (MULTI_ROW_NULL.matcher(stem).find()) {
            intents.add("嵌套查询与相关子查询 带 IN 谓词的子查询 NOT IN 等价于 <> ALL 父查询 空值 UNKNOWN");
        }
        if (DB_PAIR.matcher(stem).find() && DISTINGUISH_DB.matcher(stem).find()
                && !stem.contains("管理员") && !stem.contains("职责") && !stem.contains("权限")) {
            intents.add("数据库的4个基本概念 数据 数据库 DBMS DBS 数据集合 数据管理软件");
        }
        if (SYSTEM_CORE.matcher(stem).find() && !stem.contains("设计") && !stem.contains("管理系统")) {
            intents.add("数据模型 数据结构 数据操纵 完整性约束 数据库系统");
        }
        boolean integrity = OVERVIEW.matcher(stem).find();
        if (integrity && !COMMAND.matcher(stem).find()) {
            intents.add("关系模型的完整性约束 关系的两个不变性 实体完整性规则 主属性不可取空值 基本关系");
        } else if (stem.contains("参照完整性") && REFERENCE_VALUE.matcher(stem).find()
                && !COMMAND.matcher(stem).find() && !DEFINE_REFERENCE.matcher(stem).find()
                && !REFERENTIAL_ACTION.matcher(stem).find() && !stem.contains("实体完整性")) {
            intents.add("参照完整性与外码 参照关系 被参照关系 目标关系 全为空值 非空时等于某个元组主码值");
        }
        if (VIEW_COMPARISON.matcher(stem).find() && VIEW_STORAGE.matcher(stem).find()
                && !VIEW_OTHER.matcher(stem).find() && !COMMAND.matcher(stem).find()) {
            intents.add("视图的定义 查询与更新 虚表 只存放视图定义 不存放对应数据 视图消解 CREATE VIEW AS");
        }
        if (BUSINESS_SCOPE.matcher(stem).find() && IDENTIFY_ENTITIES.matcher(stem).find()
                && !DEFINITIONS.matcher(stem).find() && !ER_RELATIONSHIP.matcher(stem).find()
                && !stem.contains("转换") && !stem.contains("关系模式")) {
            intents.add("实体与属性划分 E-R图集成 属性必须是不可再分的数据项 局部应用 命名冲突 结构冲突");
        }
        if ((stem.contains("关系") || stem.contains("逻辑设计"))
                && SPLIT_AXIS.matcher(stem).find() && !MIXED_FORM.matcher(stem).find()
                && !SPLIT_OTHER.matcher(stem).find()) {
            intents.add("数据模型的优化 逻辑设计 关系模式 水平分解 垂直分解 应用处理要求");
        }
    }

    // 只补充题目明确要求的操作。已有分解的判定、单表否定条件和视图用途不推断为构造任务。
    private static void addTaskIntents(String flat, List<String> intents) {
        // 限定在题干明确要求的操作上。多目标题不强制改写，交给原候选排序。
        if (DEFINE_ENTITY.matcher(flat).find() && !flat.contains("参照") && !flat.contains("命名")
                && !flat.contains("外码") && !flat.contains("外键")) {
            intents.add("实体完整性 主码 PRIMARY KEY 唯一 非空 主码约束 列级约束 表级约束");
        }
        if (SQL.matcher(flat).find() && MISSING_COLUMN.matcher(flat).find()
                && !MULTIPLE_TABLES.matcher(flat).find() && !JOIN.matcher(flat).find()
                && !SET_QUERY.matcher(flat).find() && !COMMAND.matcher(flat).find()) {
            intents.add("单表查询 SELECT FROM WHERE 筛选满足条件的记录 IS NULL");
        }
        if (COMMON_TABLE.matcher(flat).find() && NONRECURSIVE_USE.matcher(flat).find()
                && !WITH_MODIFIER.matcher(flat).find()) {
            intents.add("WITH子句 命名的临时结果集 当前语句有效 普通表表达式 子查询");
        }
        if (UNION_QUERY.matcher(flat).find() && (flat.contains("去重") || flat.contains("重复"))
                && !flat.contains("递归") && !COMMON_TABLE.matcher(flat).find()) {
            intents.add("集合查询 SELECT 结果 集合操作 并 UNION 交 INTERSECT 差 EXCEPT 重复元组 UNION ALL");
        }
        if (CURSOR_TASK.matcher(flat).find() && !flat.contains("触发器")
                && !(ROUTINE.matcher(flat).find() && CALL.matcher(flat).find())) {
            intents.add("游标的定义与使用 多行查询 逐行提取 DECLARE CURSOR OPEN FETCH CLOSE");
        }
        boolean bcnf = BCNF.matcher(flat).find();
        if (bcnf && LOSSLESS_TASK.matcher(flat).find()
                && !flat.contains("是否无损") && !flat.contains("判断是否")) {
            intents.add("无损分解算法 算法6.5 违反BCNF的函数依赖 递归分解 子模式 无损连接 3NF BCNF 4NF");
        }
        if (THIRD_TARGET.matcher(flat).find() && !bcnf && !FOURTH_NORMAL.matcher(flat).find()
                && !flat.contains("无损") && !flat.contains("保持")) {
            intents.add("第三范式 3NF 消除非主属性对码的传递函数依赖");
        }
        if (VIEW_QUERY.matcher(flat).find() && !ACCESS.matcher(flat).find() && !flat.contains("作用")
                && !flat.contains("用途") && !flat.contains("好处") && !flat.contains("优点")) {
            intents.add("视图的定义 查询与更新 虚表 建立视图 CREATE VIEW AS 子查询 视图消解");
        }
        if (DESIGN_STAGES.matcher(flat).find()) {
            intents.add("数据库设计过程中的各级模式 概念模式 逻辑模式 存储模式 内模式");
        }
        if ((ANTI_JOIN.matcher(flat).find()
                || SQL.matcher(flat).find() && NO_MATCH.matcher(flat).find() && MULTIPLE_TABLES.matcher(flat).find())
                && !JOIN.matcher(flat).find() && !SET_QUERY.matcher(flat).find() && !COMMAND.matcher(flat).find()) {
            intents.add("嵌套查询 相关子查询 NOT EXISTS 父查询 不存在匹配元组");
        }
        if (INDEPENDENCE.matcher(flat).find() && !flat.contains("视图") && !flat.contains("文件系统")) {
            intents.add("数据独立性 数据库的二级映像 逻辑独立性 物理独立性 外模式 模式 内模式");
        }
        if (flat.contains("文件系统") && flat.contains("数据库系统") && SYSTEM_DIFFERENCE.matcher(flat).find()) {
            intents.add("数据库系统的特点 整体数据的结构化 数据共享 冗余度低");
        }
        if (flat.contains("实体") && flat.contains("属性") && flat.contains("联系")
                && (DEFINITIONS.matcher(flat).find() || ER_RELATIONSHIP.matcher(flat).find())
                && !flat.contains("集成") && !flat.contains("转换") && !flat.contains("冲突")) {
            intents.add("概念模型与 E-R 图 信息世界 现实世界 用户观点 数据建模 实体型 实体集 属性 联系");
        }
        if (DEFINE_REFERENCE.matcher(flat).find() && !flat.contains("实体完整性") && !flat.contains("违约") && !flat.contains("级联")
                && !flat.contains("触发器") && !flat.contains("删除")) {
            intents.add("参照完整性定义 CREATE TABLE FOREIGN KEY 定义外码 REFERENCES 指明参照哪个表的主码");
        }
        // 同时要求列、主外码和取值范围的完整建表任务，不能只按某一个约束排序。
        if (TABLE_SCHEMA.matcher(flat).find() && WRITE.matcher(flat).find()
                && (flat.contains("主码") || flat.contains("主键"))
                && (flat.contains("外码") || flat.contains("外键"))
                && (flat.contains("非空") || flat.contains("范围") || flat.contains("检查"))) {
            intents.add("数据定义 基本表的定义 CREATE TABLE 列名 数据类型 列级完整性约束 表级完整性约束");
        }
        if (INFER_FD.matcher(flat).find() && !flat.contains("闭包") && !flat.contains("范式")) {
            intents.add("函数依赖的定义 属性组 X 唯一确定 Y 相同的 X 值 决定因素");
        }
        if (ANALYZE_REQUIREMENTS.matcher(flat).find() && flat.contains("数据流图") && flat.contains("阶段")) {
            intents.add("需求分析 任务与方法 调查组织机构 了解业务活动 明确用户需求 信息要求 处理要求 数据流图 数据字典");
        }
        if (DESIGN_CHOICE.matcher(flat).find()) {
            intents.add("实体与属性划分 E-R图集成 概念结构设计 属性不可再分");
        }
    }

    private static String taskTerms(String stem) {
        String flat = stem.replaceAll("\\s+", " ");
        if (FORBID.matcher(flat).find()) {
            return "";
        }
        List<String> intents = new java.util.ArrayList<>();
        addTaskIntents(flat, intents);
        compareConcepts(flat, intents);
        // 用任务和上下文共同区分“按依赖求码”与“码的定义”，不使用章节号或题库编号。
        if (flat.contains("闭包算法") && (flat.contains("判断") || flat.contains("检验"))
                && !flat.contains("分解") && !flat.contains("最小覆盖")) {
            intents.add("属性集闭包 函数依赖公理系统 Armstrong 闭包算法 判断函数依赖");
        } else if (FD_CONTEXT.matcher(flat).find() && !flat.contains("分解") && !flat.contains("最小覆盖")
                && !flat.contains("范式") && !flat.contains("最小依赖")) {
            if (CLOSURE_TASK.matcher(flat).find()) {
                intents.add("属性集闭包 函数依赖公理系统 Armstrong 闭包算法");
            }
            if (KEY_TASK.matcher(flat).find()) {
                intents.add("函数依赖 候选码 属性组 完全函数依赖 超码 关系模式 R(U,F)");
            }
        }
        if (SQL.matcher(flat).find() && LEVEL_TASK.matcher(flat).find()
                && SQL_OBJECT.matcher(flat).find() && flat.contains("对应")) {
            intents.add("SQL 概述 关系数据库标准语言 SQL 三级模式对应 基本表 视图 存储文件");
        }
        if (INDEX_PURPOSE.matcher(flat).find() && !PHYSICAL.matcher(flat).find()) {
            intents.add("数据定义 索引 CREATE INDEX 建立索引 加快查询速度");
        }
        if (SELECT.matcher(flat).find() && DISTINCT.matcher(flat).find()
                && DEFAULT_ROWS.matcher(flat).find() && !SET_QUERY.matcher(flat).find()) {
            intents.add("单表查询 SELECT ALL DISTINCT 目标列表达式");
        }
        if (flat.contains("视图") && ACCESS.matcher(flat).find() && LIMITED.matcher(flat).find()) {
            intents.add("视图机制 视图安全保护 限制用户可访问的数据范围 存取谓词 CREATE VIEW WITH CHECK OPTION");
        }
        if (ROUTINE.matcher(flat).find() && CALL.matcher(flat).find()) {
            intents.add("存储过程与存储函数 CREATE PROCEDURE 输入参数 输出参数 IN OUT INOUT CALL 调用过程");
        }
        return intents.size() == 1 ? intents.get(0) : "";
    }

    private static String conceptTerms(String text) {
        var option = OPTION_START.matcher(text);
        String stem = option.find() ? text.substring(0, option.start()) : text;
        // 历史回放有不带 A/B 标签的选项，空括号后的干扰项不能当成编程任务。
        // “A 决定 B、B 决定 C”里的属性不是选项，选项列表已在上面截断。
        var blank = BLANK.matcher(stem);
        String focus = taskTerms(blank.find() ? stem.substring(0, blank.start()) : stem);
        if (!focus.isEmpty()) {
            return focus;
        }
        // 写操作题中常附带 NULL、命名等次要概念，不能用这些词替代主任务。
        if (WRITE.matcher(stem).find() && (SQL.matcher(stem).find()
                || COMMAND.matcher(stem).find())) {
            return "";
        }
        if (CHOICE.matcher(stem).find() || NEGATIVE.matcher(stem).find()
                || stem.contains("不属于") || stem.contains("哪项错误")) {
            return "";
        }
        var forms = MIXED_FORM.matcher(stem);
        if (forms.find() && forms.find()) {
            return "";
        }
        List<String> signals = new java.util.ArrayList<>();
        if (REFERENCING.matcher(stem).find() && !REFERENTIAL_ACTION.matcher(stem).find()) {
            signals.add("参照完整性 外码 被参照关系");
        }
        if (NAME_CONSTRAINT.matcher(stem).find()) {
            signals.add("完整性约束命名 CONSTRAINT 约束名");
        }
        if (SECOND_NORMAL.matcher(stem).find() && stem.contains("部分") && stem.contains("依赖")) {
            signals.add("第二范式 2NF 非主属性 完全函数依赖");
        }
        if (FOURTH_NORMAL.matcher(stem).find() && stem.contains("多值依赖")) {
            signals.add("多值依赖 第四范式 4NF");
        }
        if (CLOSURE.matcher(stem).find()) {
            signals.add("函数依赖公理系统 属性集闭包 Armstrong");
        }
        if (NULL_COMPARISON.matcher(stem).find() && !stem.contains("约束")) {
            signals.add("空值 三值逻辑 UNKNOWN IS NULL");
        }
        if (GROUP_FILTER.matcher(stem).find() && !stem.contains("子查询")) {
            signals.add("单表查询 GROUP BY HAVING 分组过滤");
        }
        if (STORAGE.matcher(stem).find() && stem.contains("设计")) {
            signals.add("数据库物理结构设计 存取方法");
        }
        return signals.size() == 1 ? signals.get(0) : "";
    }

    static String expand(String text) {
        String unquoted = QUOTED.matcher(text).replaceAll(" ");
        String concept = conceptTerms(unquoted);
        if (!concept.isEmpty() && concept.length() + 1 + text.length() <= MAX_LENGTH) {
            return concept + " " + text;
        }
        var options = OPTION.matcher(text);
        if (CHOICE.matcher(text).find() || (options.find() && options.find())
                || OTHER_TOPIC.matcher(text).find() || NEGATIVE.matcher(text).find()) {
            return text;
        }
        // 只在识别操作时屏蔽字符串常量和带引号的标识符，送入模型的题面仍保留这些信息。
        String terms = terms(unquoted);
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
            // 已给出关系模式和成组元组时，用运算含义抵消大量无语义的属性值。
            if (RELATION_SCHEMA.matcher(text).find() && (text.contains("数据") || text.contains("元组"))) {
                return "专门关系运算 关系代数 除运算 投影 象集 元组 被除关系 除关系";
            }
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
