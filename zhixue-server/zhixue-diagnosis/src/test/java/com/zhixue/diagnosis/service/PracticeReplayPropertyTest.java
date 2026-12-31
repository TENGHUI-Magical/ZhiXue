package com.zhixue.diagnosis.service;

import cn.dev33.satoken.stp.StpUtil;
import com.zhixue.common.api.ErrorCode;
import com.zhixue.common.exception.BizException;
import com.zhixue.course.entity.KnowledgePoint;
import com.zhixue.course.entity.QuestionBank;
import com.zhixue.course.service.KnowledgePointService;
import com.zhixue.course.service.QuestionBankService;
import com.zhixue.diagnosis.dto.PracticeCreateRequest;
import com.zhixue.diagnosis.dto.PracticeStartRequest;
import com.zhixue.diagnosis.entity.PracticeRecord;
import com.zhixue.diagnosis.entity.RecommendationRecord;
import com.zhixue.diagnosis.mapper.PracticeRecordMapper;
import com.zhixue.diagnosis.mapper.RecommendationRecordMapper;
import org.junit.jupiter.api.Test;
import org.springframework.dao.DuplicateKeyException;
import org.springframework.data.redis.core.StringRedisTemplate;
import org.springframework.data.redis.core.script.RedisScript;
import org.springframework.transaction.support.TransactionTemplate;

import java.time.LocalDateTime;
import java.time.ZoneId;
import java.time.format.DateTimeFormatter;
import java.util.List;
import java.util.function.Consumer;

import static org.junit.jupiter.api.Assertions.*;
import static org.mockito.ArgumentMatchers.*;
import static org.mockito.Mockito.*;

class PracticeReplayPropertyTest {
    private final PracticeRecordMapper records = mock(PracticeRecordMapper.class);
    private final RecommendationRecordMapper adopted = mock(RecommendationRecordMapper.class);
    private final KnowledgePointService points = mock(KnowledgePointService.class);
    private final QuestionBankService bank = mock(QuestionBankService.class);
    private final TransactionTemplate tx = mock(TransactionTemplate.class);
    private final StringRedisTemplate redis = mock(StringRedisTemplate.class);
    private final PracticeService service = new PracticeService(records, adopted, points, bank, tx, redis);

    @Test
    void duplicateBeforeOrDuringInsertAlwaysReturnsTheWinnerWithoutAdoptingAgain() {
        when(points.getById("K")).thenReturn(new KnowledgePoint());
        var question = new QuestionBank();
        question.setAnswerText("A");
        question.setQuestionType("单选");
        when(bank.getById("Q")).thenReturn(question);
        var recommendation = new RecommendationRecord();
        recommendation.setQId("Q");
        recommendation.setUserId(7L);
        when(adopted.selectById(3L)).thenReturn(recommendation);
        doAnswer(call -> {
            Consumer<?> run = call.getArgument(0);
            run.accept(null);
            return null;
        }).when(tx).executeWithoutResult(any());
        when(records.insert(any(PracticeRecord.class))).thenThrow(new DuplicateKeyException("duplicate"));
        try (var stp = mockStatic(StpUtil.class)) {
            stp.when(StpUtil::getLoginIdAsLong).thenReturn(7L);
            for (boolean race : List.of(true, false)) {
                for (int correct : List.of(0, 1)) {
                    for (Integer cost : new Integer[]{null, 0, 23, 1800}) {
                        var winner = new PracticeRecord();
                        winner.setPracticeId(7L);
                        winner.setQId("Q");
                        winner.setKpId("K");
                        winner.setSource("RECOMMEND");
                        winner.setRecommendationId(3L);
                        winner.setIsCorrect(correct);
                        winner.setCostSeconds(cost);
                        when(records.selectOne(any())).thenReturn(race ? null : winner, winner);
                        var req = new PracticeCreateRequest("Q", "K", true, correct == 0 ? "A" : "B",
                                null, 9999, null, "RECOMMEND", 3L, "same-token");
                        var result = service.submit(req);
                        assertTrue(result.duplicate());
                        assertEquals(7L, result.practiceId());
                        assertEquals(correct == 1, result.isCorrect());
                        assertEquals(cost, result.costSeconds());
                    }
                }
            }
        }
        verify(records, times(8)).insert(any(PracticeRecord.class));
        verify(adopted, never()).update(any(), any());
    }

    @Test
    @SuppressWarnings("unchecked")
    void beginUsesTheFirstTimestampFallsBackOnFailureAndRefusesExcessStarts() {
        var fmt = DateTimeFormatter.ofPattern("yyyy-MM-dd HH:mm:ss");
        ZoneId shanghai = ZoneId.of("Asia/Shanghai");
        try (var stp = mockStatic(StpUtil.class)) {
            stp.when(StpUtil::getLoginIdAsLong).thenReturn(7L);
            for (long opens : new long[]{1, 99, 199, 200, 201, 202}) {
                var req = new PracticeStartRequest("Q", "token-" + opens);
                var date = LocalDateTime.of(2024, 2, 29, 0, 1).plusDays(opens);
                String stored = opens > 200 ? "FULL" : Long.toString(date.atZone(shanghai).toInstant().toEpochMilli());
                doReturn(stored).when(redis).execute(any(RedisScript.class), eq(List.of("zhixue:practice:start:open:7")),
                        eq("1:Q:token-" + opens), anyString(), eq("86400000"), eq("200"));
                if (opens > 200) {
                    assertEquals(ErrorCode.RATE_LIMITED,
                            assertThrows(BizException.class, () -> service.begin(req)).getErrorCode());
                } else {
                    assertEquals(date.format(fmt), service.begin(req).startedAt());
                }
            }
            for (String bad : new String[]{null, "", "bad", "1234567890123456789012345678", "offline"}) {
                var stub = "offline".equals(bad) ? doThrow(new IllegalStateException("offline")) : doReturn(bad);
                stub.when(redis).execute(any(RedisScript.class), anyList(),
                        anyString(), anyString(), anyString(), anyString());
                LocalDateTime lower = LocalDateTime.now(shanghai).withNano(0);
                var result = service.begin(new PracticeStartRequest("Q", "token"));
                var at = LocalDateTime.parse(result.startedAt(), fmt);
                assertFalse(at.isBefore(lower) || at.isAfter(LocalDateTime.now(shanghai)));
                assertEquals("token", result.clientToken());
            }
        }
    }

    @Test
    void planCompletionRejectsBlankReplayKeysForBothOutcomes() {
        for (String token : new String[]{null, "", "\t", "  ", "\n"}) {
            for (boolean correct : List.of(true, false)) {
                assertEquals(ErrorCode.PARAM_ERROR, assertThrows(BizException.class, () ->
                        service.recordPlanCompletion(7L, "Q", "K", token, "A", correct, null, null)).getErrorCode());
            }
        }
        verifyNoInteractions(records);
    }
}
