package com.zhixue.diagnosis.service;

import com.zhixue.course.dto.CourseView;
import com.zhixue.course.dto.KpMatchProfile;
import com.zhixue.course.service.CourseService;
import com.zhixue.course.service.KnowledgePointService;
import org.junit.jupiter.api.Test;

import java.util.List;
import java.util.Map;
import java.util.Optional;

import static org.assertj.core.api.Assertions.assertThatCode;
import static org.mockito.Mockito.*;

class MappingWarmupTest {
    private final CourseService courses = mock(CourseService.class);
    private final KnowledgePointService points = mock(KnowledgePointService.class);
    private final AiMappingRankClient ranker = mock(AiMappingRankClient.class);
    private final MappingWarmup warmup = new MappingWarmup(courses, points, ranker, false);
    private final CourseView course = new CourseView(7L, "数据库课程", "", "", List.of());

    @Test
    void warmsWholeCourseWithoutStudentText() {
        var docs = List.of(new KpMatchProfile("K1", "码", 1L, "概念", "误区", List.of()),
                new KpMatchProfile("K2", "表", 2L, "关系", null, List.of()));
        when(courses.listActive()).thenReturn(List.of(course));
        when(points.listMatchProfiles(7L)).thenReturn(docs);
        when(ranker.rank(anyString(), eq(docs), eq(false))).thenReturn(Optional.of(Map.of("K1", 1d, "K2", 0d)));
        warmup.prepare();
        verify(ranker).rank(anyString(), eq(docs), eq(false));
    }

    @Test
    void emptyOrAmbiguousCourseDoesNotWarmAnArbitrarySubject() {
        when(courses.listActive()).thenReturn(List.of()).thenReturn(List.of(course, course));
        warmup.prepare();
        warmup.prepare();
        verifyNoInteractions(points, ranker);
    }

    @Test
    void coldTimeoutRechecksTheSameProfilesJustOnce() {
        var docs = List.of(new KpMatchProfile("K1", "码", 1L, "概念", null, List.of()));
        when(courses.listActive()).thenReturn(List.of(course));
        when(points.listMatchProfiles(7L)).thenReturn(docs);
        when(ranker.rank(anyString(), eq(docs), eq(false))).thenReturn(Optional.empty());
        warmup.prepare();
        verify(ranker, times(2)).rank(anyString(), eq(docs), eq(false));
        verify(points).listMatchProfiles(7L);
    }

    @Test
    void unavailableSourceDoesNotBlockStartup() {
        when(courses.listActive()).thenThrow(new IllegalStateException());
        assertThatCode(warmup::prepare).doesNotThrowAnyException();
        verifyNoInteractions(ranker);
    }
}
