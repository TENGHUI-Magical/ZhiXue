package com.zhixue.plan.service;

import cn.dev33.satoken.stp.StpUtil;
import com.baomidou.mybatisplus.core.MybatisConfiguration;
import com.baomidou.mybatisplus.core.metadata.TableInfoHelper;
import com.zhixue.common.api.ErrorCode;
import com.zhixue.common.exception.BizException;
import com.zhixue.course.entity.QuestionBank;
import com.zhixue.course.service.CourseService;
import com.zhixue.course.service.QuestionBankService;
import com.zhixue.diagnosis.service.PracticeService;
import com.zhixue.diagnosis.service.RepairPriorityService;
import com.zhixue.plan.dto.CheckinRequest;
import com.zhixue.plan.dto.PlanView;
import com.zhixue.plan.entity.StudyPlan;
import com.zhixue.plan.entity.StudyPlanItem;
import com.zhixue.plan.mapper.StudyPlanItemMapper;
import com.zhixue.plan.mapper.StudyPlanMapper;
import org.apache.ibatis.builder.MapperBuilderAssistant;
import org.junit.jupiter.api.BeforeAll;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.extension.ExtendWith;
import org.mockito.Mock;
import org.mockito.MockedStatic;
import org.mockito.junit.jupiter.MockitoExtension;

import java.time.DayOfWeek;
import java.time.LocalDate;
import java.time.ZoneId;
import java.util.List;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.mockito.ArgumentMatchers.any;
import static org.mockito.ArgumentMatchers.anyBoolean;
import static org.mockito.ArgumentMatchers.anyLong;
import static org.mockito.Mockito.mockStatic;
import static org.mockito.Mockito.when;

@ExtendWith(MockitoExtension.class)
class PlanServiceTest {

    @Mock
    private StudyPlanMapper planMapper;
    @Mock
    private StudyPlanItemMapper itemMapper;
    @Mock
    private CourseService courseService;
    @Mock
    private QuestionBankService questionBankService;
    @Mock
    private PracticeService practiceService;
    @Mock
    private RepairPriorityService repairPriorityService;

    private PlanService service;

    @BeforeAll
    static void initTableInfo() {
        MybatisConfiguration configuration = new MybatisConfiguration();
        for (Class<?> entity : List.of(StudyPlan.class, StudyPlanItem.class)) {
            TableInfoHelper.initTableInfo(new MapperBuilderAssistant(configuration, ""), entity);
        }
    }

    @BeforeEach
    void setUp() {
        service = new PlanService(planMapper, itemMapper, courseService,
                questionBankService, practiceService, repairPriorityService, 7);
    }

    @Test
    void shortWeekPoolCanRepeatOnlyQuestionsOfActiveTopics() {
        var course = new com.zhixue.course.entity.Course();
        course.setCourseId(1L);
        var live = new com.zhixue.course.entity.KnowledgePoint();
        live.setKpId("LIVE");
        live.setIsActive(1);
        when(courseService.getActiveById(1L)).thenReturn(course);
        when(repairPriorityService.rank(2L, 1L)).thenReturn(
                new RepairPriorityService.RankedCourse(List.of(live), java.util.Map.of()));
        when(questionBankService.listByCourse(1L)).thenReturn(List.of(
                new com.zhixue.course.dto.QuestionView("O", "OLD", "单选", "已停用", List.of(), 1, "自编"),
                new com.zhixue.course.dto.QuestionView("A", "LIVE", "单选", "仍可练", List.of(), 1, "自编")));
        try (var stp = mockStatic(StpUtil.class)) {
            stp.when(StpUtil::getLoginIdAsLong).thenReturn(2L);
            var week = service.generate(new com.zhixue.plan.dto.PlanGenerateRequest(
                    1L, LocalDate.of(2026, 12, 28), 3));
            assertEquals(7, week.size());
            for (var day : week) {
                assertEquals(List.of("A"), day.items().stream().map(PlanView.PlanItemView::qId).toList());
            }
        }
    }

    @Test
    void propertyOnlyMondayCanReachCourseLookupAcrossYearAndLeapDay() {
        when(courseService.getActiveById(1L)).thenThrow(new BizException(ErrorCode.NOT_FOUND, "课程不存在"));
        try (var stp = mockStatic(StpUtil.class)) {
            stp.when(StpUtil::getLoginIdAsLong).thenReturn(2L);
            for (LocalDate start : List.of(LocalDate.of(2024, 2, 26), LocalDate.of(2026, 12, 28))) {
                for (int offset = 0; offset < 14; offset++) {
                    LocalDate date = start.plusDays(offset);
                    var req = new com.zhixue.plan.dto.PlanGenerateRequest(1L, date, 3 + offset % 3);
                    var error = org.junit.jupiter.api.Assertions.assertThrows(BizException.class, () -> service.generate(req));
                    assertEquals(offset % 7 == 0 ? ErrorCode.NOT_FOUND : ErrorCode.PARAM_ERROR,
                            error.getErrorCode(), date.toString());
                }
            }
        }
    }

    @Test
    void propertyRecordOnlyWindowAndReplaysNeverCreatePractice() {
        var plan = new StudyPlan();
        plan.setPlanId(1L);
        plan.setUserId(2L);
        plan.setPlanCount(3);
        plan.setDoneCount(1);
        plan.setStatus("PENDING");
        when(planMapper.selectForCheckin(1L)).thenReturn(plan);
        var item = new StudyPlanItem();
        item.setPlanId(1L);
        item.setItemId(1L);
        item.setQId("Q");
        item.setIsDone(0);
        when(itemMapper.selectOne(any())).thenReturn(item);
        try (var stp = mockStatic(StpUtil.class)) {
            stp.when(StpUtil::getLoginIdAsLong).thenReturn(2L);
            for (int age = -2; age <= 10; age++) {
                plan.setPlanDate(LocalDate.now(ZoneId.of("Asia/Shanghai")).minusDays(age));
                var req = new CheckinRequest("Q", "token-" + age, false, null, null, null, null, null);
                if (age < 0 || age > 7) {
                    var err = org.junit.jupiter.api.Assertions.assertThrows(BizException.class, () -> service.checkin(1L, req));
                    assertEquals(ErrorCode.PARAM_ERROR, err.getErrorCode(), "age=" + age);
                    continue;
                }
                when(itemMapper.update(any(), any())).thenReturn(1, 0);
                var first = service.checkin(1L, req);
                assertFalse(first.duplicate());
                assertEquals(2, first.doneCount());
                for (int retry = 0; retry < 3; retry++) {
                    var replay = service.checkin(1L, req);
                    assertEquals(true, replay.duplicate());
                    assertEquals(first.doneCount(), replay.doneCount());
                    assertFalse(replay.verified());
                    org.junit.jupiter.api.Assertions.assertNull(replay.practiceId());
                }
                var other = new CheckinRequest("Q", "new-" + age, false, null, null, null, null, null);
                var err = org.junit.jupiter.api.Assertions.assertThrows(BizException.class, () -> service.checkin(1L, other));
                assertEquals(ErrorCode.DUPLICATE_SUBMIT, err.getErrorCode());
            }
        }
        org.mockito.Mockito.verifyNoInteractions(practiceService);
        org.mockito.Mockito.verify(planMapper, org.mockito.Mockito.times(8)).refreshProgress(1L);
    }

    @Test
    void propertyObjectivePlanIgnoresCostAndSelfReportTogether() {
        var plan = new StudyPlan();
        plan.setUserId(2L);
        plan.setPlanId(1L);
        plan.setPlanCount(3);
        plan.setDoneCount(0);
        var item = new StudyPlanItem();
        item.setQId("Q");
        item.setKpId("K");
        item.setItemId(5L);
        item.setIsDone(0);
        var q = new QuestionBank();
        q.setQuestionType("单选");
        q.setAnswerText("B");
        when(planMapper.selectForCheckin(1L)).thenReturn(plan);
        when(itemMapper.selectOne(any())).thenReturn(item);
        when(itemMapper.update(any(), any())).thenReturn(1);
        when(questionBankService.getById("Q")).thenReturn(q);
        when(practiceService.recordPlanCompletion(anyLong(), any(), any(), any(), any(), anyBoolean(), any(), any()))
                .thenAnswer(call -> {
                    org.junit.jupiter.api.Assertions.assertNull(call.getArgument(6));
                    return new PracticeService.PlanCompletion(8L, "Q", "PLAN", false, call.getArgument(5));
                });
        try (var stp = mockStatic(StpUtil.class)) {
            stp.when(StpUtil::getLoginIdAsLong).thenReturn(2L);
            for (Integer cost : new Integer[]{null, 0, 1, 599, 86400}) {
                for (boolean reported : List.of(true, false)) {
                    for (String answer : List.of("A", "B")) {
                        var req = new CheckinRequest("Q", "t-" + cost + reported + answer,
                                true, answer, reported, cost, null, null);
                        var result = service.checkin(1L, req);
                        assertEquals(answer.equals("B"), result.isCorrect());
                        assertEquals("AUTO", result.gradingMode());
                    }
                }
            }
        }
    }

    @Test
    void recordOnlyReplayBelongsToTheRequestedPlan() {
        StudyPlan plan = new StudyPlan();
        plan.setUserId(2L);
        plan.setPlanId(1L);
        plan.setPlanCount(1);
        plan.setDoneCount(0);
        var item = new StudyPlanItem();
        item.setItemId(101L);
        item.setQId("Q");
        when(planMapper.selectForCheckin(anyLong())).thenReturn(plan);
        when(itemMapper.selectOne(any())).thenReturn(item);
        when(itemMapper.update(any(), any())).thenReturn(1, 1, 0);
        var req = new CheckinRequest("Q", "reused", false, null, null, null, null, null);
        try (var stp = mockStatic(StpUtil.class)) {
            stp.when(StpUtil::getLoginIdAsLong).thenReturn(2L);
            assertEquals(1L, service.checkin(1L, req).planId());
            plan.setPlanId(2L);
            item.setItemId(102L);
            assertEquals(2L, service.checkin(2L, req).planId());
            assertEquals(2L, service.checkin(2L, req).planId());
        }
    }

    @Test
    void answeredReplayMustAlreadyBelongToTheSameItem() {
        var plan = new StudyPlan();
        plan.setUserId(2L);
        plan.setPlanId(2L);
        plan.setPlanCount(1);
        plan.setDoneCount(0);
        var item = new StudyPlanItem();
        item.setItemId(20L);
        item.setQId("Q");
        item.setIsDone(0);
        when(planMapper.selectForCheckin(2L)).thenReturn(plan);
        when(itemMapper.selectOne(any())).thenReturn(item);
        when(practiceService.findCompletionByToken(2L, "old"))
                .thenReturn(new PracticeService.PlanCompletion(55L, "Q", "PLAN", true, true));
        var q = new QuestionBank();
        q.setQuestionType("单选");
        q.setAnswerText("A");
        when(questionBankService.findByIds(List.of("Q"))).thenReturn(java.util.Map.of("Q", q));
        org.mockito.Mockito.lenient().when(itemMapper.update(any(), any())).thenReturn(1);
        var req = new CheckinRequest("Q", "old", true, "B", false, null, null, null);
        try (var stp = mockStatic(StpUtil.class)) {
            stp.when(StpUtil::getLoginIdAsLong).thenReturn(2L);
            for (int done : List.of(0, 1)) {
                item.setIsDone(done);
                item.setPracticeId(done == 0 ? null : 99L);
                var failure = org.junit.jupiter.api.Assertions.assertThrows(BizException.class,
                        () -> service.checkin(2L, req));
                assertEquals(ErrorCode.DUPLICATE_SUBMIT, failure.getErrorCode());
            }
            item.setPracticeId(55L);
            var replay = service.checkin(2L, req);
            assertEquals(true, replay.duplicate());
            assertEquals(true, replay.isCorrect());
            assertEquals("AUTO", replay.gradingMode());
            q.setIsActive(0);
            q.setAnswerText(null);
            assertEquals(true, service.checkin(2L, req).isCorrect());
            org.mockito.Mockito.verify(itemMapper, org.mockito.Mockito.never()).update(any(), any());
        }
    }

    @Test
    void concurrentWinnerFromAnotherPlanCannotCompleteCurrentItem() {
        var plan = new StudyPlan();
        plan.setPlanId(2L);
        plan.setUserId(2L);
        var item = new StudyPlanItem();
        item.setQId("Q");
        item.setIsDone(0);
        item.setItemId(20L);
        var q = new QuestionBank();
        q.setQuestionType("单选");
        q.setAnswerText("A");
        when(planMapper.selectForCheckin(2L)).thenReturn(plan);
        when(itemMapper.selectOne(any())).thenReturn(item);
        when(questionBankService.getById("Q")).thenReturn(q);
        when(practiceService.recordPlanCompletion(anyLong(), any(), any(), any(), any(), anyBoolean(), any(), any()))
                .thenReturn(new PracticeService.PlanCompletion(55L, "Q", "PLAN", true, true));
        var req = new CheckinRequest("Q", "race", true, "B", true, null, null, null);
        try (var stp = mockStatic(StpUtil.class)) {
            stp.when(StpUtil::getLoginIdAsLong).thenReturn(2L);
            var failure = org.junit.jupiter.api.Assertions.assertThrows(BizException.class,
                    () -> service.checkin(2L, req));
            assertEquals(ErrorCode.DUPLICATE_SUBMIT, failure.getErrorCode());
            org.mockito.Mockito.verify(itemMapper, org.mockito.Mockito.never()).update(any(), any());
        }
    }

    @Test
    void duplicateCheckinReturns40900() {
        StudyPlan plan = new StudyPlan();
        plan.setPlanId(1L);
        plan.setUserId(2L);
        plan.setPlanCount(3);
        plan.setStatus("PENDING");
        when(planMapper.selectForCheckin(1L)).thenReturn(plan);

        StudyPlanItem item = new StudyPlanItem();
        item.setItemId(5L);
        item.setPlanId(1L);
        item.setQId("Q_0201");
        item.setKpId("KP0201");
        item.setIsDone(1);
        when(itemMapper.selectOne(any())).thenReturn(item);
        when(practiceService.findCompletionByToken(2L, "token-1")).thenReturn(null);

        try (MockedStatic<StpUtil> stp = mockStatic(StpUtil.class)) {
            stp.when(StpUtil::getLoginIdAsLong).thenReturn(2L);
            BizException ex = org.junit.jupiter.api.Assertions.assertThrows(BizException.class,
                    () -> service.checkin(1L, new CheckinRequest("Q_0201", "token-1",
                            true, "A", true, 10, null, null)));
            assertEquals(ErrorCode.DUPLICATE_SUBMIT, ex.getErrorCode());
        }
    }

    @Test
    void otherUsersPlanReturns40300() {
        StudyPlan plan = new StudyPlan();
        plan.setPlanId(1L);
        plan.setUserId(99L);
        when(planMapper.selectForCheckin(1L)).thenReturn(plan);

        try (MockedStatic<StpUtil> stp = mockStatic(StpUtil.class)) {
            stp.when(StpUtil::getLoginIdAsLong).thenReturn(2L);
            BizException ex = org.junit.jupiter.api.Assertions.assertThrows(BizException.class,
                    () -> service.checkin(1L, new CheckinRequest("Q_0201", "token-1",
                            true, "A", true, 10, null, null)));
            assertEquals(ErrorCode.FORBIDDEN, ex.getErrorCode());
        }
    }

    @Test
    void recordOnlyCheckinDoesNotWritePractice() {
        StudyPlan plan = new StudyPlan();
        plan.setPlanId(1L);
        plan.setUserId(2L);
        plan.setPlanCount(3);
        plan.setDoneCount(0);
        plan.setStatus("PENDING");
        when(planMapper.selectForCheckin(1L)).thenReturn(plan);

        StudyPlanItem item = new StudyPlanItem();
        item.setItemId(5L);
        item.setPlanId(1L);
        item.setQId("Q_0201");
        item.setKpId("KP0201");
        item.setIsDone(0);
        when(itemMapper.selectOne(any())).thenReturn(item);
        when(itemMapper.update(any(), any())).thenReturn(1);

        try (MockedStatic<StpUtil> stp = mockStatic(StpUtil.class)) {
            stp.when(StpUtil::getLoginIdAsLong).thenReturn(2L);
            com.zhixue.plan.dto.CheckinResult result = service.checkin(1L,
                    new CheckinRequest("Q_0201", "token-only", false, null, null, null, null, null));
            org.junit.jupiter.api.Assertions.assertFalse(result.verified());
            org.junit.jupiter.api.Assertions.assertNull(result.practiceId());
            org.junit.jupiter.api.Assertions.assertNull(result.isCorrect());
        }
        org.mockito.Mockito.verify(practiceService, org.mockito.Mockito.never())
                .recordPlanCompletion(org.mockito.ArgumentMatchers.anyLong(),
                        org.mockito.ArgumentMatchers.any(), org.mockito.ArgumentMatchers.any(),
                        org.mockito.ArgumentMatchers.any(), org.mockito.ArgumentMatchers.any(),
                        org.mockito.ArgumentMatchers.anyBoolean(), org.mockito.ArgumentMatchers.any(),
                        org.mockito.ArgumentMatchers.any());
    }

    @Test
    void objectiveCheckinUsesServerGrading() {
        StudyPlan plan = new StudyPlan();
        plan.setPlanId(1L);
        plan.setUserId(2L);
        plan.setPlanCount(3);
        plan.setDoneCount(0);
        plan.setStatus("PENDING");
        when(planMapper.selectForCheckin(1L)).thenReturn(plan);

        StudyPlanItem item = new StudyPlanItem();
        item.setItemId(5L);
        item.setPlanId(1L);
        item.setQId("Q_0201");
        item.setKpId("KP0201");
        item.setIsDone(0);
        when(itemMapper.selectOne(any())).thenReturn(item);

        QuestionBank question = new QuestionBank();
        question.setQId("Q_0201");
        question.setQuestionType("单选");
        question.setAnswerText("B");
        when(questionBankService.getById("Q_0201")).thenReturn(question);
        when(practiceService.findCompletionByToken(2L, "token-auto")).thenReturn(null);
        when(practiceService.recordPlanCompletion(anyLong(), any(), any(), any(), any(),
                anyBoolean(), any(), any()))
                .thenReturn(new PracticeService.PlanCompletion(
                        55L, "Q_0201", "PLAN", false, false));
        when(itemMapper.update(any(), any())).thenReturn(1);

        try (MockedStatic<StpUtil> stp = mockStatic(StpUtil.class)) {
            stp.when(StpUtil::getLoginIdAsLong).thenReturn(2L);
            // 客户端误传 isCorrect=true，服务端按 myAnswer=A 与 answerText=B 判为错
            com.zhixue.plan.dto.CheckinResult result = service.checkin(1L,
                    new CheckinRequest("Q_0201", "token-auto", true, "A", true, 10, null, null));
            assertFalse(result.isCorrect());
            assertEquals("AUTO", result.gradingMode());
            // 计划打卡契约不含 startToken，客户端自报 10 秒不可信，服务端必须落 null
            org.mockito.Mockito.verify(practiceService)
                    .recordPlanCompletion(2L, "Q_0201", "KP0201", "token-auto", "A",
                            false, null, null);
        }
    }

    @Test
    void objectiveWrongCheckinPassesInferredErrorType() {
        StudyPlan plan = new StudyPlan();
        plan.setPlanId(1L);
        plan.setUserId(2L);
        plan.setPlanCount(3);
        plan.setDoneCount(0);
        plan.setStatus("PENDING");
        when(planMapper.selectForCheckin(1L)).thenReturn(plan);

        StudyPlanItem item = new StudyPlanItem();
        item.setItemId(5L);
        item.setPlanId(1L);
        item.setQId("Q_0201");
        item.setKpId("KP0201");
        item.setIsDone(0);
        when(itemMapper.selectOne(any())).thenReturn(item);

        QuestionBank question = new QuestionBank();
        question.setQId("Q_0201");
        question.setQuestionType("单选");
        question.setAnswerText("B");
        when(questionBankService.getById("Q_0201")).thenReturn(question);
        when(practiceService.findCompletionByToken(2L, "token-auto-err")).thenReturn(null);
        // 客户端误报 CALCULATION_ERROR，服务端按规则推断为 CONCEPT_CONFUSION
        when(practiceService.resolveErrorType(anyLong(), any(), any(), anyBoolean(), any(), any()))
                .thenReturn("CONCEPT_CONFUSION");
        when(practiceService.recordPlanCompletion(anyLong(), any(), any(), any(), any(),
                anyBoolean(), any(), any()))
                .thenReturn(new PracticeService.PlanCompletion(
                        56L, "Q_0201", "PLAN", false, false));
        when(itemMapper.update(any(), any())).thenReturn(1);

        try (MockedStatic<StpUtil> stp = mockStatic(StpUtil.class)) {
            stp.when(StpUtil::getLoginIdAsLong).thenReturn(2L);
            service.checkin(1L, new CheckinRequest("Q_0201", "token-auto-err", true,
                    "A", false, 10, "CALCULATION_ERROR", null));
        }

        // 客户端自报 10 秒同样不落库，错因推断不受影响
        org.mockito.Mockito.verify(practiceService).recordPlanCompletion(
                2L, "Q_0201", "KP0201", "token-auto-err", "A", false, null, "CONCEPT_CONFUSION");
    }

    @Test
    void planCheckinIgnoresClientReportedCostSeconds() {
        StudyPlan plan = new StudyPlan();
        plan.setPlanId(1L);
        plan.setUserId(2L);
        plan.setPlanCount(3);
        plan.setDoneCount(0);
        plan.setStatus("PENDING");
        when(planMapper.selectForCheckin(1L)).thenReturn(plan);

        StudyPlanItem item = new StudyPlanItem();
        item.setItemId(5L);
        item.setPlanId(1L);
        item.setQId("Q_0201");
        item.setKpId("KP0201");
        item.setIsDone(0);
        when(itemMapper.selectOne(any())).thenReturn(item);

        QuestionBank question = new QuestionBank();
        question.setQId("Q_0201");
        question.setQuestionType("单选");
        question.setAnswerText("A");
        when(questionBankService.getById("Q_0201")).thenReturn(question);
        when(practiceService.findCompletionByToken(2L, "token-cost")).thenReturn(null);
        when(practiceService.recordPlanCompletion(anyLong(), any(), any(), any(), any(),
                anyBoolean(), any(), any()))
                .thenReturn(new PracticeService.PlanCompletion(
                        57L, "Q_0201", "PLAN", false, true));
        when(itemMapper.update(any(), any())).thenReturn(1);

        try (MockedStatic<StpUtil> stp = mockStatic(StpUtil.class)) {
            stp.when(StpUtil::getLoginIdAsLong).thenReturn(2L);
            // 客户端谎报 123 秒：服务端仍按 null 落库，打卡成功与判分不受影响
            com.zhixue.plan.dto.CheckinResult result = service.checkin(1L,
                    new CheckinRequest("Q_0201", "token-cost", true, "A", true, 123, null, null));
            assertEquals(true, result.verified());
            assertEquals(true, result.isCorrect());
            assertEquals(1, result.doneCount());
            assertEquals(57L, result.practiceId());
        }

        org.mockito.Mockito.verify(practiceService).recordPlanCompletion(
                2L, "Q_0201", "KP0201", "token-cost", "A", true, null, null);
    }

    /** 契约 V2.3.0：weekStart 必须是周一；周三会被当成“一周起点”生成错位计划，入口直接拒绝。 */
    @Test
    void nonMondayWeekStartReturnsParamError() {
        try (MockedStatic<StpUtil> stp = mockStatic(StpUtil.class)) {
            stp.when(StpUtil::getLoginIdAsLong).thenReturn(2L);
            BizException ex = org.junit.jupiter.api.Assertions.assertThrows(BizException.class,
                    () -> service.generate(new com.zhixue.plan.dto.PlanGenerateRequest(
                            1L, LocalDate.of(2026, 11, 4), 3)));
            assertEquals(ErrorCode.PARAM_ERROR, ex.getErrorCode());
        }
        org.mockito.Mockito.verifyNoInteractions(courseService);
    }

    /** P1-1：不能为未来日期的计划提前打卡（40000），且校验在查明细之前，不产生多余 DB 交互。 */
    @Test
    void futurePlanCheckinReturnsParamError() {
        StudyPlan plan = new StudyPlan();
        plan.setPlanId(1L);
        plan.setUserId(2L);
        plan.setPlanDate(LocalDate.now(ZoneId.of("Asia/Shanghai")).plusDays(1));
        when(planMapper.selectForCheckin(1L)).thenReturn(plan);

        try (MockedStatic<StpUtil> stp = mockStatic(StpUtil.class)) {
            stp.when(StpUtil::getLoginIdAsLong).thenReturn(2L);
            BizException ex = org.junit.jupiter.api.Assertions.assertThrows(BizException.class,
                    () -> service.checkin(1L, new CheckinRequest("Q_0201", "token-future",
                            false, null, null, null, null, null)));
            assertEquals(ErrorCode.PARAM_ERROR, ex.getErrorCode());
        }
        org.mockito.Mockito.verifyNoInteractions(itemMapper);
    }

    /** P1-1：超过 7 天补卡期限的过期计划不可打卡（40000）。 */
    @Test
    void planBeyondBackfillWindowReturnsParamError() {
        StudyPlan plan = new StudyPlan();
        plan.setPlanId(1L);
        plan.setUserId(2L);
        plan.setPlanDate(LocalDate.now(ZoneId.of("Asia/Shanghai")).minusDays(8));
        when(planMapper.selectForCheckin(1L)).thenReturn(plan);

        try (MockedStatic<StpUtil> stp = mockStatic(StpUtil.class)) {
            stp.when(StpUtil::getLoginIdAsLong).thenReturn(2L);
            BizException ex = org.junit.jupiter.api.Assertions.assertThrows(BizException.class,
                    () -> service.checkin(1L, new CheckinRequest("Q_0201", "token-old",
                            false, null, null, null, null, null)));
            assertEquals(ErrorCode.PARAM_ERROR, ex.getErrorCode());
        }
        org.mockito.Mockito.verifyNoInteractions(itemMapper);
    }

    /**
     * P1-1 正向：本周一（集成用例 generatePlan 所打的 days.get(0)，今天周四即 today-3）
     * 落在 [today-7, today] 补卡窗口内，必须仍可打卡，防止窗口被改窄导致 3 个集成用例回归。
     */
    @Test
    void currentWeekMondayCheckinIsAllowed() {
        StudyPlan plan = new StudyPlan();
        plan.setPlanId(1L);
        plan.setUserId(2L);
        plan.setPlanDate(LocalDate.now(ZoneId.of("Asia/Shanghai")).with(DayOfWeek.MONDAY));
        plan.setPlanCount(3);
        plan.setDoneCount(0);
        plan.setStatus("PENDING");
        when(planMapper.selectForCheckin(1L)).thenReturn(plan);

        StudyPlanItem item = new StudyPlanItem();
        item.setItemId(5L);
        item.setPlanId(1L);
        item.setQId("Q_0201");
        item.setKpId("KP0201");
        item.setIsDone(0);
        when(itemMapper.selectOne(any())).thenReturn(item);
        when(itemMapper.update(any(), any())).thenReturn(1);

        try (MockedStatic<StpUtil> stp = mockStatic(StpUtil.class)) {
            stp.when(StpUtil::getLoginIdAsLong).thenReturn(2L);
            com.zhixue.plan.dto.CheckinResult result = service.checkin(1L,
                    new CheckinRequest("Q_0201", "token-current-week", false,
                            null, null, null, null, null));
            org.junit.jupiter.api.Assertions.assertFalse(result.verified());
            org.junit.jupiter.api.Assertions.assertFalse(result.duplicate());
            org.junit.jupiter.api.Assertions.assertEquals(1, result.doneCount());
        }
    }

    @Test
    void propertyOnlyUnfinishedPendingPlansBecomeOverdueAndReadingNeverMutatesRows() {
        var plan = new StudyPlan();
        plan.setPlanId(7L);
        plan.setPlanCount(3);
        when(planMapper.selectList(any())).thenReturn(List.of(plan));
        try (var stp = mockStatic(StpUtil.class)) {
            stp.when(StpUtil::getLoginIdAsLong).thenReturn(2L);
            for (int offset : new int[]{-30, -1, 0, 1, 7}) {
                LocalDate date = LocalDate.now(ZoneId.of("Asia/Shanghai")).plusDays(offset);
                plan.setPlanDate(date);
                for (String status : List.of("PENDING", "DONE")) {
                    plan.setStatus(status);
                    for (int count = 0; count <= 3; count++) {
                        plan.setDoneCount(count);
                        var view = service.list(date, date).getFirst();
                        assertEquals(offset < 0 && count < 3 && status.equals("PENDING")
                                ? "OVERDUE" : status, view.status());
                        assertEquals(status, plan.getStatus());
                    }
                }
            }
        }
    }

    @Test
    void pastPendingPlanIsDerivedOverdue() {
        StudyPlan plan = new StudyPlan();
        plan.setPlanId(1L);
        plan.setUserId(2L);
        LocalDate yesterday = LocalDate.now(ZoneId.of("Asia/Shanghai")).minusDays(1);
        plan.setPlanDate(yesterday);
        plan.setPlanCount(3);
        plan.setDoneCount(1);
        plan.setStatus("PENDING");
        when(planMapper.selectList(any())).thenReturn(List.of(plan));
        when(itemMapper.selectList(any())).thenReturn(List.of());

        try (MockedStatic<StpUtil> stp = mockStatic(StpUtil.class)) {
            stp.when(StpUtil::getLoginIdAsLong).thenReturn(2L);
            List<PlanView> views = service.list(yesterday, yesterday);
            assertEquals(1, views.size());
            assertEquals("OVERDUE", views.get(0).status());
        }
    }
}
