"""有作答或错因未知时，讲解依据取自课程材料，生成模型针对题干和作答提出自查问题。"""
import re

from app.schemas import RagExplainRequest

_ACTIONS = (
    (r"DELETE\s+FROM|删除.{0,15}(?:元组|数据|记录)", "分别核对删除前后的记录数和表定义，留意筛选条件和外码约束。"),
    (r"\bUPDATE\b", "先用相同条件查询目标行，再核对修改前后的值和受影响行数。"),
    (r"分数段|成绩.*(?:分段|不及格)", "分别用空成绩、零分和及格边界测试，先约定未录入成绩是否进入分母。"),
    (r"(?:分组|GROUP\s+BY).*(?:平均|统计|人数|HAVING)", "把三行记录分成两组，区分分组前检查的条件和分组后检查的条件。"),
    (r"空值|三值逻辑|IS\s+NULL", "先计算含空值的比较结果，再按三值逻辑逐个计算连接词。"),
    (r"三级模式|外模式|内模式", "画出单个用户、全体用户和物理存储三个层次，逐条核对描述的对象。"),
    (r"\bDISTINCT\b|重复元组", "构造两行目标列重复的数据，比较去重前后各返回几行。"),
    (r"关系代数", "先列出要保留的列，再用两条记录检查筛选条件，核对投影后是否有重复行。"),
    (r"没有使用|没有选修|NOT\s+EXISTS", "用一条从未匹配的记录和一条匹配的记录分别验证排除条件。"),
    (r"CREATE\s+TABLE|联合主码", "分别试一组重复的键值和一组空值，检查触发哪条约束。"),
    (r"建立视图|创建视图|CREATE\s+VIEW", "画出视图的输出列，检查分组后每一行代表什么。"),
    (r"BCNF|函数依赖|候选码", "计算决定因素的属性闭包，再与全部属性比较，逐项检查依赖。"),
    (r"GRANT|授权", "按用户列出对象、操作和能否转授，检查有没有额外权限。"),
    (r"current_date|日期函数", "取一个接近年末的日期，先手算七天后的日期，再比较数据库结果。"),
)


def stem(text: str) -> str:
    return re.split(r"\r?\n\s*[A-H][.．、]\s*", text, maxsplit=1)[0]


def check_action(text: str) -> str:
    text = stem(text)
    return next((hint for pattern, hint in _ACTIONS if re.search(pattern, text, re.I | re.ASCII)), "")


def contains_solution(req: RagExplainRequest, text: str) -> bool:
    """多空题允许逐项描述概念，但不能在标题或一段材料中直接列全填入词。"""
    answer = (req.answerText or "").strip()
    if not answer or re.fullmatch(r"[A-H]{1,8}", answer):
        return False
    if len(answer) >= 4 and answer.lower() in text.lower():
        return True
    if "__" not in (req.questionText or "") and "；" not in answer:
        return False
    tokens = [re.split(r"[（(]", v)[0].strip().casefold() for v in re.split(r"[；;、]", answer)]
    return bool(tokens) and all(t and t in text.casefold() for t in tokens)


def label_for(req: RagExplainRequest) -> str:
    name = req.kpName.strip()[:100]
    if contains_solution(req, name):
        name = re.split(r"[（(]", name)[0]
    return (name if name and not contains_solution(req, name) else req.kpId[:40])


_DISPUTED = re.compile(
    r"返回多值(?:须|必须)|非平凡且非函数依赖|只有.{0,10}真子集才可能|Y\s*≠\s*X|"
    r"投影之并\s*F\+|(?:定义|条件).{0,80}Y⊄X.{0,30}3NF|子查询的 SELECT 中不能使用 ORDER BY"
)


def guided(req: RagExplainRequest) -> bool:
    return bool((req.errorType == "UNCLASSIFIED" or (req.myAnswer or "").strip())
                and (req.questionText or "").strip() and (req.conceptText or "").strip())


def _terms(text: str) -> set[str]:
    result = set(re.findall(r"[a-zA-Z][a-zA-Z0-9_]{1,}", text.lower()))
    result.update(re.findall(r"(?=([一-鿿]{2}))", text))
    return result


def evidence(req: RagExplainRequest) -> str:
    """按字面重合选取完整资料句。只展示原句，不拼接分隔符两侧的条件。"""
    task = stem((req.questionText or "")[:1000])
    query = _terms(task)
    numbers = set(re.findall(r"(?:算法|定理|例)\s*(\d+\.\d+)", task))
    answer = (req.answerText or "").strip().lower()
    parts = re.split(r"(?<=[。！？])", req.conceptText[:600])
    choices = []
    for part in parts:
        part = part.strip()
        if not 6 <= len(part) <= 180 or part[-1] not in "。！？":
            continue
        if (len(answer) >= 2 and answer in part.lower()) or contains_solution(req, part) or _DISPUTED.search(part):
            continue
        if "主码加下划线" in part:
            part = part.split("；主码加下划线")[0].rstrip("。") + "。"
            if "主码加下划线" in part:
                continue
        operation = re.search(r"\b(INSERT|UPDATE|DELETE)\b", task, re.I | re.ASCII)
        if operation and operation[1].upper() not in part.upper():
            continue
        if re.search(r"^例|^\[例|^(?:因此|所以|此时|其中|否则)", part):
            continue
        label = re.match(r"(?:算法|定理)\s*(\d+\.\d+)", part)
        if label and numbers and label[1] not in numbers:
            continue
        if "分解为" in part and not (label and label[1] in numbers):
            continue
        if "CREATE VIEW" in part.upper() and "CHECK OPTION" not in task.upper():
            part = part.split("；", 1)[0].rstrip("。") + "。"
        # 不截取缺少最小性前提的判码结论，避免把某种过程化实现说成唯一选择。
        if re.search(r"必须.{0,5}游标", part) or (
                re.search(r"则.{1,12}为候选码", part) and not re.search(r"最小|真子集|完全函数依赖", part)):
            continue
        # 建表只取对应的定义语句，避免把后面的图示记法或别的 DDL 当成语法。
        if "CREATE TABLE" in task.upper():
            if "CREATE TABLE" not in part.upper():
                continue
            part = part.split("；", 1)[0].rstrip("。") + "。"
        common = _terms(part) & query
        if label and label[1] in numbers:
            return part
        if common:
            choices.append((len(common), part))
    if choices:
        return max(choices, key=lambda t: t[0])[1]
    return ""


def question_from(text: str, req: RagExplainRequest) -> str:
    """限制回答为与题面或知识点相关的问题，放弃选择题结论、代码和断言。"""
    answer = (req.answerText or "").strip().casefold()
    task = stem((req.questionText or "")[:1000])
    terms = _terms(task + " " + req.kpName[:100])
    for item in re.split(r"[。！!\n；;]|(?<=[？?])", text):
        line = item.split("【自查】")[-1].strip(" \t-*")
        if not 7 <= len(line) <= 120 or not line.endswith(("?", "？")) or not (_terms(line) & terms):
            continue
        if not re.search(r"哪|谁|何|什么|怎么|怎样|为何|为什么|能否|是否|还是|几|多少|吗|会不会|能不能", line):
            continue
        if re.search(r"提问|问号|疑问句|输出格式|(.{3,9})(?:和|或|、)\1", line):
            continue
        if re.search(r"为什么(?:必须|使用|要用)|为何(?:必须|使用|要用)", line):
            continue
        if "请选择" in line or ("还是" in line and re.search(r"三级|三种|三类|四种|四类", line)):
            continue
        if re.search(r"DISTINCT|去重|重复元组", task, re.I) and not re.search(
                r"WHERE|HAVING|GROUP\s+BY|聚集|聚合|分组", task, re.I) and re.search(
                r"WHERE|HAVING|GROUP\s+BY|聚集|聚合|分组", line, re.I):
            continue
        if re.search(r"【|】|选项\s*[A-H]|答案|应选|你(?:已|忘|错)|你没有|如下|正确的是"
                     r"|是否(?:已|理解|正确|掌握)|能否正确|是否明白"
                     r"|SELECT\b.+\bFROM\b|CREATE\s+(?:VIEW|TABLE)|\bGRANT\b.+\bTO\b", line, re.I):
            continue
        if (len(answer) >= 2 and answer in line.casefold()) or contains_solution(req, line) or _DISPUTED.search(line):
            continue
        return line
    return ""


def render(req: RagExplainRequest, question: str) -> str:
    name = label_for(req)
    statement = evidence(req) or f"请对照“{name}”的定义，先列出题目给出的条件和要求的结果。"
    action = check_action(req.questionText or "")
    if action:
        statement += action
    intro = "对照你的作答，" if (req.myAnswer or "").strip() else "尚未提供作答，"
    return (f"【错因定位】{intro}先核对“{name}”在本题中的使用条件。\n"
            f"【完整讲解】{statement}\n【自查】{question}")
