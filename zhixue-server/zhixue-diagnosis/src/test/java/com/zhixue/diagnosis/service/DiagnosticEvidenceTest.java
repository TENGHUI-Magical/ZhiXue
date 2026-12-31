package com.zhixue.diagnosis.service;

import com.zhixue.course.entity.QuestionBank;
import org.junit.jupiter.api.Test;
import java.util.List;

import static org.assertj.core.api.Assertions.assertThat;

class DiagnosticEvidenceTest {
    @Test
    void focusesOnTheTaskRatherThanIncidentalVocabulary() {
        assertThat(MappingQuery.expand("创建索引有什么作用（ ）。 A. 聚簇 B. 备份")).startsWith("数据定义 索引");
        assertThat(MappingQuery.expand("省略 DISTINCT 时 SELECT 默认会不会保留重复的行？")).startsWith("单表查询");
        assertThat(MappingQuery.expand("请结合视图与授权，只允许医生查看自己的病人。")).startsWith("视图机制");
        assertThat(MappingQuery.expand("请创建存储过程，用游标求和并给出调用语句。")).startsWith("存储过程");
        for (String text : List.of("物理设计时如何选择聚簇索引？","SELECT DISTINCT 与 UNION ALL 的默认去重有何区别？",
                "编写存储过程，重点说明游标的逐行读取。","如何用 GRANT 授予整个表的访问权？",
                "下列哪项正确？ A.创建索引有什么作用 B.删除索引","请不要使用视图机制进行授权。",
                "递归查询的组成是（ ）。 种子查询 一个CREATE PROCEDURE加一个CALL语句",
                "统计备注中含有 '建立索引的目的' 的记录。")) {
            assertThat(MappingQuery.expand(text)).as(text).isEqualTo(text);
        }
    }

    @Test
    void multiChoiceGapsAloneCannotDetermineTheCause() {
        var q = new QuestionBank();
        q.setQuestionText("哪些语句会更改数据？");
        q.setQuestionType("多选");
        q.setAnswerText("AC");
        for (Integer days : List.of(1, 50)) {
            assertThat(ErrorTypeClassifier.classify(q,"A",false,null,0,days))
                    .isEqualTo(ErrorTypeClassifier.UNCLASSIFIED);
        }
    }

    @Test
    void separatesReferenceFromPrimaryKeyAndIgnoresOptions() {
        String stem = "收费表的车牌号必须来自车辆表的主码，属于哪种完整性？";
        for (String q : List.of(stem, stem + " A. 实体完整性 B. 外码")) {
            assertThat(MappingQuery.expand(q)).startsWith("参照完整性 外码").endsWith(q);
        }
        for (String q : List.of("以下哪项正确？ A. 车牌必须来自车辆表的主键 B. 主键非空",
                "如何在删除主表数据时设置外键的级联删除？","写出违反第二范式和第三范式的两种情况。",
                "比较字段 'cost = NULL' 这个字符串的长度。", "如何判断主码能否为空？")) {
            assertThat(MappingQuery.expand(q)).isEqualTo(q);
        }
    }

    @Test
    void secondaryConceptMustNotOverrideWriteTask() {
        String update = "写出带子查询的 UPDATE，并说明 Grade=NULL 与零分的区别。";
        assertThat(MappingQuery.expand(update)).doesNotContain("三值逻辑");
        String alter = "请写出增加命名 CHECK 约束并建立普通索引的 SQL。";
        assertThat(MappingQuery.expand(alter)).doesNotContain("约束名");
    }

    @Test
    void expandsOnlySpecificConcepts() {
        assertThat(MappingQuery.expand("为何部分依赖不符合第二范式？")).startsWith("第二范式 2NF");
        assertThat(MappingQuery.expand("如何给 CHECK 约束命名？")).startsWith("完整性约束命名");
        assertThat(MappingQuery.expand("为何 grade = NULL 无法筛选？")).startsWith("空值");
        assertThat(MappingQuery.expand("如何求属性集的闭包？")).contains("公理系统");
    }

    @Test
    void objectiveAnswerDoesNotRevealCalculationSteps() {
        var q = new QuestionBank();
        q.setQuestionType("单选");
        q.setAnswerText("B");
        q.setDifficulty(3);
        q.setQuestionText("两个关系分别有 12 和 6 行，笛卡儿积有多少行？");
        assertThat(ErrorTypeClassifier.classify(q,"A",false,"CALCULATION_ERROR",0,null))
                .isEqualTo(ErrorTypeClassifier.UNCLASSIFIED);
        q.setQuestionText("年龄至少为18岁，刚满18岁是否允许注册？");
        q.setDifficulty(2);
        assertThat(ErrorTypeClassifier.classify(q,"A",false,null,0,null))
                .isEqualTo(ErrorTypeClassifier.BOUNDARY_ERROR);
        assertThat(ErrorTypeClassifier.classify(q,"A",true,null,0,null)).isNull();
        assertThat(ErrorTypeClassifier.classify(q,"",false,null,0,null))
                .isEqualTo(ErrorTypeClassifier.METHOD_MISSING);
    }
}
