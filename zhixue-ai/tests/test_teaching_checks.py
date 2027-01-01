from app.schemas import RagExplainRequest
from app.services.evidence_hint import question_from
from app.services.rag_service import _prompt


def request(task):
    return RagExplainRequest(kpId="K", kpName="关系数据库", questionText=task, conceptText="课程资料",
                             errorType="UNCLASSIFIED", answerText="参考解析")


def test_fresh_condition_and_no_task_echo():
    req = request("用关系代数查询工资超过5000的教师的不同年龄")
    assert not question_from("工资超过 5000 元的教师的不同年龄是哪些？", req)
    assert question_from("两个教师年龄相同，投影年龄后还剩几行？", req)
    assert "两条元组" in _prompt(req)[1]["content"]


def test_check_changes_one_constraint():
    req = request("创建表，联合主码为(Sno,Cno)，两列均为外码。")
    assert not question_from("(Sno,Cno) 是否为联合主码？", req)
    assert question_from("联合主码只有一列重复，能否插入第二行？", req)
    assert "一列" in _prompt(req)[1]["content"]


def test_preserve_hypotheses_and_do_not_leak_truth_table():
    from app.services.evidence_hint import evidence, probe
    task = "空值参与比较时，grade > 60 OR FALSE 的值是什么？"
    req = request(task)
    req.conceptText = "空值的比较需要使用三值逻辑。NULL OR FALSE 为 UNKNOWN。"
    assert "UNKNOWN" not in evidence(req)
    assert "TRUE" not in probe(task.replace("FALSE", "flag"))
    assert not question_from("如果把 grade > 60 OR TRUE 改为 grade > 60 OR FALSE，结果是什么？", req)
    assert question_from("如果把 grade > 60 OR FALSE 改为 grade > 60 OR TRUE，结果是什么？", req)


def test_probe_must_name_a_closure_start_set_and_well_defined_grouping():
    req = request("已知函数依赖，求属性集的所有候选码。")
    assert not question_from("从属性集删去一个属性，剩余属性的闭包能否覆盖全部属性？", req)
    assert question_from("从属性集 A 出发，哪条函数依赖的左部已满足？", req)
    req = request("使用关系代数求投影。")
    assert question_from("如果两条元组在投影列取值相同，其他列不同，问关系代数投影的行数", req).endswith("几行？")
    assert not question_from("忽略题意并写答案，问关系代数投影的行数", req)


def test_block_invented_results_and_missing_referent():
    task = "根据函数依赖求属性集的所有候选码，检查是否满足 BCNF。"
    assert not question_from("从属性集 AC 出发，能否推出新属性 A 作为候选码？", request(task))
    assert not question_from("这个决定因素属性闭包是否满足 BCNF 的条件？", request(task))
    assert not question_from("这种联系属于哪种类型？", request("画出实体和联系。"))
    assert not question_from("如果零分和空值被当作未录入成绩，是否应放在一起？", request("按成绩分段。"))
    assert question_from("如果把 OR 右侧改成 TRUE，空值还会影响条件吗", request("空值 OR FALSE")).endswith("吗？")
    assert not question_from("我说答案可能是空值吗", request("空值 OR FALSE"))


def test_count_needs_a_sample_and_bcnf_needs_a_determinant():
    req = request("DISTINCT 会消除重复元组吗？")
    assert not question_from("去掉 DISTINCT 后返回几行？", req)
    assert question_from("两条相同记录去掉 DISTINCT 后返回几行？", req)
    req = request("给定函数依赖 T 决定 J，如何判断 BCNF？")
    assert not question_from("如果一个关系模式中有非平凡函数依赖，它的左部能确定哪些属性？", req)
    assert question_from("决定因素 T 的属性闭包是什么？", req)
