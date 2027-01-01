package com.zhixue.diagnosis.service;

import com.baomidou.mybatisplus.core.conditions.query.LambdaQueryWrapper;
import com.zhixue.diagnosis.dto.UserPracticeAgg;
import com.zhixue.diagnosis.entity.PracticeRecord;
import com.zhixue.diagnosis.entity.StudentErrorRecord;
import com.zhixue.diagnosis.mapper.PracticeRecordMapper;
import com.zhixue.diagnosis.mapper.StudentErrorRecordMapper;
import org.springframework.stereotype.Service;

import java.time.LocalDateTime;
import java.util.Collection;
import java.util.List;

/** 教师查询的诊断数据入口。调用方先校验课程归属，空题集不得放宽为全校范围。 */
@Service
public class LearningRecordQueryService {
    private static final int ERROR_LIMIT = 20;
    private final PracticeRecordMapper practices;
    private final StudentErrorRecordMapper errors;

    public LearningRecordQueryService(PracticeRecordMapper practices, StudentErrorRecordMapper errors) {
        this.practices = practices;
        this.errors = errors;
    }

    /** 仅统计授权课程的题目，学生列表为空表示整门课。 */
    public List<UserPracticeAgg> aggregateByUser(List<String> questions, Collection<Long> users,
                                                LocalDateTime since) {
        return questions.isEmpty() ? List.of() : practices.aggregateByUser(questions, users, since);
    }

    /** 计数与翻页使用相同的学生、课程题集、日期范围。 */
    public long countByUserPaged(long userId, List<String> questions, LocalDateTime from, LocalDateTime to) {
        return questions.isEmpty() ? 0 : practices.countByUserPaged(userId, questions, from, to);
    }

    public List<PracticeRecord> selectByUserPaged(long userId, List<String> questions, LocalDateTime from,
                                                 LocalDateTime to, int limit, int offset) {
        if (questions.isEmpty()) return List.of();
        return practices.selectByUserPaged(userId, questions, from, to, limit, offset);
    }

    /** 只在班级对应的课程知识点范围内查最近的错题。 */
    public List<StudentErrorRecord> latestErrors(long userId, List<String> kpIds) {
        if (kpIds.isEmpty()) return List.of();
        return errors.selectList(new LambdaQueryWrapper<StudentErrorRecord>()
                .eq(StudentErrorRecord::getUserId, userId)
                .in(StudentErrorRecord::getKpId, kpIds)
                .orderByDesc(StudentErrorRecord::getCreatedAt)
                .last("LIMIT " + ERROR_LIMIT));
    }
}
