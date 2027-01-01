package com.zhixue.diagnosis.service;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertTrue;

import java.util.List;
import org.junit.jupiter.api.Test;

class MappingTaskContrastTest {
    private static void expect(String prefix, String text) {
        String expanded = MappingQuery.expand(text);
        assertTrue(expanded.startsWith(prefix + " ") && expanded.endsWith(" " + text), expanded);
    }

    @Test
    void distinguishFoundationAndDesignPhases() {
        expect("数据模型", "什么是数据库系统的基础和核心？");
        expect("数据模型", "数据库系统的核心与基础是（ ）。 A. 物理阶段 B. 其他");
        expect("实体与属性划分", "分析配送子系统，列出实体、属性并说明实体间联系类型。");
        expect("概念模型与", "在 E-R 图中解释实体、属性和联系的含义。");
    }

    @Test
    void distinguishGeneralIntegrityFromReferenceConditions() {
        expect("关系模型的完整性约束", "概述关系模型中有哪些完整性约束，并解释其中的外码取值范围。");
        expect("参照完整性与外码", "参照完整性要求外码非空时必须满足什么？");
        expect("参照完整性定义", "创建表时如何声明参照完整性？");
    }

    @Test
    void separateStorageAndBenefitsAndSeparateLogicalSplitsFromNormalization() {
        expect("视图的定义", "比较视图与基本表实际保存的数据。");
        expect("视图的定义", "关于基本表和视图的叙述，错误的是（ ）。");
        expect("数据模型的优化", "按属性列拆分关系模式，垂直分解必须满足哪些要求？");
        expect("无损分解算法", "已知 F={A→B}，给出 BCNF 无损分解。");
    }

    @Test
    void doNotTreatBackgroundOptionsAndQuotedTasksAsEvidence() {
        for (String text : List.of(
                "数据库系统设计的核心阶段是什么？",
                "比较视图与基本表在安全保护方面的优点。",
                "列举视图对基本表的作用。",
                "用关系代数做水平分解与垂直分解有什么不同？",
                "在物理存储中，磁盘水平分解的代价是多少？",
                "哪个正确？ A. 数据库系统的核心和基础是数据模型 B. 其他",
                "日志中出现“视图与基本表实际存储”的次数是多少？",
                "不要讨论参照完整性中的外码取值规则。",
                "判断 BCNF 垂直分解是否保持函数依赖。")) {
            assertEquals(text, MappingQuery.expand(text), text);
        }
    }

    @Test
    void separateDataCollectionFromManagementSoftware() {
        expect("数据库的4个基本概念", "数据库和数据库管理系统能否互换使用？试区分两者。");
        expect("数据库的4个基本概念", "比较 DB 与 DBMS 的区别。");
        expect("嵌套查询与相关子查询", "在多行子查询中，NOT IN 遇到空值会怎样？");
        for (String task : List.of("不讨论数据库与数据库管理系统的区别。", "数据库系统与文件系统有什么区别？",
                "数据库和数据库管理系统的管理员职责有什么不同？")) {
            assertTrue(!MappingQuery.expand(task).startsWith("数据库的4个基本概念"));
        }
    }

    @Test
    void separatePhaseOutputsAndAntiJoinFromOtherTasks() {
        expect("数据库设计过程中的各级模式", "概念结构设计和物理设计各形成什么层次的模式？");
        expect("嵌套查询", "使用 NOT EXISTS 查询从未借书的人。");
        assertTrue(!MappingQuery.expand("不要使用 NOT EXISTS 查询缺课记录").startsWith("嵌套查询"));
        assertTrue(!MappingQuery.expand("讨论物理设计中索引的存储代价").startsWith("数据库设计过程中的各级模式"));
    }
}
