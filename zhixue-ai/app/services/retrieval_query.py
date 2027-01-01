"""用题干中的操作要求构造检索词。只处理课程术语，不使用标签、题号或参考答案。"""
import re

# 只剥离任务之前显式列举的表结构。保留数值比较、字符串、别名和 WHERE 中的标识符。
_SCHEMA = re.compile(
    r"[A-Za-z_]\w{0,62}\s*[(（]\s*[A-Za-z_]\w{0,62}"
    r"(?:\s*[,，]\s*[A-Za-z_]\w{0,62}){1,30}\s*[)）]", re.ASCII)
_WRITE_QUERY = re.compile(r"(?:写出|写一|编写|给出|查询|查出|找出).{0,180}(?:SQL|查询语句)", re.I)
_DDL = re.compile(r"\b(?:CREATE|ALTER|DROP)\s+(?:TABLE|INDEX)\b|建表|增加.{1,18}列.{1,64}索引", re.I | re.ASCII)
_NON_QUERY = re.compile(r"触发器|游标|存储过程|授权|事务|递归|函数依赖|规范化|范式|权限|并发"
                        r"|试运行|迁移|载入|JDBC|ODBC|^(?:SELECT|WITH|INSERT|UPDATE)\s", re.I)


def _concept_terms(stem: str) -> str:
    """只用题干定位学习任务，保留完整题面供原有检索器排序。"""
    if re.search(r"^(?:SELECT|WITH|INSERT|UPDATE|DELETE|CREATE|ALTER|DROP)\s", stem, re.I):
        return ""
    # 题干可用引号标出业务名称。去掉引号内的示例，再判断剩余的操作要求。
    stem = re.sub(r"""“[^”]*”|‘[^’]*’|'[^']*'|"[^"]*"|`[^`]*`""", " ", stem)
    if re.search(r"""不要|不应|禁止|不要求|不考虑|无需|排除|举反例|[‘’“”"'`]""", stem):
        return ""
    targets = []
    if (re.search(r"(?:(?:数据库|DB)\s*[和与及、]\s*(?:数据库管理系统|DBMS)"
                  r"|(?:数据库管理系统|DBMS)\s*[和与及、]\s*(?:数据库|DB)(?!系统|管理))", stem, re.I)
            and re.search(r"区分|区别|辨析|异同|差别|互换|同一概念", stem)
            and not re.search(r"管理员|职责|权限", stem)):
        targets.append("数据库的4个基本概念 数据 数据库 DBMS DBS 数据集合 数据管理软件")
    if re.search(r"多行子查询|子查询.{0,12}多行", stem) and re.search(
            r"空集|\b(?:ANY|SOME|ALL|IN)\b", stem, re.I | re.ASCII):
        targets.append("嵌套查询 子查询 比较运算符 IN ANY ALL")
    if (re.search(r"(?:建立|创建|设置)索引.{0,10}(?:目的|用途|作用)", stem)
            and not re.search(r"物理设计|聚簇|代价|比较", stem)):
        targets.append("数据定义 索引 CREATE INDEX 建立索引 查询效率 存取速度")
    if (re.search(r"E\s*[-－]?\s*R\s*图|概念结构设计", stem, re.I)
            and re.search(r"(?:作为|当作|看作|视为|划分为)属性.{0,14}(?:准则|原则|条件|标准)", stem)
            and not re.search(r"转换|集成|关系模式", stem)):
        targets.append("实体与属性划分 概念结构设计 E-R图 基本准则 属性不可再分 实体间联系")
    if re.search(r"数据(?:载入|装载)", stem) and "试运行" in stem and not re.search(r"比较|分解|触发器", stem):
        targets.append("数据库实施 数据载入 分期分批入库 试运行 转储恢复 物理结构设计 运行维护")
    if ("存储过程" in stem and re.search(r"编写|创建|定义", stem)
            and re.search(r"调用|输入参数|输出参数", stem) and not re.search(r"触发器|比较|区别", stem)):
        targets.append("存储过程与存储函数 CREATE PROCEDURE 输入输出参数 CALL 调用过程 持久性存储模块")
    if ("视图" in stem and re.search(r"GRANT|授权", stem, re.I)
            and re.search(r"机制|限制|权限|只允许", stem) and not re.search(r"撤销|REVOKE", stem, re.I)):
        targets.append("视图机制 安全保护 限制用户访问范围 存取谓词 对不同用户授权")
    if re.search(r"数据库技术.{0,6}(?:四|4)个基本概念", stem):
        targets.append("数据 数据库 数据库管理系统 DBMS 数据库系统 DBS")
    if re.search(r"数据库运行(?:和|与|及)维护.{0,12}(?:任务|工作|活动)", stem):
        targets.append("数据库运行和维护 数据库实施 维护 转储 恢复 重组 重构")
    if re.search(r"(?:绘制|画出|写出|描述).{0,20}E\s*[-－]?\s*R\s*图", stem, re.I) and all(
            s in stem for s in ("实体", "属性", "联系")) and not re.search(r"转换|集成|关系模式", stem):
        targets.append("概念模型 E-R图 实体 属性 联系 概念模型的信息世界")
    if re.search(r"函数依赖|依赖集|F\s*=\s*[{｛]", stem) and re.search(
            r"(?:计算|求出?)\s*(?:[（(][A-Z,， ]{1,32}[）)]\s*[+⁺](?!\s*[A-Za-z0-9_])|[A-Z]{1,16}\s*的闭包)", stem):
        if not re.search(r"分解|最小覆盖|最小依赖|范式", stem):
            targets.append("函数依赖公理系统 Armstrong 属性集闭包 闭包算法")
    if re.search(r"第四范式|4NF", stem, re.I) and not re.search(r"分解|BCNF|[23]NF|第[二三]范式", stem, re.I):
        targets.append("多值依赖 第四范式 4NF 非平凡多值依赖")
    if re.search(r"分解(?:到|至|为)\s*(?:(?:2NF|第二范式)\s*[、，和,]\s*)?(?:3NF|第三范式)", stem, re.I):
        if not re.search(r"BCNF|4NF|无损|保持依赖", stem, re.I):
            targets.append("第三范式 3NF 传递函数依赖 非主属性 主码")
    return targets[0] if len(targets) == 1 else ""


def retrieval_query(query: str) -> str:
    """长表结构与任务同时出现时，缩短表声明并显式保留运算语义。"""
    s = query.strip()
    if not s or len(s) > 2500:
        return query
    stem = re.split(r"\n\s*A[.、．:：]|\s+A[.、．:：]|\s*A\s+.+?\s+B\s+", s, maxsplit=1)[0]
    concept = _concept_terms(stem)
    if concept:
        return concept + " " + query
    if stem != s or _NON_QUERY.search(s):
        return query
    schemas = list(_SCHEMA.finditer(s))
    task = s
    if schemas:
        end = schemas[-1].end()
        # 如果题目先给操作再给模式，不能删掉操作或约束。
        # 只移除表声明，保留声明前或表之间的所有条件、常量和自然语言。
        prefix = _SCHEMA.sub("", s[:end])
        if re.match(r"^[。；，、\s]*[请用试写先按求查找给编]", s[end:]) and re.fullmatch(
                r"(?:设|已知|表|关系|数据库|模式|如下|、|，|,|：|:|\s)*", prefix):
            task = s[end:].lstrip("。；，、 ")
    topic = ""
    if re.search(r"参照完整性", s) and re.search(r"同一关系|自身|自引用|只有一个关系", s):
        topic = "外码 参照完整性 参照关系与被参照关系 同一关系"
    elif re.search(r"关系代数\s*(?:表达式|表示|写出|求解)", s):
        topic = "关系代数 专门关系运算 选择 投影 连接 除运算"
    elif re.search(r"建立视图|创建视图|定义视图|CREATE\s+VIEW", s, re.I):
        topic = "视图定义 虚表 CREATE VIEW AS 视图查询"
    elif (_DDL.search(s) and re.search(r"编写|写出|创建|增加|建表|定义表", s)) or (
            schemas and re.search(r"创建.{1,70}[(（]", s) and "主码" in s):
        topic = "数据定义 基本表 CREATE TABLE ALTER TABLE 约束 索引 CREATE INDEX"
    elif re.search(r"DELETE\s+FROM\b", s, re.I | re.ASCII) and not re.search(r"级联|授权|触发|参照", s):
        topic = "SQL 数据更新 删除元组 DELETE FROM WHERE"
    elif schemas and _WRITE_QUERY.search(task) and not re.search(
            r"空值|IS\s+NULL|删除|修改|插入|更新|\b(?:DELETE|UPDATE|INSERT|TRUNCATE)\b", task, re.I | re.ASCII):
        if re.search(r"没有使用|没有选修|不存在|子查询|NOT\s+EXISTS|全部课程", task, re.I):
            topic = "嵌套查询 子查询 NOT EXISTS 相关子查询"
        elif not re.search(r"连接|联接|每个学生|多表|所有课程|同时选|交集|并集", task):
            topic = "数据查询 SELECT 目标列表达式 FROM 表名 WHERE 条件"
            if re.search(r"分组|统计|平均|人数", task):
                topic += " GROUP BY HAVING 分组过滤"
            if re.search(r"排序|排列|排在|升序|降序", task):
                topic += " ORDER BY 排序"
    if not topic:
        return query
    return topic + " " + task
