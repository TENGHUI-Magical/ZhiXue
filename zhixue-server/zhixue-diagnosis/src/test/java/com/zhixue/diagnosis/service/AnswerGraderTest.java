package com.zhixue.diagnosis.service;

import com.zhixue.course.entity.QuestionBank;
import org.junit.jupiter.api.Test;

import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertTrue;

/**
 * 判断题判分：中文/符号/英文等价写法必须归一，空答案判错（P1-1）。
 */
class AnswerGraderTest {

    @Test
    void judgeAcceptsChineseAndSymbolEquivalents() {
        assertTrue(AnswerGrader.grade(question("判断", "对"), "正确", null).correct());
        assertTrue(AnswerGrader.grade(question("判断", "√"), "对", null).correct());
        assertTrue(AnswerGrader.grade(question("判断题", "T"), "是", null).correct());
        assertTrue(AnswerGrader.grade(question("判断", "错"), "×", null).correct());
        assertTrue(AnswerGrader.grade(question("判断", "F"), "错误", null).correct());
    }

    /** 全大写英文 TRUE/FALSE 也按判断题归一：整串别名先于字母数字归一命中，不与 T/F 原样分支打架。 */
    @Test
    void judgeAcceptsFullEnglishWords() {
        assertTrue(AnswerGrader.grade(question("判断", "T"), "TRUE", null).correct());
        assertTrue(AnswerGrader.grade(question("判断", "对"), "true", null).correct());
        assertTrue(AnswerGrader.grade(question("判断", "F"), "FALSE", null).correct());
        assertFalse(AnswerGrader.grade(question("判断", "对"), "FALSE", null).correct());
    }

    @Test
    void judgeWrongAnswerIsRejected() {
        assertFalse(AnswerGrader.grade(question("判断", "对"), "错", null).correct());
        assertFalse(AnswerGrader.grade(question("判断", "F"), "T", null).correct());
    }

    @Test
    void judgeEmptyAnswerIsWrong() {
        assertFalse(AnswerGrader.grade(question("判断", "对"), "", null).correct());
        assertFalse(AnswerGrader.grade(question("判断", "对"), null, null).correct());
    }

    @Test
    void judgeIsAlwaysAutoGradedIgnoringSelfReport() {
        AnswerGrader.Grading grading = AnswerGrader.grade(question("判断", "对"), "错", true);
        assertTrue(AnswerGrader.AUTO.equals(grading.mode()));
        assertFalse(grading.correct());
    }

    @Test
    void fullWidthOptionIsNormalized() {
        assertTrue(AnswerGrader.grade(question("单选", "B"), "Ｂ", null).correct());
    }

    @Test
    void negativeTextCannotTurnIntoASelectedOption() {
        assertFalse(AnswerGrader.grade(question("单选", "A"), "不选A", true).correct());
        assertFalse(AnswerGrader.grade(question("多选", "AB"), "选A，不选B", true).correct());
        assertFalse(AnswerGrader.grade(question("单选", "T"), "对", true).correct());
        assertTrue(AnswerGrader.grade(question("多选", "AB"), "Ｂ、A、A", false).correct());
        assertTrue(AnswerGrader.grade(question("单选", "B"), " b. ", false).correct());
    }

    @Test
    void invalidObjectiveKeyMustNotCountAsAStudentMistake() {
        for (var q : java.util.List.of(question("单选", null), question("多选", "  "),
                question("判断", "待确认"), question("单选", "AB"))) {
            org.junit.jupiter.api.Assertions.assertThrows(com.zhixue.common.exception.BizException.class,
                    () -> AnswerGrader.grade(q, "A", true));
        }
    }

    private QuestionBank question(String type, String answer) {
        QuestionBank question = new QuestionBank();
        question.setQId("Q_0201");
        question.setQuestionType(type);
        question.setAnswerText(answer);
        return question;
    }
}
