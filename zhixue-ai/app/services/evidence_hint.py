"""有作答或错因未知时，讲解依据取自课程材料，生成模型针对题干和作答提出自查问题。"""
import re

from app.schemas import RagExplainRequest

_EXCLUSION = r"没有使用|没有选修|NOT\s+EXISTS"
_ACTIONS = (
    (r"多行子查询.{0,60}(?:空集|\b(?:ANY|ALL|SOME|IN)\b)|(?:ANY|ALL|SOME|IN).{0,20}多行子查询",
     "固定外层值，分别让子查询返回空集、仅含空值和含匹配值的集合，逐项比较后再判断条件。"),
    (r"选修了?全部课程|选修了?所有课程",
     "先找某个学生未选的课程，再分别用缺一门、全部选修和课程表为空的情况核对结果。"),
    (r"(?<!非)(?<!不)相关子查询",
     "选两条不同的外层记录，分别代入内层条件，检查引用的列来自哪一层。"),
    (r"学分绩点|平均绩点", "用两门学分不同的课程手算加权结果，再核对未录成绩和分母为零时的处理。"),
    (r"实体.{0,24}属性.{0,24}联系|实体.{0,18}联系.{0,18}属性", "任选一对实体，分别从两端判断能关联几条记录，再决定属性属于实体还是联系。"),
    (r"数据载入.{0,15}试运行", "对照源表和目标表的行数、分组数与空值，确认分批载入后的结果。"),
    (r"视图.{0,80}(?:GRANT|授权)|(?:GRANT|授权).{0,80}视图", "分别以两种用户身份核对可见的行、可改的列和能否转授。"),
    (r"联合主码.{0,32}(?:外码|外键)", "分别测试组合值重复和父表缺行，核对哪一项约束生效。"),
    (r"DELETE\s+FROM|删除.{0,15}(?:元组|数据|记录)", "分别核对删除前后的记录数和表定义，留意筛选条件和外码约束。"),
    (r"\bUPDATE\b", "先用相同条件查询目标行，再核对修改前后的值和受影响行数。"),
    (r"分数段|成绩.*(?:分段|不及格)", "分别用空成绩、零分和及格边界测试，检查是否重复计数或把未录入成绩算入最低档。"),
    (r"(?:分组|GROUP\s+BY).*(?:平均|统计|人数|HAVING)", "区分分组前能逐行判断的条件和分组后才能计算的条件。"),
    (r"空值|三值逻辑|IS\s+NULL", "先计算含空值的比较结果，再按三值逻辑逐个计算连接词。"),
    (r"三级模式|外模式|内模式", "画出单个用户、全体用户和物理存储三个层次，逐条核对描述的对象。"),
    (r"\bDISTINCT\b|重复元组", "构造两行目标列重复的数据，比较去重前后各返回几行。"),
    (r"关系代数", "先列出要保留的列，再用两条记录检查筛选条件，核对投影后是否有重复行。"),
    (_EXCLUSION, "用一条从未匹配的记录和一条匹配的记录分别验证排除条件。"),
    (r"CREATE\s+TABLE|联合主码", "分别试一组重复的键值和一组空值，检查触发哪条约束。"),
    (r"(?:建立视图|创建视图|CREATE\s+VIEW).{0,100}(?:每个|按).{0,24}(?:平均|合计|总数|人数|分组)",
     "先标出分组列，再核对视图的每一行代表哪一组。"),
    (r"建立视图|创建视图|CREATE\s+VIEW", "对照视图的输出列与来源表，核对筛选后保留的行。"),
    (r"无损(?:连接)?分解|分解.{0,22}无损", "列出分解后的子模式，分别核对无损连接和依赖保持的依据。"),
    (r"第四范式|\b4NF\b", "先辨别多值依赖是否平凡，再检查非平凡依赖的左部能否确定全部属性。"),
    (r"多值依赖", "固定多值依赖的左部，交换两条元组中右部的取值，检查所需元组是否存在。"),
    (r"(?:求|判断|计算|找出|确定|闭包).{0,90}(?:候选码|候选键)",
     "先求属性集闭包。若有遗漏，尝试补入属性。覆盖全部属性后，每次从原集合删去一项，检验真子集能否仍确定全部属性。"),
    (r"候选码|候选键", "先判断哪些属性组合能唯一标识元组，再检查是否有多余属性。"),
    (r"属性集闭包|求.{0,12}[)）][+⁺]", "对照每一步新增的属性，核实使用的依赖左部是否已经齐全。"),
    (r"BCNF|函数依赖", "计算决定因素的属性闭包，再与全部属性比较，逐项检查依赖。"),
    (r"GRANT|授权", "按用户列出对象、操作和能否转授，检查有没有额外权限。"),
    (r"current_date|日期函数", "取一个接近年末的日期，先手算七天后的日期，再比较数据库结果。"),
)


# 条件只给模型作为构题材料。讲解引用仍从课程材料单独选择。
_PROBES = (
    (r"(?:空值|NULL).{0,60}\bOR\s+FALSE\b", "如果只把 OR 右侧的 FALSE 改为 TRUE，含空值的比较仍会影响整个条件的真值吗"),
    (r"联合主码.{0,32}(?:外码|外键)", "联合主码中只有一列重复，另一列不同，问是否违反主码唯一性"),
    (r"(?:求|判断|计算|找出|确定).{0,90}(?:候选码|候选键)", "如果要检验一组属性是否为候选码，求闭包的第一步要检查函数依赖的哪一侧"),
    (r"关系代数", "两条元组在投影列取值相同，其他列不同，在关系代数中投影后剩几行"),
    (r"\bDISTINCT\b|重复元组", "两条记录的查询列完全相同，分别保留和去掉 DISTINCT"),
    (r"分数段|成绩.{0,16}分段", "一人得零分，另一人没有录入成绩，统计分数段时应如何区分"),
    (r"(?:视图|分组).{0,70}(?:平均|人数|统计)|GROUP\s+BY", "只按一列分组，不加筛选，分组列只有两个不同的值，分组查询返回几行"),
    (_EXCLUSION, "NOT EXISTS 子查询没有匹配行，问这条外层记录是否保留"),
    (r"BCNF", "任选题中一条非平凡函数依赖，它的左部能确定哪些属性"),
    (r"实体.{0,18}属性.{0,18}联系", "一个实体能关联多个另一端的实体，反向只能关联一个，这种联系属于哪种类型"),
)


def _group_filter(task: str, attempt: str) -> bool:
    """只定位明确写出的行筛选错误，跳过引文、否定、子查询及改过的作答。"""
    if not re.search(r"分组|GROUP\s+BY|平均成绩", task, re.I):
        return False
    if re.search(r"""['"“”‘’\x60]|--|/\*|不|勿|错|改|应|取消|避免|[?？]|HAVING|\(\s*SELECT""", attempt, re.I):
        return False
    return bool(re.search(r"\bWHERE\s+COUNT\s*\([^()]+\)\s*[=<>]", attempt, re.I | re.ASCII))


def _candidate_claim(task: str, attempt: str) -> str:
    """只解析学生明确声称能确定全集的属性组。"""
    if not re.search(r"候选[码键]", task):
        return ""
    claim = re.fullmatch(r"\s*([A-Z]{1,8})\s*(?:能|可以)(?:决定|确定)(?:全部|所有)属性[。.！]?\s*", attempt)
    domain = re.search(r"\bU\s*=\s*\{\s*([A-Z](?:\s*[,，]\s*[A-Z])+)\s*}", task, re.ASCII)
    if claim and domain and set(claim[1]) < set(re.findall("[A-Z]", domain[1])):
        return claim[1]
    return ""


def _blocked_first_step(task: str, attempt: str) -> str:
    group = _candidate_claim(task, attempt)
    if not group:
        return ""
    # 仅支持完整、不含省略号的单字母属性依赖集。出现其他依赖或混合记法时放弃判断。
    matches = re.findall(r"\bF\s*=\s*\{([^{}]{1,300})}", task, re.ASCII)
    if len(matches) != 1:
        return ""
    rules = re.split("[,，]", matches[0])
    if len(re.findall("→|->", task)) != len(rules):
        return ""
    for rule in rules:
        pair = re.fullmatch(r"\s*([A-Z]+)\s*(?:→|->)\s*[A-Z]+\s*", rule)
        if not pair or set(pair[1]) <= set(group):
            return ""
    return f"你从属性集 {group} 出发，但第一轮没有一条依赖的左部已全部具备。逐条圈出左部缺少的属性。"


def probe(text: str, attempt: str = "") -> str:
    task = stem(text[:1000])
    if "BCNF" in task.upper():
        fd = re.search(r"(?<![A-Z])([A-Z])\s*(?:→|->)\s*([A-Z])(?![A-Z])", task)
        if fd and fd[1] != fd[2]:
            return f"从题中的函数依赖 {fd[1]} 决定 {fd[2]} 出发，属性 {fd[1]} 的闭包包含哪些属性"
    if re.search(r"候选[码键]", task):
        guess = re.match(r"^\s*([A-Z]{1,8})\s*(?:能|可|是|为|$)", attempt[:100])
        attributes = re.search(r"\{\s*([A-Z](?:\s*,\s*[A-Z])+)\s*}", task)
        if guess and attributes and set(guess[1]) <= set(attributes[1]):
            return f"只从属性集 {guess[1]} 出发，哪些函数依赖的左部已经齐全"
    if _group_filter(task, attempt):
        return "在分组查询中，分组之前能否用 WHERE 判断每组的记录数"
    for pattern, condition in _PROBES:
        if re.search(pattern, task, re.I | re.ASCII):
            return condition
    return ""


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
    if re.match(r"^(SELECT|WITH|INSERT|UPDATE|DELETE|CREATE)\s", answer, re.I):
        sql = re.sub(r"\s+", "", answer.rstrip(";；")).casefold()
        if len(sql) >= 10 and sql in re.sub(r"\s+", "", text).casefold():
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
    group_filter = _group_filter(task, req.myAnswer or "")
    # 定义、定理与算法可能同号，编号也不能按前缀比较。
    reference = r"(算法|定义|定理|例)\s*(\d+(?:\.\d+)+)(?![\d.])"
    numbers = set(re.findall(reference, task))
    answer = (req.answerText or "").strip().lower()
    parts = re.split(r"(?<=[。！？])", req.conceptText[:600])
    best_score, best = 0, ""
    upper_task = task.upper()
    operation = re.search(r"\b(INSERT|UPDATE|DELETE)\b", task, re.I | re.ASCII)
    logic = re.search(r"\b(?:AND|OR)\s+(?:TRUE|FALSE)\b", task, re.I | re.ASCII)
    mysql = bool(re.search(r"MySQL", task, re.I))
    grading = "游标" in task and bool(re.search(r"分数段|成绩分段|学分绩点", task))
    access = bool(re.search(r"授权|权限|GRANT", task, re.I))
    if grading:
        # 只取编号步骤的完整原文。必须看到下一步边界，不能引用被截断的半句。
        fetch = re.search(r"[①-⑩](FETCH[^；。]{6,140})；(?=[①-⑩])", req.conceptText[:600], re.I)
        if (fetch and "游标" in fetch[1] and not contains_solution(req, fetch[1])
                and not (len(answer) >= 2 and answer in fetch[1].lower()) and not _DISPUTED.search(fetch[1])):
            return fetch[1]
    for part in parts:
        part = part.strip()
        if not 6 <= len(part) <= 180 or part[-1] not in "。！？":
            continue
        if (len(answer) >= 2 and answer in part.lower()) or contains_solution(req, part) or _DISPUTED.search(part):
            continue
        if logic and re.search(r"(?:NULL|UNKNOWN)\s+(?:AND|OR)\s+(?:FALSE|TRUE)", part, re.I):
            continue
        if "主码加下划线" in part:
            part = part.split("；主码加下划线")[0].rstrip("。") + "。"
            if "主码加下划线" in part:
                continue
        if mysql and re.search(r"CREATE\s+OR\s+REPLACE\s+(?:PROCEDURE|FUNCTION)|PERFORM|重命名或重新编译", part, re.I):
            continue
        if grading and re.search(r"关闭|CLOSE|释放", part, re.I):
            continue
        if operation and not access and operation[1].upper() not in part.upper():
            continue
        if re.search(r"^例|^\[例|^(?:因此|所以|此时|其中|否则)", part):
            continue
        label = re.match(reference, part)
        requested = bool(label and label.groups() in numbers)
        if label and numbers and not requested:
            continue
        if "分解为" in part and not requested:
            continue
        if "CREATE VIEW" in part.upper() and "CHECK OPTION" not in upper_task:
            part = part.split("；", 1)[0].rstrip("。") + "。"
        # 不截取缺少最小性前提的判码结论，避免把某种过程化实现说成唯一选择。
        if re.search(r"必须.{0,5}游标", part) or (
                re.search(r"则.{1,12}为候选码", part) and not re.search(r"最小|真子集|完全函数依赖", part)):
            continue
        # 建表只取对应的定义语句，避免把后面的图示记法或别的 DDL 当成语法。
        if "CREATE TABLE" in upper_task:
            if "CREATE TABLE" not in part.upper():
                continue
            part = part.split("；", 1)[0].rstrip("。") + "。"
        if requested:
            return part
        if group_filter and not numbers and re.search(r"WHERE.{0,30}元组.{0,25}HAVING.{0,20}组", part, re.I):
            return part
        score = len(_terms(part) & query)
        if score > best_score:
            best_score, best = score, part
            # 同分保留首句。指定编号和分组条件可能优先命中后文，必须继续核对。
            if score == len(query) and not numbers and not group_filter:
                break
    return best


# 教材定位由服务端提供。问题中禁止夹带页码、武断归因及已知错误的 SQL 前提。
_UNSAFE_PREMISE = re.compile(
    r"第\s*\d+\s*页|(?<![a-z])P\.?\s*\d{1,4}(?!\w)|你(?:一定|肯定|显然|必然|根本|就是)"
    r"|WHERE\s*(?:可以|能|可)?直接筛选(?:聚集|聚合|分组)(?:函数|结果)|WHERE\s*在分组后执行"
    r"|COUNT\s*\(\s*(?:\w+\.)?\w+\s*\)\s*(?:会|要|也|将|仍)*\s*(?:计入|包括|统计|包含)\s*(?:空值|NULL)"
    r"|COUNT\s*\(\s*\*\s*\)\s*(?:会|要|也|将|仍)*\s*(?:忽略|跳过|排除)\s*(?:空值|NULL)"
    r"|NULL\s*(?:就是|等于|是)\s*(?:零|0)|NULL\s*=\s*NULL\s*(?:的结果)?(?:是|为)\s*TRUE", re.I,
)


def question_from(text: str, req: RagExplainRequest) -> str:
    """限制回答为与题面或知识点相关的问题，放弃选择题结论、代码和断言。"""
    answer = (req.answerText or "").strip().casefold()
    task = stem((req.questionText or "")[:1000])
    terms = _terms(task + " " + req.kpName[:100])
    for item in re.split(r"[。！!\n；;]|(?<=[？?])", text):
        line = item.split("【自查】")[-1].strip(" \t-*")
        # 只补全明确缺少疑问词的短语，仍须通过后续相关性和防泄题检查。
        line = re.sub(r"^追问[：:]\s*", "", line)
        line = re.sub(r"，问关系代数投影的行数[？?]?$", "，关系代数投影后剩几行？", line)
        if re.search(r"(?:从|在)属性集.{0,35}(?:删去|移除|去掉)一个属性|返回的行数是.{1,3}组", line):
            continue
        # 单字母不会进入普通词项集合。先核对题内依赖和作答，再补全缺失的语境。
        closure = re.fullmatch(r"(?:如果)?从\s*([A-Z])\s*出发，属性\s*([A-Z])\s*的闭包包含哪些属性[？?]", line)
        if closure:
            lhs = closure[1]
            if (closure[2] != lhs or "BCNF" not in task.upper()
                    or not re.search(rf"(?<![A-Z]){lhs}\s*(?:→|->)\s*[A-Z](?![A-Z])", task)):
                continue
            line = f"检查 BCNF 时，从属性 {lhs} 出发，按题中依赖求闭包能得到哪些属性？"
        left = re.fullmatch(r"([A-Z]{1,8})\s*能决定哪些函数依赖的左部已经齐全[？?]", line)
        if left:
            if left[1] != _candidate_claim(task, req.myAnswer or ""):
                continue
            line = f"检验候选码时，只从属性集 {left[1]} 出发，哪些函数依赖的左部已经齐全？"
        if _UNSAFE_PREMISE.search(line):
            continue
        literals = re.findall(r"\bOR\s+(TRUE|FALSE)\b", task.upper(), re.ASCII)
        changes = re.findall(r"\bOR\s+(TRUE|FALSE)\b", line.upper(), re.ASCII)
        if len(literals) == 1 and len(changes) > 1 and literals[0] != changes[0]:
            continue
        if line.endswith("吗") and line.startswith(("如果", "若", "当")):
            line += "？"
        if re.search(r"^这(?:个|种)联系|新属性.{0,12}作为候选码|闭包.{0,8}满足\s*BCNF"
                     r"|零分.{0,6}空值.{0,6}(?:未录入|缺考)", line, re.I):
            continue
        if (re.search(r"DISTINCT", line, re.I) and re.search(r"几行|多少行", line)
                and not re.search(r"[\d两二三四五六七八九十]+\s*(?:条|行)", line)):
            continue
        if ("BCNF" in task.upper() and "函数依赖" in line
                and not re.search(r"[A-Z]", re.sub(r"BCNF|3NF", "", line))):
            continue
        if not 7 <= len(line) <= 120 or not line.endswith(("?", "？")) or not (_terms(line) & terms):
            continue
        if not re.search(r"哪|谁|何|什么|怎么|怎样|为何|为什么|能否|是否|还是|几|多少|吗|会不会|能不能", line):
            continue
        # 不把重复原题或混同父表与子表键的提问交给学生。
        normalized = re.sub(r"[\s，。？?！：、]", "", line)
        # 只把作答原句改成一般疑问句，无法引导学生核对推导。
        if req.myAnswer and re.sub(r"[\s，。？?！：、]", "", req.myAnswer.casefold()) == normalized.removesuffix("吗").casefold():
            continue
        if re.search(r"联合主码|联合主键", task) and re.search(r"(?:是否为|是不是|是)(?:联合主码|联合主键)", normalized):
            continue
        # 改写问法但没有引入任何检查条件，仍然是重复提问。
        core = re.sub(r"(?:是哪些|有哪些|是什么|是多少|如何查询|怎么查询)$", "", normalized).replace("元", "")
        if re.search(r"去掉(?:重复列|投影列)|属性数量|哪些属性会|在父表中是否|左部是哪个|从候选码\s*[A-Z]", line):
            continue
        if re.search(r"去掉主码再投影|会怎样或|会发生什么|得到的结果会怎样|能否完成|你会如何|什么变化呢", line):
            continue
        if len(core) >= 8 and core in re.sub(r"[\s，。？?！：、元]", "", task):
            continue
        if re.search(r"\bWHERE\s+(?:COUNT|SUM|AVG|MAX|MIN)\s*\(", line, re.I | re.ASCII):
            continue
        if ("BCNF" in task.upper() and "3NF" in task.upper()
                and re.search(r"3NF.{0,8}不.{0,5}BCNF", line, re.I)
                and not re.search(r"决定因素|依赖左部|闭包|超码|候选码", line)):
            continue
        if "联合主码" in task and re.search(r"外码|外键", task) and re.search(
                r"同时.{0,15}表.{0,18}(?:主码|主键)|两个父表.{0,8}(?:主码|主键)", line):
            continue
        if re.search(r"下列|以下.{0,6}选项|哪个选项|哪一项", line):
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
        if (re.search(r"NOT\s+EXISTS", line, re.I) and "没有匹配行" in line
                and "有匹配行" in line.replace("没有匹配行", "") and "外层" in line):
            if not re.search(_EXCLUSION, task, re.I):
                continue
            line = "NOT EXISTS 的子查询分别返回零行和一行时，各自的外层记录是否保留？"
            if (len(answer) >= 2 and answer in line.casefold()) or contains_solution(req, line):
                continue
        return line
    return ""


def render(req: RagExplainRequest, question: str) -> str:
    name = label_for(req)
    statement = evidence(req) or f"请对照“{name}”的定义，先列出题目给出的条件和要求的结果。"
    action = check_action(req.questionText or "")
    if action:
        statement += ("" if statement.endswith(("。", "！", "？")) else "。") + action
    intro = "对照你的作答，" if (req.myAnswer or "").strip() else "尚未提供作答，"
    step = f"{intro}先核对“{name}”在本题中的使用条件。"
    task = stem((req.questionText or "")[:1000])
    step = _blocked_first_step(task, req.myAnswer or "") or step
    if _group_filter(task, req.myAnswer or ""):
        step = "你的作答用 WHERE COUNT 筛选整组。先取一行记录，判断只看这一行能否知道整组人数。"
    return (f"【错因定位】{step}\n"
            f"【完整讲解】{statement}\n【自查】{question}")
