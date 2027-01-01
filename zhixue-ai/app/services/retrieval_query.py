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


def retrieval_query(query: str) -> str:
    """长表结构与任务同时出现时，缩短表声明并显式保留运算语义。"""
    s = query.strip()
    if not s or len(s) > 2500 or _NON_QUERY.search(s):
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
