package com.zhixue.diagnosis.service;

import cn.dev33.satoken.stp.StpUtil;
import com.baomidou.mybatisplus.core.MybatisConfiguration;
import com.baomidou.mybatisplus.core.metadata.TableInfoHelper;
import com.zhixue.common.api.ErrorCode;
import com.zhixue.common.exception.BizException;
import com.zhixue.course.entity.QuestionBank;
import com.zhixue.course.service.CourseService;
import com.zhixue.course.service.KnowledgePointService;
import com.zhixue.course.service.QuestionBankService;
import com.zhixue.diagnosis.dto.ReviewSubmitRequest;
import com.zhixue.diagnosis.entity.AiGenerationLog;
import com.zhixue.diagnosis.entity.StudentErrorRecord;
import com.zhixue.diagnosis.mapper.AiGenerationLogMapper;
import com.zhixue.diagnosis.mapper.StudentErrorRecordMapper;
import com.zhixue.user.service.UserQueryService;
import org.apache.ibatis.builder.MapperBuilderAssistant;
import org.junit.jupiter.api.BeforeAll;
import org.junit.jupiter.api.Test;
import tools.jackson.databind.ObjectMapper;

import java.io.ByteArrayOutputStream;
import java.nio.charset.StandardCharsets;
import java.time.LocalDateTime;
import java.util.List;
import java.util.Locale;
import java.util.Map;
import java.util.stream.LongStream;

import static org.junit.jupiter.api.Assertions.*;
import static org.mockito.ArgumentMatchers.*;
import static org.mockito.Mockito.*;

class ReviewPropertyTest {
    private final AiGenerationLogMapper logs = mock(AiGenerationLogMapper.class);
    private final StudentErrorRecordMapper errors = mock(StudentErrorRecordMapper.class);
    private final CourseService courses = mock(CourseService.class);
    private final QuestionBankService bank = mock(QuestionBankService.class);
    private final UserQueryService users = mock(UserQueryService.class);
    private final KnowledgePointService points = mock(KnowledgePointService.class);
    private final TeacherReviewService write = new TeacherReviewService(logs, errors, points,
            bank, users, new ObjectMapper(), courses);
    private final ExplainQueryService read = new ExplainQueryService(logs, points, new ObjectMapper(), courses);

    @BeforeAll
    static void init() {
        TableInfoHelper.initTableInfo(new MapperBuilderAssistant(new MybatisConfiguration(), ""), AiGenerationLog.class);
    }

    private AiGenerationLog row(long id) {
        var row = new AiGenerationLog();
        row.setScene("RAG");
        row.setLogPk(id);
        row.setLogId("L" + id);
        row.setExplainId("E" + id);
        row.setUserId(8L);
        row.setContentText("不应导出正文");
        return row;
    }

    @Test
    void readAndWriteRequireEveryLinkedCourseOrTheCreatorForUnattributedLogs() {
        var row = row(1);
        when(logs.selectOne(any())).thenReturn(row);
        when(logs.selectById(1L)).thenReturn(row);
        when(logs.update(isNull(), any())).thenReturn(1);
        var request = new ReviewSubmitRequest(3, "请补充", "RETURN");
        List<List<Long>> sets = List.of(List.of(), List.of(1L), List.of(2L), List.of(1L, 2L));
        try (var stp = mockStatic(StpUtil.class)) {
            stp.when(StpUtil::getLoginIdAsLong).thenReturn(7L);
            stp.when(() -> StpUtil.hasRole("TEACHER")).thenReturn(true);
            for (var managed : sets) {
                when(courses.listActiveCourseIdsByTeacher(7L)).thenReturn(managed);
                for (var linked : sets) {
                    when(logs.selectLinkedCourseIds("L1")).thenReturn(linked);
                    for (long owner : List.of(7L, 8L)) {
                        row.setUserId(owner);
                        boolean allowed = linked.isEmpty() ? owner == 7 : managed.containsAll(linked);
                        String context = managed + "/" + linked + "/" + owner;
                        for (boolean reviewed : List.of(true, false)) {
                            row.setReviewedAt(reviewed ? LocalDateTime.of(2026, 1, 1, 1, 1) : null);
                            if (allowed) {
                                assertEquals("E1", read.get("E1").explainId(), context);
                            } else {
                                assertEquals(ErrorCode.FORBIDDEN, assertThrows(BizException.class,
                                        () -> read.get("E1"), context).getErrorCode(), context);
                            }
                            if (allowed && !reviewed) {
                                write.submit(1L, request);
                            } else {
                                var ex = assertThrows(BizException.class, () -> write.submit(1L, request), context);
                                assertEquals(allowed ? ErrorCode.DUPLICATE_SUBMIT : ErrorCode.FORBIDDEN,
                                        ex.getErrorCode(), context);
                            }
                        }
                    }
                }
            }
        }
    }

    @Test
    void passingRequiresBothEvidenceFieldsWhileReturningRequiresComment() {
        when(logs.selectById(1L)).thenReturn(row(1));
        var error = new StudentErrorRecord();
        error.setQId("Q");
        when(errors.selectById("L1")).thenReturn(error);
        var question = new QuestionBank();
        when(bank.findByIds(List.of("Q"))).thenReturn(Map.of("Q", question));
        when(logs.update(isNull(), any())).thenReturn(1);
        try (var stp = mockStatic(StpUtil.class)) {
            stp.when(StpUtil::getLoginIdAsLong).thenReturn(8L);
            String[] values = {null, " ", "\n", "内容"};
            for (String stem : values) {
                question.setQuestionText(stem);
                for (String answer : values) {
                    question.setAnswerText(answer);
                    for (String action : List.of("pass", "RETURN")) {
                        for (String comment : List.of("  ", "请重写")) {
                            boolean allowed = action.equals("pass") ? "内容".equals(stem) && "内容".equals(answer)
                                    : !comment.isBlank();
                            var request = new ReviewSubmitRequest(3, comment, action);
                            if (allowed) write.submit(1L, request);
                            else assertEquals(ErrorCode.PARAM_ERROR, assertThrows(BizException.class,
                                    () -> write.submit(1L, request)).getErrorCode());
                        }
                    }
                }
            }
        }
    }

    @Test
    void queueNeverWrapsAnOffsetAndNormalizesStatusAcrossLocales() {
        when(courses.listActiveCourseIdsByTeacher(7L)).thenReturn(List.of(1L));
        when(logs.countForReview(any(), any(), any(), any(), any())).thenReturn(1L);
        Locale saved = Locale.getDefault();
        try (var stp = mockStatic(StpUtil.class)) {
            stp.when(StpUtil::getLoginIdAsLong).thenReturn(7L);
            for (Locale locale : List.of(Locale.CHINA, Locale.forLanguageTag("tr-TR"), Locale.US)) {
                Locale.setDefault(locale);
                for (int size : List.of(2, 3, 8, 20, 32, 50)) {
                    for (int page : List.of(Integer.MAX_VALUE / size + 2, 1073741825, Integer.MAX_VALUE)) {
                        var view = write.page(page, size, "pending", null, null, null);
                        assertTrue(view.records().isEmpty());
                        assertEquals(1, view.total());
                    }
                }
                assertNotNull(write.exportCsv("reviewed", null, null, null));
            }
        } finally {
            Locale.setDefault(saved);
        }
        verify(logs, never()).selectForReview(any(), any(), any(), any(), any(), anyInt(), anyInt());
    }

    @Test
    void csvHonorsTheCapAndStreamsEveryProjectionOnceAcrossLookupBoundaries() throws Exception {
        when(courses.listActiveCourseIdsByTeacher(7L)).thenReturn(List.of(1L));
        when(users.findDisplayNames(any())).thenReturn(Map.of(8L, "张三"));
        when(errors.selectBatchIds(any())).thenAnswer(call -> {
            java.util.Collection<?> ids = call.getArgument(0);
            assertTrue(ids.size() <= 500);
            return List.of();
        });
        try (var stp = mockStatic(StpUtil.class)) {
            stp.when(StpUtil::getLoginIdAsLong).thenReturn(7L);
            for (int count : new int[]{0, 1, 499, 500, 501, 1001, 50000, 50001, 99999}) {
                when(logs.countForReview(isNull(), isNull(), isNull(), isNull(), eq(List.of(1L)))).thenReturn((long) count);
                if (count > 50000) {
                    assertEquals(ErrorCode.PARAM_ERROR, assertThrows(BizException.class,
                            () -> write.exportCsv("ALL", null, null, null)).getErrorCode());
                    continue;
                }
                var rows = LongStream.rangeClosed(1, count).mapToObj(this::row).toList();
                when(logs.selectForReviewExport(isNull(), isNull(), isNull(), isNull(), eq(List.of(1L))))
                        .thenReturn(rows);
                var buffer = new ByteArrayOutputStream();
                write.exportCsv("ALL", null, null, null).writeTo(buffer);
                String csv = buffer.toString(StandardCharsets.UTF_8);
                assertTrue(csv.startsWith("\ufeff"));
                assertFalse(csv.contains("不应导出正文") || csv.contains("张三"));
                String[] lines = csv.split("\r\n");
                assertEquals(count + 1, lines.length);
                for (int i = 1; i <= count; i++) {
                    assertTrue(lines[i].startsWith(i + ",E" + i + ",张*,"), lines[i]);
                }
            }
            verify(logs, times(7)).selectForReviewExport(any(), any(), any(), any(), any());
        }
    }
}
