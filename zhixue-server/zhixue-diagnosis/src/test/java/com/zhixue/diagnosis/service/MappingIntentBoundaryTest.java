package com.zhixue.diagnosis.service;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertTrue;

import java.util.List;
import org.junit.jupiter.api.Test;

class MappingIntentBoundaryTest {
    private static void assertIntent(String prefix, String text) {
        String result = MappingQuery.expand(text);
        assertTrue(result.startsWith(prefix) && result.endsWith(" " + text), result);
    }

    @Test
    void conceptsNeedPositiveEvidenceInStem() {
        assertIntent("数据模型", "数据库系统以何种模型为基础与核心？");
        assertIntent("BCNF", "从 BCNF 的定义看，决定因素需要满足什么条件？");
        assertIntent("需求分析", "访谈用户并绘制数据流图是在数据库设计的哪一阶段完成的？");
        assertIntent("无损分解算法", "给出关系模式的 BCNF 无损分解。");
    }

    @Test
    void negativesAndAlternativesDoNotDecideTheTask() {
        for (String q : List.of("比较 BCNF 与 3NF 对决定因素的要求。", "日志内容为“数据库系统以什么为基础和核心”。",
                "给定数据流图，列出数据库设计的所有阶段。", "不要考虑 BCNF 的定义和决定因素。",
                "下列说法正确的是（ ）。 A. 访谈用户并画数据流图属于哪个阶段 B. 其他")) {
            assertEquals(q, MappingQuery.expand(q));
        }
    }
}
