package com.zhixue.diagnosis.service;

import com.zhixue.course.entity.QuestionBank;
import org.junit.jupiter.api.Test;

import java.time.LocalDateTime;
import java.util.List;
import java.util.Locale;
import java.util.Random;

import static org.junit.jupiter.api.Assertions.*;

class LearningPropertyTest {
    private static QuestionBank question(String type, String answer) {
        var q = new QuestionBank();
        q.setQuestionType(type);
        q.setAnswerText(answer);
        return q;
    }

    @Test
    void judgeAliasesAgreeInBothDirectionsAndIgnoreSelfReport() {
        var yes = List.of("T", "正确", "对", "是", "\u221a", "y", "YES", "true", "ＴＲＵＥ");
        var no = List.of("F", "错误", "错", "否", "\u00d7", "N", "no", "False", "ＦＡＬＳＥ");
        for (String type : List.of("判断", "判断题")) {
            for (var reference : List.of(yes, no)) {
                for (String key : reference) {
                    var q = question(type, key);
                    for (var answers : List.of(yes, no, List.of("", " ", "???"))) {
                        for (String answer : answers) {
                            for (Boolean report : new Boolean[]{null, true, false}) {
                                var actual = AnswerGrader.grade(q, " " + answer + "\t", report);
                                assertEquals(new AnswerGrader.Grading("AUTO", reference.contains(answer)),
                                        actual, key + "/" + answer + "/" + report);
                            }
                        }
                    }
                }
            }
        }
    }

    @Test
    void multiChoiceIsSetEqualityAcrossAllSubsetsRegardlessOfOrderAndDuplicates() {
        for (int key = 1; key < 16; key++) {
            var q = question("多选", choices(key));
            for (int input = 0; input < 16; input++) {
                String reversed = new StringBuilder(choices(input)).reverse().toString().toLowerCase(Locale.ROOT);
                String response = reversed + "，" + choices(input);
                assertEquals(key == input, AnswerGrader.grade(q, response, key != input).correct(), key + "/" + input);
            }
        }
        for (int i = 0; i < 4; i++) {
            assertTrue(AnswerGrader.grade(question("单选", choices(1 << i)), "" + (char)('ａ' + i), false).correct());
        }
    }

    private static String choices(int mask) {
        StringBuilder result = new StringBuilder();
        for (int i = 0; i < 4; i++) {
            if ((mask & (1 << i)) != 0) result.append("ABCD".charAt(i));
        }
        return result.toString();
    }

    @Test
    void attemptsAloneCannotSupplyMissingEvidence() {
        // 旧的第三次阈值已被证据规则替代。改变次数、时隔或难度不得制造新错因。
        for (String type : List.of("单选", "判断", "多选")) {
            var q = question(type, type.equals("多选") ? "AB" : "B");
            for (int n : new int[]{0, 1, 2, 3, 9, 1000}) {
                for (Integer days : new Integer[]{null, 0, 1, 30, 180}) {
                    q.setDifficulty(n % 3 + 1);
                    assertEquals("UNCLASSIFIED", ErrorTypeClassifier.classify(q, "A", false,
                            "CALCULATION_ERROR", n, days), type + "/" + n + "/" + days);
                    assertEquals("METHOD_MISSING", ErrorTypeClassifier.classify(q, " ", false, null, n, days));
                    assertNull(ErrorTypeClassifier.classify(q, "B", true, null, n, days));
                }
            }
        }
    }

    @Test
    void onlyASingleMatchingEndpointInTheStemIsEvidence() {
        var q = question("单选", "B");
        for (int limit : new int[]{1, 10, 18, 99, 1000, 99999999}) {
            for (String op : List.of("至少", "至多", "不超过", "大于")) {
                String stem = "数量" + op + limit + "件，恰好" + limit;
                q.setQuestionText(stem + "件是否保留？");
                assertEquals("BOUNDARY_ERROR", ErrorTypeClassifier.classify(q, "A", false, null), stem);
                for (String ambiguous : List.of(stem + "元", "下列哪项正确？ A. " + stem + "件",
                        stem + "件或超过20件", "不要求" + stem + "件", stem + "0件")) {
                    q.setQuestionText(ambiguous);
                    assertEquals("UNCLASSIFIED", ErrorTypeClassifier.classify(q, "A", false, null), ambiguous);
                }
            }
        }
    }

    @Test
    void taskTermsDoNotComeFromChoicesQuotesOrCommandMentions() {
        for (String cmd : List.of("UPDATE", "DELETE", "INSERT", "ALTER TABLE", "CREATE VIEW", "CREATE INDEX", "UNION")) {
            for (String token : List.of(cmd, cmd.toLowerCase(Locale.ROOT))) {
                for (String text : List.of("统计备注中含有 '" + token + "' 的记录。",
                        "请编写 SQL 查询，统计操作日志中 " + token + " 命令的出现次数。",
                        "哪个选项正确？ A. 编写 " + token + " 语句 B. 以上都不对")) {
                    assertEquals(text, MappingQuery.expand(text), text);
                }
            }
        }
        for (String suffix : List.of("", " A. 创建视图 B. 主码", " A、SELECT B、UPDATE")) {
            String stem = "收费表的车牌号必须来自车辆表的主码，属于哪种完整性？" + suffix;
            assertTrue(MappingQuery.expand(stem).startsWith("参照完整性 外码"), stem);
            assertTrue(MappingQuery.expand(stem).endsWith(stem));
        }
        for (int n = 2990; n <= 3000; n++) {
            String text = "请写出按日期建立普通索引的 SQL。";
            String padded = text + "甲".repeat(n - text.length());
            assertEquals(padded, MappingQuery.expand(padded));
        }
    }

    @Test
    void masteryFollowsIndependentEvidenceAndCompleteDayHalfLives() {
        var now = LocalDateTime.of(2026, 1, 2, 0, 1);
        var random = new Random(0x462be2c);
        for (int halfLife : new int[]{1, 7, 30, 45}) {
            var calc = new MasteryCalculator(halfLife);
            for (int i = 0; i < 80; i++) {
                int age = random.nextInt(181);
                var then = now.minusDays(age).minusSeconds(random.nextInt(86400));
                double correct = calc.correctWeight(then, now);
                assertEquals(correct / 2, calc.correctWeight(then.minusDays(halfLife), now), 1e-12);
                assertEquals(.8 * correct, calc.errorWeight("UNCLASSIFIED", then, now), 1e-12);
                assertEquals(calc.correctWeight(now.minusDays(age), now), correct);
                double wrong = random.nextDouble() * 20;
                var estimate = calc.estimate(correct, wrong);
                double mean = estimate.mean();
                assertEquals((2 + correct) / (4 + correct + wrong), mean, 1e-12);
                assertEquals(mean, calc.masteryMean(correct, wrong));
                assertTrue(0 <= estimate.low() && estimate.low() <= mean && mean <= estimate.high()
                        && estimate.high() <= 1);
                assertTrue(calc.masteryMean(correct + 1, wrong) > mean);
                assertTrue(calc.masteryMean(correct, wrong + 1) < mean);
            }
        }
    }

    @Test
    void practiceClockIsTranslationInvariantAndRejectsExpiredStarts() {
        for (long start : new long[]{0, 1234567890123L, 2208988800000L}) {
            assertNull(PracticeService.computeCostSeconds(null, start));
            for (int seconds : new int[]{0, 1, 9, 60, 1799, 1800, 1801}) {
                for (int ms : new int[]{-1, 0, 1, 999}) {
                    int elapsed = seconds * 1000 + ms;
                    Integer expected = elapsed > 1_800_000 ? null : Math.max(0, elapsed / 1000);
                    assertEquals(expected, PracticeService.computeCostSeconds(start, start + elapsed),
                            start + "/" + elapsed);
                }
            }
        }
    }
}
