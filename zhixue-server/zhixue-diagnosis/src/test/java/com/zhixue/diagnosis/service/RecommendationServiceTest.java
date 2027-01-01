package com.zhixue.diagnosis.service;

import cn.dev33.satoken.stp.StpUtil;
import com.zhixue.common.exception.BizException;
import com.zhixue.diagnosis.mapper.StudentErrorRecordMapper;
import com.zhixue.diagnosis.dto.KpPracticeSignal;
import com.zhixue.course.service.CourseService;
import com.zhixue.course.entity.KnowledgePrereq;
import com.zhixue.course.dto.QuestionView;
import com.zhixue.course.entity.KnowledgePoint;
import com.zhixue.course.service.KnowledgePointService;
import com.zhixue.course.service.QuestionBankService;
import com.zhixue.diagnosis.dto.Recommendation;
import com.zhixue.diagnosis.entity.PracticeRecord;
import com.zhixue.diagnosis.entity.RecommendationRecord;
import com.zhixue.diagnosis.entity.StudentErrorRecord;
import com.zhixue.diagnosis.mapper.PracticeRecordMapper;
import com.zhixue.diagnosis.mapper.RecommendationRecordMapper;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.extension.ExtendWith;
import org.mockito.ArgumentCaptor;
import org.mockito.Mock;
import org.mockito.MockedStatic;
import org.mockito.junit.jupiter.MockitoExtension;
import org.springframework.dao.DuplicateKeyException;
import org.springframework.transaction.PlatformTransactionManager;
import org.springframework.transaction.support.TransactionTemplate;

import java.lang.reflect.Method;
import java.time.Duration;
import java.time.LocalDateTime;
import java.time.ZoneId;
import java.util.ArrayList;
import java.util.Collections;
import java.util.Random;
import java.util.List;
import java.util.Map;
import java.util.TimeZone;

import static org.assertj.core.api.Assertions.assertThat;
import static org.assertj.core.api.Assertions.assertThatThrownBy;
import static org.mockito.ArgumentMatchers.any;
import static org.mockito.ArgumentMatchers.anyList;
import static org.mockito.ArgumentMatchers.anyLong;
import static org.mockito.ArgumentMatchers.eq;
import static org.mockito.Mockito.lenient;
import static org.mockito.Mockito.mock;
import static org.mockito.Mockito.mockStatic;
import static org.mockito.Mockito.verify;
import static org.mockito.Mockito.when;

/**
 * 三层推荐规则单测（05 §3.1—§3.4）。
 * 覆盖：拓展层 min(3, avg+1)、同题/冷却去重、题量不足固定理由。
 */
@ExtendWith(MockitoExtension.class)
class RecommendationServiceTest {

    @Mock
    private StudentErrorRecordService errorRecordService;

    @Mock
    private KnowledgePointService knowledgePointService;

    @Mock
    private QuestionBankService questionBankService;

    @Mock
    private RecommendationRecordMapper recommendationRecordMapper;

    @Mock
    private PracticeRecordMapper practiceRecordMapper;

    @Mock
    private RepairPriorityService repairPriorityService;

    @Mock
    private PlatformTransactionManager transactionManager;

    private RecommendationService service;

    @org.junit.jupiter.api.BeforeAll
    static void prepareTableMetadata() {
        var config = new com.baomidou.mybatisplus.core.MybatisConfiguration();
        for (var type : List.of(PracticeRecord.class, RecommendationRecord.class, StudentErrorRecord.class)) {
            com.baomidou.mybatisplus.core.metadata.TableInfoHelper.initTableInfo(
                    new org.apache.ibatis.builder.MapperBuilderAssistant(config, ""), type);
        }
    }

    @BeforeEach
    void setUp() {
        lenient().when(transactionManager.getTransaction(any())).thenReturn(null);
        TransactionTemplate transactionTemplate = new TransactionTemplate(transactionManager);
        service = new RecommendationService(errorRecordService, knowledgePointService,
                questionBankService, recommendationRecordMapper, practiceRecordMapper,
                repairPriorityService, 7, transactionTemplate);
        lenient().when(practiceRecordMapper.selectList(any())).thenReturn(List.of());
        lenient().when(practiceRecordMapper.selectPracticedQids(anyLong(), anyLong(), any())).thenReturn(List.of());
        // 先修/后继为空时不查库；给批量查询一个空默认，避免严格 stub 误报
        lenient().when(questionBankService.listByKpIdsIncludeSecondary(anyLong(), anyList()))
                .thenReturn(List.of());
        // 默认无补漏评分：保持原有层序，理由走固定模板
        lenient().when(repairPriorityService.rank(anyLong(), anyLong()))
                .thenReturn(new RepairPriorityService.RankedCourse(List.of(), Map.of()));
        lenient().when(repairPriorityService.explain(any(), any()))
                .thenAnswer(invocation -> invocation.getArgument(1));
        KnowledgePoint kp = new KnowledgePoint();
        kp.setKpId("KP0201");
        kp.setName("关系模型");
        kp.setIsActive(1);
        kp.setCourseId(1L);
        lenient().when(knowledgePointService.getById("KP0201")).thenReturn(kp);
    }

    @Test
    void disabledTargetDoesNotOfferPracticeEvenWhenItsQuestionsRemainActive() {
        var retired = new KnowledgePoint();
        retired.setKpId("OLD");
        retired.setCourseId(1L);
        retired.setIsActive(0);
        when(knowledgePointService.getById("OLD")).thenReturn(retired);
        lenient().when(questionBankService.listByKp(1L, "OLD")).thenReturn(List.of(question("Q", 2, "OLD")));
        try (var stp = mockStatic(StpUtil.class)) {
            stp.when(StpUtil::getLoginIdAsLong).thenReturn(2L);
            assertThat(service.recommend(null, "OLD", 1L)).isEmpty();
        }
        org.mockito.Mockito.verifyNoInteractions(recommendationRecordMapper);
    }

    @Test
    void propertyLayerSelectionAvoidsDuplicatesAndPrioritizesFreshQuestions() {
        try (var stp = mockStatic(StpUtil.class)) {
            stp.when(StpUtil::getLoginIdAsLong).thenReturn(2L);
            for (int size = 0; size <= 6; size++) {
                List<QuestionView> pool = java.util.stream.IntStream.range(0, size)
                        .mapToObj(i -> question("Q" + i, 2)).toList();
                when(questionBankService.listByKp(1L, "KP0201")).thenReturn(pool);
                for (int mask = 0; mask < (1 << size); mask++) {
                    var recent = new java.util.ArrayList<String>();
                    for (int i = 0; i < size; i++) {
                        if ((mask & (1 << i)) != 0) recent.add("Q" + i);
                    }
                    when(practiceRecordMapper.selectPracticedQids(eq(2L), eq(1L), any())).thenReturn(recent);
                    var result = service.recommend(null, "KP0201", 1L);
                    assertThat(result).hasSize(Math.min(size, 3));
                    assertThat(result).extracting(Recommendation::qId).doesNotHaveDuplicates();
                    assertThat(result).extracting(Recommendation::layer).doesNotHaveDuplicates();
                    assertThat(result.stream().limit(size - recent.size()).map(Recommendation::qId)
                            .noneMatch(recent::contains)).as("题池 %s，冷却 %s", size, recent).isTrue();
                }
            }
        }
        org.mockito.Mockito.verifyNoInteractions(recommendationRecordMapper);
    }

    @Test
    void propertyAdvancePrefersNextDifficultyRegardlessOfLinkedPoolOrder() {
        when(questionBankService.listByKp(1L, "KP0201")).thenReturn(List.of(question("A", 1), question("B", 2)));
        when(knowledgePointService.successors("KP0201")).thenReturn(List.of("K2", "K3"));
        try (var stp = mockStatic(StpUtil.class)) {
            stp.when(StpUtil::getLoginIdAsLong).thenReturn(2L);
            for (int index = 0; index <= 4; index++) {
                var pool = new java.util.ArrayList<QuestionView>();
                for (int i = 0; i < 4; i++) pool.add(question("C" + i, 2));
                pool.add(index, question("hard", 3));
                when(questionBankService.listByKpIdsIncludeSecondary(1L, List.of("K2", "K3"))).thenReturn(pool);
                var result = service.recommend(null, "KP0201", 1L);
                assertThat(result).extracting(Recommendation::qId).containsExactly("B", "A", "hard");
            }
        }
        verify(questionBankService, org.mockito.Mockito.times(5))
                .listByKpIdsIncludeSecondary(1L, List.of("K2", "K3"));
    }

    @Test
    void advancePrefersAvgPlusOne() {
        when(questionBankService.listByKp(1L, "KP0201"))
                .thenReturn(List.of(question("Q_0201", 1), question("Q_0213", 2)));
        when(knowledgePointService.prerequisites("KP0201")).thenReturn(List.of());
        when(knowledgePointService.successors("KP0201")).thenReturn(List.of("KP0202"));
        when(questionBankService.listByKpIdsIncludeSecondary(1L, List.of("KP0202")))
                .thenReturn(List.of(question("Q_0219", 2), question("Q_0225", 3)));

        List<Recommendation> result;
        try (MockedStatic<StpUtil> stp = mockStatic(StpUtil.class)) {
            stp.when(StpUtil::getLoginIdAsLong).thenReturn(2L);
            result = service.recommend(null, "KP0201", 1L);
        }

        assertThat(result).extracting(Recommendation::layer)
                .containsExactly("CONSOLIDATE", "VARIANT", "ADVANCE");
        assertThat(result.get(2).qId()).isEqualTo("Q_0225");
        assertThat(result.get(2).difficulty()).isEqualTo(3);
    }

    @Test
    void insufficientPoolUsesFixedReason() {
        when(questionBankService.listByKp(1L, "KP0201"))
                .thenReturn(List.of(question("Q_0201", 1)));
        when(knowledgePointService.prerequisites("KP0201")).thenReturn(List.of());
        when(knowledgePointService.successors("KP0201")).thenReturn(List.of());

        List<Recommendation> result;
        try (MockedStatic<StpUtil> stp = mockStatic(StpUtil.class)) {
            stp.when(StpUtil::getLoginIdAsLong).thenReturn(2L);
            result = service.recommend(null, "KP0201", 1L);
        }

        assertThat(result).hasSize(1);
        assertThat(result.get(0).reason()).isEqualTo("这章题不多，先练这几道");
    }

    @Test
    void consolidateStepsUpOnlyAfterTwoDifferentRecentSuccessesWhenNoFreshPeerExists() {
        var easy = question("A", 2);
        var peer = question("B", 2);
        var next = question("C", 3);
        when(questionBankService.listByKp(1L, "KP0201")).thenReturn(List.of(easy, peer, next));
        when(practiceRecordMapper.selectPracticedQids(eq(2L), eq(1L), any())).thenReturn(List.of("A", "B"));
        when(questionBankService.difficultyByQids(any())).thenReturn(Map.of("A", 2, "B", 2));
        var a = new PracticeRecord();
        a.setQId("A");
        a.setIsCorrect(1);
        var b = new PracticeRecord();
        b.setQId("B");
        b.setIsCorrect(1);
        when(practiceRecordMapper.selectList(any())).thenReturn(List.of(a, b));
        try (var stp = mockStatic(StpUtil.class)) {
            stp.when(StpUtil::getLoginIdAsLong).thenReturn(2L);
            assertThat(service.recommend(null, "KP0201", 1L).getFirst().qId()).isEqualTo("C");
            a.setIsCorrect(0);
            assertThat(service.recommend(null, "KP0201", 1L).getFirst().qId()).isEqualTo("A");
            a.setIsCorrect(1);
            b.setQId("A");
            assertThat(service.recommend(null, "KP0201", 1L).getFirst().qId()).isEqualTo("A");
            b.setQId("B");
            when(questionBankService.difficultyByQids(any())).thenReturn(Map.of("A", 1, "B", 1));
            when(questionBankService.listByKp(1L, "KP0201"))
                    .thenReturn(List.of(question("A", 1), question("B", 1), next));
            assertThat(service.recommend(null, "KP0201", 1L).getFirst().difficulty()).isEqualTo(1);
            when(questionBankService.difficultyByQids(any())).thenReturn(Map.of("A", 2, "B", 2));
            when(questionBankService.listByKp(1L, "KP0201"))
                    .thenReturn(List.of(easy, peer, next, question("D", 2)));
            assertThat(service.recommend(null, "KP0201", 1L).getFirst().qId()).isEqualTo("D");
        }
    }

    @Test
    void cooldownSkipsRecentlyPracticedQuestion() {
        when(practiceRecordMapper.selectPracticedQids(anyLong(), anyLong(), any()))
                .thenReturn(List.of("Q_0201"));
        when(questionBankService.listByKp(1L, "KP0201"))
                .thenReturn(List.of(question("Q_0201", 1), question("Q_0213", 1)));
        when(knowledgePointService.prerequisites("KP0201")).thenReturn(List.of());
        when(knowledgePointService.successors("KP0201")).thenReturn(List.of());

        List<Recommendation> result;
        try (MockedStatic<StpUtil> stp = mockStatic(StpUtil.class)) {
            stp.when(StpUtil::getLoginIdAsLong).thenReturn(2L);
            result = service.recommend(null, "KP0201", 1L);
        }

        assertThat(result).isNotEmpty();
        assertThat(result.get(0).qId()).isEqualTo("Q_0213");
    }

    @Test
    void resolvesCourseIdFromKnowledgePointWhenNotProvided() {
        when(questionBankService.listByKp(1L, "KP0201"))
                .thenReturn(List.of(question("Q_0201", 1)));
        when(knowledgePointService.prerequisites("KP0201")).thenReturn(List.of());
        when(knowledgePointService.successors("KP0201")).thenReturn(List.of());

        List<Recommendation> result;
        try (MockedStatic<StpUtil> stp = mockStatic(StpUtil.class)) {
            stp.when(StpUtil::getLoginIdAsLong).thenReturn(2L);
            result = service.recommend(null, "KP0201", null);
        }

        assertThat(result).isNotEmpty();
    }

    @Test
    void rejectsMismatchedCourseId() {
        assertThatThrownBy(() -> service.recommend(null, "KP0201", 2L))
                .isInstanceOf(BizException.class)
                .hasMessageContaining("courseId");
    }

    @Test
    void repairPriorityReordersLayersAndExplainsReason() {
        when(questionBankService.listByKp(1L, "KP0201"))
                .thenReturn(List.of(question("Q_0201", 2)));
        when(knowledgePointService.prerequisites("KP0201")).thenReturn(List.of("KP0200"));
        when(questionBankService.listByKpIdsIncludeSecondary(1L, List.of("KP0200")))
                .thenReturn(List.of(question("Q_0200", 1, "KP0200")));
        when(knowledgePointService.successors("KP0201")).thenReturn(List.of("KP0202"));
        when(questionBankService.listByKpIdsIncludeSecondary(1L, List.of("KP0202")))
                .thenReturn(List.of(question("Q_0202", 3, "KP0202")));
        when(repairPriorityService.rank(2L, 1L)).thenReturn(new RepairPriorityService.RankedCourse(
                List.of(),
                Map.of("KP0200", priority("KP0200", 0.9, 1),
                        "KP0201", priority("KP0201", 0.4, 0),
                        "KP0202", priority("KP0202", 0.2, -1))));
        when(repairPriorityService.explain(any(), any()))
                .thenReturn("这道题要用到它，已 38 天没答对，把两个概念记混了");

        List<Recommendation> result;
        try (MockedStatic<StpUtil> stp = mockStatic(StpUtil.class)) {
            stp.when(StpUtil::getLoginIdAsLong).thenReturn(2L);
            result = service.recommend(null, "KP0201", 1L);
        }

        // 先修点评分最高 → VARIANT 排到 CONSOLIDATE 前；同分再按层序稳定
        assertThat(result).extracting(Recommendation::qId)
                .containsExactly("Q_0200", "Q_0201", "Q_0202");
        assertThat(result.get(0).reason())
                .isEqualTo("这道题要用到它，已 38 天没答对，把两个概念记混了");
    }

    /** 05 §3.7：top1Reason 只在补漏重排后的第一条非空，其余条为 null（前端据此渲染“最优先”标记）。 */
    @Test
    void top1ReasonOnlyPresentOnFirstAfterRerank() {
        when(questionBankService.listByKp(1L, "KP0201"))
                .thenReturn(List.of(question("Q_0201", 1)));
        when(knowledgePointService.prerequisites("KP0201")).thenReturn(List.of("KP0200"));
        when(knowledgePointService.successors("KP0201")).thenReturn(List.of("KP0202"));
        when(questionBankService.listByKpIdsIncludeSecondary(anyLong(), anyList()))
                .thenReturn(List.of(question("Q_0200", 1, "KP0200"),
                        question("Q_0202", 1, "KP0202")));
        KnowledgePoint firstKp = new KnowledgePoint();
        firstKp.setKpId("KP0200");
        firstKp.setName("关系模型");
        when(repairPriorityService.rank(2L, 1L)).thenReturn(new RepairPriorityService.RankedCourse(
                List.of(firstKp),
                Map.of("KP0200", priority("KP0200", 0.9, 1),
                        "KP0201", priority("KP0201", 0.4, 0),
                        "KP0202", priority("KP0202", 0.2, -1))));
        when(repairPriorityService.explain(any(), any())).thenReturn("这道题要用到它，已 38 天没答对");
        when(repairPriorityService.firstReason(eq("关系模型"), any(), any()))
                .thenReturn("先练关系模型：这道题要用到它，先练它见效最快");

        List<Recommendation> result;
        try (MockedStatic<StpUtil> stp = mockStatic(StpUtil.class)) {
            stp.when(StpUtil::getLoginIdAsLong).thenReturn(2L);
            result = service.recommend(null, "KP0201", 1L);
        }

        assertThat(result).extracting(Recommendation::qId)
                .containsExactly("Q_0200", "Q_0201", "Q_0202");
        assertThat(result.get(0).top1Reason())
                .isEqualTo("先练关系模型：这道题要用到它，先练它见效最快");
        assertThat(result.get(1).top1Reason()).isNull();
        assertThat(result.get(2).top1Reason()).isNull();
    }

    /**
     * 冷却窗口 cutoff 按上海时区计算：把 JVM 默认时区拨到 UTC 后，传给练习记录查询的下界
     * 仍应为上海当前时间减 7 天。把 {@code now(ZONE)} 回退成裸 {@code now()} 即红（差 8 小时）。
     */
    @Test
    void practicedCutoffUsesShanghaiZoneRegardlessOfJvmDefault() throws Exception {
        Method practicedQids = RecommendationService.class
                .getDeclaredMethod("practicedQids", long.class, long.class, int.class);
        practicedQids.setAccessible(true);

        LocalDateTime shanghaiNow;
        TimeZone original = TimeZone.getDefault();
        try {
            TimeZone.setDefault(TimeZone.getTimeZone("UTC"));
            shanghaiNow = LocalDateTime.now(ZoneId.of("Asia/Shanghai"));
            practicedQids.invoke(service, 2L, 1L, 7);
        } finally {
            TimeZone.setDefault(original);
        }

        ArgumentCaptor<LocalDateTime> captor = ArgumentCaptor.forClass(LocalDateTime.class);
        verify(practiceRecordMapper).selectPracticedQids(eq(2L), eq(1L), captor.capture());
        assertThat(Duration.between(shanghaiNow.minusDays(7), captor.getValue()).abs().getSeconds())
                .isLessThan(5);
    }

    /**
     * 并发重复生成：insert 命中唯一键 uk_user_log_q 后的回查必须发生在事务结束之后。
     * 事务内 REPEATABLE READ 快照看不到并发方已提交行（selectOne 返回 null 即等价模拟），
     * 只有事务结束后的新连接查询才能取到已落库批次。修复前直接抛 DuplicateKeyException。
     */
    @Test
    void propertyConcurrentWinnerIsReadAfterRollbackAtEveryFailurePosition() {
        var record = new StudentErrorRecord();
        record.setLogId("L");
        record.setQId("skip");
        record.setKpId("KP0201");
        when(errorRecordService.getConfirmed("L")).thenReturn(record);
        when(questionBankService.listByKp(1L, "KP0201")).thenReturn(List.of(
                question("skip", 2), question("A", 2), question("B", 1), question("C", 3)));
        var batch = new java.util.ArrayList<RecommendationRecord>();
        for (int i = 0; i < 3; i++) {
            var row = new RecommendationRecord();
            row.setQId(List.of("A", "B", "C").get(i));
            row.setRecommendationId(100L + i);
            row.setIsAdopted(i % 2);
            batch.add(row);
        }
        try (var stp = mockStatic(StpUtil.class)) {
            stp.when(StpUtil::getLoginIdAsLong).thenReturn(2L);
            for (int position = 0; position < 3; position++) {
                when(recommendationRecordMapper.selectList(any())).thenReturn(List.of()).thenReturn(batch);
                var remaining = new java.util.concurrent.atomic.AtomicInteger(position);
                org.mockito.Mockito.doAnswer(call -> {
                    if (remaining.getAndDecrement() == 0) throw new DuplicateKeyException("duplicate");
                    return 1;
                }).when(recommendationRecordMapper).insert(any(RecommendationRecord.class));
                org.mockito.Mockito.clearInvocations(transactionManager, errorRecordService, recommendationRecordMapper);
                var result = service.recommend("L", null, 1L);
                assertThat(result).extracting(Recommendation::qId).containsExactly("A", "B", "C");
                assertThat(result).extracting(Recommendation::isAdopted).containsExactly(false, true, false);
                assertThat(result).extracting(Recommendation::recommendationId).containsExactly(100L, 101L, 102L);
                var order = org.mockito.Mockito.inOrder(transactionManager, errorRecordService, recommendationRecordMapper);
                order.verify(errorRecordService).lockForRecommendation("L", 2L);
                order.verify(recommendationRecordMapper).selectList(any());
                order.verify(transactionManager).rollback(any());
                order.verify(errorRecordService).lockForRecommendation("L", 2L);
                order.verify(recommendationRecordMapper).selectList(any());
            }
        }
    }

    @Test
    void duplicatePersistReloadsExistingBatchAfterTransactionEnds() {
        StudentErrorRecord record = new StudentErrorRecord();
        record.setLogId("EL_1");
        record.setUserId(2L);
        record.setQId("Q_0301");
        record.setKpId("KP0201");
        when(errorRecordService.getConfirmed("EL_1")).thenReturn(record);
        when(questionBankService.listByKp(1L, "KP0201"))
                .thenReturn(List.of(question("Q_0301", 1), question("Q_0302", 2)));
        when(knowledgePointService.prerequisites("KP0201")).thenReturn(List.of());
        when(knowledgePointService.successors("KP0201")).thenReturn(List.of());
        when(recommendationRecordMapper.insert(any(RecommendationRecord.class)))
                .thenThrow(new DuplicateKeyException("uk_user_log_q"));
        RecommendationRecord existing = new RecommendationRecord();
        existing.setRecommendationId(9L);
        existing.setUserId(2L);
        existing.setLogId("EL_1");
        existing.setQId("Q_0302");
        existing.setLayer("CONSOLIDATE");
        existing.setReason("同一块知识，再练一道");
        existing.setRankNo(1);
        existing.setIsAdopted(1);
        // 事务内快照看不到并发提交：旧实现据此判定“不存在”并重抛
        lenient().when(recommendationRecordMapper.selectOne(any())).thenReturn(null);
        when(recommendationRecordMapper.selectList(any())).thenReturn(List.of()).thenReturn(List.of(existing));

        List<Recommendation> result;
        try (MockedStatic<StpUtil> stp = mockStatic(StpUtil.class)) {
            stp.when(StpUtil::getLoginIdAsLong).thenReturn(2L);
            result = service.recommend("EL_1", null, 1L);
        }

        assertThat(result).isNotEmpty();
        assertThat(result.get(0).recommendationId()).isEqualTo(9L);
        assertThat(result.get(0).isAdopted()).isTrue();
    }

    @Test
    void overlappingBatchesKeepFreshQuestionsAndCurrentOrder() {
        var record = new StudentErrorRecord();
        record.setLogId("L");
        record.setKpId("KP0201");
        when(errorRecordService.getConfirmed("L")).thenReturn(record);
        when(questionBankService.listByKp(1L, "KP0201")).thenReturn(List.of(
                question("A", 2), question("B", 1), question("C", 3)));
        var old = new RecommendationRecord();
        old.setQId("B");
        old.setIsAdopted(1);
        old.setRecommendationId(27L);
        old.setReason("过期理由");
        when(recommendationRecordMapper.selectList(any())).thenReturn(List.of()).thenReturn(List.of(old));
        when(recommendationRecordMapper.insert(any(RecommendationRecord.class)))
                .thenThrow(new DuplicateKeyException("overlap")).thenAnswer(call -> {
                    RecommendationRecord row = call.getArgument(0);
                    row.setRecommendationId("A".equals(row.getQId()) ? 40L : 41L);
                    return 1;
                });
        try (var stp = mockStatic(StpUtil.class)) {
            stp.when(StpUtil::getLoginIdAsLong).thenReturn(2L);
            var result = service.recommend("L", null, 1L);
            assertThat(result).extracting(Recommendation::qId).containsExactly("A", "B", "C");
            assertThat(result).extracting(Recommendation::recommendationId).containsExactly(40L, 27L, 41L);
            assertThat(result.get(1).isAdopted()).isTrue();
            assertThat(result.get(1).reason()).isNotEqualTo("过期理由");
        }
    }

    private RepairPriorityService.Priority priority(String kpId, double score, int distance) {
        return new RepairPriorityService.Priority(kpId, score, distance, distance < 0,
                1.0, 1.0, "CONCEPT_CONFUSION", 38, null);
    }

    private QuestionView question(String qId, int difficulty) {
        return question(qId, difficulty, "KP0201");
    }

    private QuestionView question(String qId, int difficulty, String kpId) {
        return new QuestionView(qId, kpId, "单选", "题干-" + qId, List.of(), difficulty, "教材");
    }

    /** 三种方法只能看到同一组三道候选题与历史，留出的下一次作答只用于计分。 */
    @Test
    void compareFirstRecommendationOnHeldOutAttempts() {
        var now = LocalDateTime.of(2027, 1, 1, 12, 0);
        var courses = mock(CourseService.class);
        var errors = mock(StudentErrorRecordMapper.class);
        var engine = new RepairPriorityService(practiceRecordMapper, errors, courses,
                knowledgePointService, 30.0, 7, 180);
        var points = new ArrayList<KnowledgePoint>();
        var edges = new ArrayList<KnowledgePrereq>();
        var ids = List.of("Q_0200", "Q_0201", "Q_0202");
        for (int i = 0; i < 3; i++) {
            var kp = new KnowledgePoint();
            kp.setKpId("KP020" + i);
            kp.setCourseId(1L);
            kp.setIsActive(1);
            kp.setSortNo(i);
            points.add(kp);
            if (i > 0) {
                var edge = new KnowledgePrereq();
                edge.setKpId(kp.getKpId());
                edge.setPrereqKpId(points.get(i - 1).getKpId());
                edges.add(edge);
            }
        }
        when(courses.listActiveKnowledgePoints(1L)).thenReturn(points);
        when(knowledgePointService.listPrereqEdges(any())).thenReturn(edges);
        when(knowledgePointService.prerequisites("KP0201")).thenReturn(List.of("KP0200"));
        when(knowledgePointService.successors("KP0201")).thenReturn(List.of("KP0202"));
        when(questionBankService.listByKp(1L, "KP0201")).thenReturn(List.of(question(ids.get(1), 2)));
        for (int i : List.of(0, 2)) {
            String kp = points.get(i).getKpId();
            when(questionBankService.listByKpIdsIncludeSecondary(1L, List.of(kp)))
                    .thenReturn(List.of(question(ids.get(i), i + 1, kp)));
        }
        var signals = new ArrayList<KpPracticeSignal>();
        when(practiceRecordMapper.selectKpSignals(anyLong(), anyLong(), any())).thenReturn(signals);
        when(repairPriorityService.rank(2L, 1L)).thenAnswer(call -> engine.rank(2L, 1L, now));
        try (MockedStatic<StpUtil> stp = mockStatic(StpUtil.class)) {
            stp.when(StpUtil::getLoginIdAsLong).thenReturn(2L);
            for (boolean drift : List.of(false, true)) {
                var history = new Random(20270101);
                var policy = new Random(1105);
                var future = new Random(3721);
                int[] hits = new int[3];
                int[] weakest = new int[3];
                for (int sample = 0; sample < 300; sample++) {
                    signals.clear();
                    var risks = new ArrayList<>(List.of(0.15, 0.40, 0.75));
                    Collections.shuffle(risks, history);
                    for (int i = 0; i < 3; i++) {
                        var signal = new KpPracticeSignal();
                        signal.setKpId(points.get(i).getKpId());
                        signal.setTotalCount(6);
                        int wrong = 0;
                        // 变化组在最后两轮之前轮换各点的答错概率。
                        for (int step = 6; step >= 1; step--) {
                            double risk = risks.get(drift && step > 2 ? (i + 1) % 3 : i);
                            if (history.nextDouble() < risk) {
                                wrong++;
                            } else {
                                signal.setLastCorrectAt(now.minusDays(step * 4L));
                            }
                        }
                        signal.setWrongCount(wrong);
                        signal.setLastPracticedAt(now.minusDays(4));
                        signals.add(signal);
                    }
                    var actual = service.recommend(null, "KP0201", 1L);
                    assertThat(actual).extracting(Recommendation::qId).containsExactlyInAnyOrderElementsOf(ids);
                    var pool = new ArrayList<>(List.of(0, 1, 2));
                    Collections.shuffle(pool, policy);
                    int byErrors = Collections.max(pool,
                            java.util.Comparator.comparingInt(i -> signals.get(i).getWrongCount()));
                    int[] picks = {policy.nextInt(3), byErrors, ids.indexOf(actual.getFirst().qId())};
                    boolean[] missed = new boolean[3];
                    for (int i = 0; i < 3; i++) {
                        missed[i] = future.nextDouble() < risks.get(i);
                    }
                    for (int i = 0; i < picks.length; i++) {
                        if (missed[picks[i]]) hits[i]++;
                        if (picks[i] == risks.indexOf(0.75)) weakest[i]++;
                    }
                }
                System.out.printf("SIX_COMPARE drift=%s n=300 hits=%s weakest=%s%n", drift,
                        java.util.Arrays.toString(hits), java.util.Arrays.toString(weakest));
            }
        }
    }
}
