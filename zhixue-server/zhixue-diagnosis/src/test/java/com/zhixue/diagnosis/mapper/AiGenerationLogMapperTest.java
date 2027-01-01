package com.zhixue.diagnosis.mapper;

import com.baomidou.mybatisplus.core.MybatisConfiguration;
import org.junit.jupiter.api.Test;

import java.time.LocalDateTime;
import java.util.HashMap;
import java.util.List;
import java.util.Map;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertTrue;
import static org.junit.jupiter.api.Assertions.assertFalse;

/** 检查 MyBatis 实际生成的 SQL，覆盖有筛选、无筛选和无课程三种查询。 */
class AiGenerationLogMapperTest {
    @Test
    void optionalFiltersBindIndependentlyOfThePage() {
        var config = new MybatisConfiguration();
        config.addMapper(AiGenerationLogMapper.class);
        var columns = Map.of("from", "l.created_at >= ?", "to", "l.created_at <= ?", "kpId", "e.kp_id = ?");
        columns.forEach((key, condition) -> {
            var args = Map.of("courseIds", List.of(1L), key, key.equals("kpId") ? "KP7" : LocalDateTime.MIN);
            for (String method : List.of("countForReview", "selectForReview", "selectForReviewExport")) {
                var bound = config.getMappedStatement(AiGenerationLogMapper.class.getName() + "." + method)
                        .getBoundSql(args);
                columns.values().forEach(column -> assertEquals(column.equals(condition), bound.getSql().contains(column)));
                assertEquals(key, bound.getParameterMappings().get(0).getProperty());
            }
        });
    }

    @Test
    void countPageAndExportBindIdenticalScopeAndFilters() {
        var config = new MybatisConfiguration();
        config.addMapper(AiGenerationLogMapper.class);
        for (Boolean reviewed : new Boolean[]{null, true, false}) {
            for (var courses : List.of(List.of(-1L), List.of(12345L, 23456L))) {
                var params = new HashMap<String, Object>(Map.of("courseIds", courses, "limit", 10, "offset", 20));
                params.put("reviewed", reviewed);
                if (reviewed != null) {
                    params.put("kpId", "KP0201");
                    params.put("from", LocalDateTime.of(2026, 12, 31, 0, 0));
                    params.put("to", LocalDateTime.of(2027, 1, 1, 23, 59, 59));
                }
                String expected = null;
                for (String method : List.of("countForReview", "selectForReview", "selectForReviewExport")) {
                    var statement = config.getMappedStatement(AiGenerationLogMapper.class.getName() + "." + method);
                    var bound = statement.getBoundSql(params);
                    String sql = bound.getSql().replaceAll("\\s+", " ").trim();
                    String filter = sql.substring(sql.indexOf(" WHERE ")).split(" ORDER BY ")[0];
                    if (expected == null) expected = filter;
                    assertEquals(expected, filter);
                    assertTrue(filter.contains("q.course_id IS NOT NULL"));
                    assertTrue(filter.contains("NOT EXISTS") && filter.contains("q.course_id NOT IN"));
                    assertEquals(reviewed != null, filter.contains("e.kp_id = ?"));
                    assertEquals(Boolean.TRUE.equals(reviewed), filter.contains("l.reviewed_at IS NOT NULL"));
                    assertEquals(Boolean.FALSE.equals(reviewed), filter.contains("l.reviewed_at IS NULL"));
                    assertEquals(courses.size() + (reviewed == null ? 0 : 3), filter.chars().filter(c -> c == '?').count());
                    assertEquals(method.equals("selectForReview"), sql.contains("LIMIT ? OFFSET ?"));
                    if (method.endsWith("Export")) {
                        assertFalse(sql.contains("content_text") || sql.contains("l.*"));
                    }
                }
            }
        }
    }
}
