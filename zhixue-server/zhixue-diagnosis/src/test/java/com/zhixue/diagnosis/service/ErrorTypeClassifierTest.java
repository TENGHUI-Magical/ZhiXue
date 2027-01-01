package com.zhixue.diagnosis.service;

import com.zhixue.course.entity.QuestionBank;
import org.junit.jupiter.api.Test;

import static org.assertj.core.api.Assertions.assertThat;

/**
 * 错因推断单测（05 §2.7）：客观题规则、主观题自评、默认值兜底。
 */
class ErrorTypeClassifierTest {

    @Test
    void correctAnswerHasNoErrorType() {
        assertThat(ErrorTypeClassifier.classify(question("单选", "B", 2), "B", true,
                null, 0, null)).isNull();
    }

    @Test
    void singleChoiceAloneIsInsufficient() {
        assertThat(ErrorTypeClassifier.classify(question("单选", "B", 2), "A", false,
                null, 0, 10)).isEqualTo(ErrorTypeClassifier.UNCLASSIFIED);
    }

    @Test
    void difficultyAloneIsNotBoundaryEvidence() {
        assertThat(ErrorTypeClassifier.classify(question("单选", "B", 3), "A", false,
                null, 0, null)).isEqualTo(ErrorTypeClassifier.UNCLASSIFIED);
    }

    @Test
    void secondAttemptDoesNotProveConceptConfusion() {
        assertThat(ErrorTypeClassifier.classify(question("单选", "B", 3), "A", false,
                null, 1, null)).isEqualTo(ErrorTypeClassifier.UNCLASSIFIED);
    }

    @Test
    void partialSelectionDoesNotProveOmission() {
        assertThat(ErrorTypeClassifier.classify(question("多选", "ABC", 2), "AC", false,
                null, 0, 7)).isEqualTo(ErrorTypeClassifier.UNCLASSIFIED);
    }

    @Test
    void longGapDoesNotProveForgetting() {
        assertThat(ErrorTypeClassifier.classify(question("多选", "ABC", 2), "AC", false,
                null, 0, 45)).isEqualTo(ErrorTypeClassifier.UNCLASSIFIED);
    }

    /** 缺少历史信息时也不能从选项直接定性。 */
    @Test
    void partialSelectionWithoutHistoryRemainsUnclassified() {
        assertThat(ErrorTypeClassifier.classify(question("多选", "ABC", 2), "AC", false,
                null, 0, null)).isEqualTo(ErrorTypeClassifier.UNCLASSIFIED);
    }

    @Test
    void distractorDoesNotProveConceptConfusion() {
        assertThat(ErrorTypeClassifier.classify(question("多选", "ABC", 2), "ABD", false,
                null, 0, 3)).isEqualTo(ErrorTypeClassifier.UNCLASSIFIED);
    }

    @Test
    void emptyAnswerIsMethodMissing() {
        assertThat(ErrorTypeClassifier.classify(question("单选", "B", 1), "", false,
                null, 0, null)).isEqualTo(ErrorTypeClassifier.METHOD_MISSING);
    }

    @Test
    void subjectiveUsesSelfReportedType() {
        assertThat(ErrorTypeClassifier.classify(question("简答", "参考答案", 2), "我的答案", false,
                "CALCULATION_ERROR", 0, null)).isEqualTo(ErrorTypeClassifier.CALCULATION_ERROR);
    }

    @Test
    void subjectiveWithoutSelectionDefaultsToUnclassified() {
        assertThat(ErrorTypeClassifier.classify(question("简答", "参考答案", 2), "我的答案", false,
                null, 0, null)).isEqualTo(ErrorTypeClassifier.UNCLASSIFIED);
        assertThat(ErrorTypeClassifier.classify(question("简答", "参考答案", 2), "我的答案", false,
                "UNKNOWN_KEY", 0, null)).isEqualTo(ErrorTypeClassifier.UNCLASSIFIED);
    }

    @Test
    void missingAnswerTextIsUnclassifiedNotGuess() {
        assertThat(ErrorTypeClassifier.classify(question("单选", "", 2), "A", false,
                null, 0, null)).isEqualTo(ErrorTypeClassifier.UNCLASSIFIED);
    }

    private QuestionBank question(String type, String answer, int difficulty) {
        QuestionBank question = new QuestionBank();
        question.setQId("Q_0201");
        question.setQuestionType(type);
        question.setAnswerText(answer);
        question.setDifficulty(difficulty);
        return question;
    }

    /** 作答次数包含答对的记录，无法由次数推断不会做。 */
    @Test
    void repeatedAttemptsAloneDoNotRevealTheCause() {
        QuestionBank single = question("单选", "B", 2);
        for (int count : new int[]{1, 2, 10}) {
            assertThat(ErrorTypeClassifier.classify(single, "A", false, null, count, null))
                    .isEqualTo(ErrorTypeClassifier.UNCLASSIFIED);
        }
        single.setQuestionText("最多10支，至少5支，刚好5支是否足够？");
        assertThat(ErrorTypeClassifier.classify(single, "A", false, null, 5, null))
                .isEqualTo(ErrorTypeClassifier.UNCLASSIFIED);
    }

    /** 仍然只观察到选项差异，不能从第三次作答推断学生的方法。 */
    @Test
    void repeatedPartialOrDistractorStillNeedsEvidence() {
        QuestionBank multi = question("多选", "ABC", 2);
        for (String selected : new String[]{"AC", "ABD"}) {
            assertThat(ErrorTypeClassifier.classify(multi, selected, false, null, 2, 3))
                    .isEqualTo(ErrorTypeClassifier.UNCLASSIFIED);
        }
    }

    /** 快路径：不依赖历史信号的分支直接定案，调用方可跳过 DB 查询。 */
    @Test
    void quickVerdictCoversHistoryIndependentBranches() {
        assertThat(ErrorTypeClassifier.quickVerdict(question("简答", "参考答案", 2), "我的答案",
                "CALCULATION_ERROR")).contains(ErrorTypeClassifier.CALCULATION_ERROR);
        assertThat(ErrorTypeClassifier.quickVerdict(question("简答", "参考答案", 2), "我的答案",
                null)).contains(ErrorTypeClassifier.UNCLASSIFIED);
        assertThat(ErrorTypeClassifier.quickVerdict(question("单选", "B", 1), "",
                null)).contains(ErrorTypeClassifier.METHOD_MISSING);
        assertThat(ErrorTypeClassifier.quickVerdict(question("单选", "", 1), "A",
                null)).contains(ErrorTypeClassifier.UNCLASSIFIED);
        assertThat(ErrorTypeClassifier.quickVerdict(null, "A", null))
                .contains(ErrorTypeClassifier.UNCLASSIFIED);
    }

    /** 客观题作答完整时快路径不越权判案，留给题干端点判断。 */
    @Test
    void quickVerdictLeavesObjectiveAnsweredCasesToFullClassification() {
        assertThat(ErrorTypeClassifier.quickVerdict(question("单选", "B", 2), "A", null)).isEmpty();
        assertThat(ErrorTypeClassifier.quickVerdict(question("多选", "ABC", 2), "AC", null)).isEmpty();
    }

    @Test
    void endpointNeedsOneExplicitThresholdInTheQuestionItself() {
        QuestionBank q = question("判断", "B", 2);
        for (String text : new String[]{
                "库存不小于5件且不多于10件，刚好5件能入库吗？",
                "费用至少为10元，以下说法是否错误？恰好10元不符合要求。",
                "费用至少为10元，问用哪个字段筛选？A 价格等于10 B 库存",
                "不要求年龄至少18岁，刚满18岁是否允许注册？",
                "上限不超过1,000元，正好1元能否报销？",
                "长度至少1米，恰好1厘米合格吗？",
                "至少5人且每队限8人，刚好5人能否报名？"
        }) {
            q.setQuestionText(text);
            assertThat(ErrorTypeClassifier.classify(q, "A", false, null)).as(text)
                    .isEqualTo(ErrorTypeClassifier.UNCLASSIFIED);
        }
        q.setQuestionText("费用不超过 10 元，恰好 10 元是否可以报销？");
        assertThat(ErrorTypeClassifier.classify(q, "A", false, null))
                .isEqualTo(ErrorTypeClassifier.BOUNDARY_ERROR);
    }
}
