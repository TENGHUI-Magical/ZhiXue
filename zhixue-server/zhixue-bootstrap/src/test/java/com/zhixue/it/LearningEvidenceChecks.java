package com.zhixue.it;

import com.zhixue.course.mapper.QuestionBankMapper;
import com.zhixue.diagnosis.mapper.PracticeRecordMapper;
import org.springframework.jdbc.core.JdbcTemplate;

import java.io.IOException;
import java.nio.file.Files;
import java.time.LocalDateTime;
import java.util.List;
import java.util.regex.Pattern;

import static org.assertj.core.api.Assertions.assertThat;
import static org.junit.jupiter.api.Assertions.assertAll;

/** 集成测试的讲解版本、同日作答与停用知识点检查。 */
final class LearningEvidenceChecks {
    private LearningEvidenceChecks() {}

    /** 由模拟上游读取实际 Python 版本。若 Java 与 Python 版本不一致，缓存命中断言仍会失败。 */
    static String aiPromptVersion() throws IOException {
        var root = ContractSchemaComparator.openapiPath().getParent().getParent();
        String source = Files.readString(root.resolve("zhixue-ai/app/services/rag_service.py"));
        var match = Pattern.compile("(?m)^PROMPT_VERSION\\s*=\\s*\"([\\w.-]+)\"").matcher(source);
        if (!match.find()) throw new IllegalStateException("未找到讲解提示词版本");
        return match.group(1);
    }

    static void verify(PracticeRecordMapper practices, QuestionBankMapper questions, JdbcTemplate db, long student) {
        var time = LocalDateTime.of(2026, 10, 2, 12, 0);
        var first = time.minusDays(30).minusHours(4);
        var last = first.plusHours(12);
        for (var at : List.of(first, last)) {
            db.update("INSERT INTO practice_record (user_id, q_id, kp_id, source, is_correct, created_at) "
                    + "VALUES (?, 'Q_0201', 'KP0201', 'SELF', 1, ?)", student, at);
        }
        var rows = practices.aggregateByUserKp(List.of("Q_0201"), List.of(student), 30, time, time.minusDays(180));
        assertThat(rows).hasSize(1);
        var row = rows.getFirst();
        var pool = List.of("KP0201", "KP0202");
        // 题库中 Q_0219 主点为 KP0202，另关联 KP0201。
        assertThat(questions.selectByKpIdsIncludeSecondary(1L, List.of("KP0201")))
                .anyMatch(q -> "Q_0219".equals(q.getQId()));
        try {
            db.update("UPDATE knowledge_point SET is_active=0 WHERE kp_id='KP0201'");
            var after = questions.selectByKpIdsIncludeSecondary(1L, pool);
            assertAll(
                    () -> assertThat(row.getEvents()).isEqualTo(1),
                    () -> assertThat(row.getSuccessWeight()).isEqualTo(.5),
                    () -> assertThat(row.getLastCorrectAt()).isEqualTo(last),
                    () -> assertThat(after).anyMatch(q -> "Q_0219".equals(q.getQId()))
                            .noneMatch(q -> "KP0201".equals(q.getPrimaryKpId())),
                    () -> assertThat(questions.selectByKpIdsIncludeSecondary(1L, List.of("KP0201"))).isEmpty());
        } finally {
            db.update("UPDATE knowledge_point SET is_active=1 WHERE kp_id='KP0201'");
        }
    }
}
