package com.zhixue.plan.service;

import cn.dev33.satoken.stp.StpUtil;
import com.zhixue.common.api.ErrorCode;
import com.zhixue.common.exception.BizException;
import com.zhixue.course.entity.Course;
import com.zhixue.course.entity.KnowledgePoint;
import com.zhixue.course.entity.QuestionBank;
import com.zhixue.course.service.CourseService;
import com.zhixue.course.service.KnowledgePointService;
import com.zhixue.course.service.QuestionBankService;
import com.zhixue.diagnosis.dto.UserPracticeAgg;
import com.zhixue.diagnosis.entity.PracticeRecord;
import com.zhixue.diagnosis.entity.StudentErrorRecord;
import com.zhixue.diagnosis.service.LearningRecordQueryService;
import com.zhixue.diagnosis.service.MasteryAggregationService;
import com.zhixue.common.util.CsvWriter;
import com.zhixue.common.util.NameMasker;
import com.zhixue.plan.dto.TeacherStudentViews;
import com.zhixue.plan.dto.UserPlanAgg;
import com.zhixue.plan.mapper.StudyPlanMapper;
import com.zhixue.user.service.UserQueryService;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.stereotype.Service;

import java.time.DayOfWeek;
import java.time.LocalDate;
import java.time.LocalDateTime;
import java.time.ZoneId;
import java.time.format.DateTimeFormatter;
import java.util.ArrayList;
import java.util.Comparator;
import java.util.HashMap;
import java.util.LinkedHashSet;
import java.util.List;
import java.util.Map;
import java.util.Objects;
import java.util.Set;
import java.util.stream.Collectors;

/**
 * 教师查看学生学习记录（契约 C12）。
 *
 * <p>学生集合 = 在该课程题目上有作答记录的学生（无 course_student 表，复用 practice_record）。
 * 权限：TEACHER 且课程归属教师；姓名脱敏；不返回图片/OCR 原文。</p>
 *
 * <p>性能（整合为单一实现）：
 * 列表与摘要一律走 SQL 聚合（GROUP BY user_id / user_id+kp_id），JVM 只接收
 * “每学生一行 / 每学生-知识点一行”的有界结果；排序（含 masteryAsc）在全局聚合结果上完成，
 * 修正“只对当前页排序”的全局顺序错误。明细分页使用参数绑定的 LIMIT/OFFSET。</p>
 */
@Service
public class TeacherStudentService {

    private static final ZoneId ZONE = ZoneId.of("Asia/Shanghai");
    private static final DateTimeFormatter DATE_TIME = DateTimeFormatter.ofPattern("yyyy-MM-dd HH:mm:ss");
    private static final List<String> SORTS = List.of("lastActiveDesc", "masteryAsc", "practiceDesc");

    private final CourseService courseService;
    private final QuestionBankService questionBankService;
    private final KnowledgePointService knowledgePointService;
    private final LearningRecordQueryService learningRecords;
    private final StudyPlanMapper studyPlanMapper;
    private final UserQueryService userQueryService;
    private final MasteryAggregationService masteryAggregationService;
    private final int minSamples;
    /** 聚合时间窗（天）：与掌握度半衰期共用配置组，窗口外历史不实时算 */
    private final int aggregateWindowDays;

    public TeacherStudentService(CourseService courseService,
                                 QuestionBankService questionBankService,
                                 KnowledgePointService knowledgePointService,
                                 LearningRecordQueryService learningRecords,
                                 StudyPlanMapper studyPlanMapper,
                                 UserQueryService userQueryService,
                                 MasteryAggregationService masteryAggregationService,
                                 @Value("${mastery.min-samples:3}") int minSamples,
                                 @Value("${mastery.aggregate-window-days:180}") int aggregateWindowDays) {
        this.courseService = courseService;
        this.questionBankService = questionBankService;
        this.knowledgePointService = knowledgePointService;
        this.learningRecords = learningRecords;
        this.studyPlanMapper = studyPlanMapper;
        this.userQueryService = userQueryService;
        this.masteryAggregationService = masteryAggregationService;
        this.minSamples = Math.max(1, minSamples);
        this.aggregateWindowDays = Math.max(1, aggregateWindowDays);
    }

    /** 聚合窗口起点：教师端全课程聚合只扫窗口内记录，跨学年历史走快照。 */
    private LocalDateTime aggregateSince(LocalDateTime now) {
        return now.minusDays(aggregateWindowDays);
    }

    /** 课程学生聚合列表。 */
    public TeacherStudentViews.Page page(long courseId, int page, int size, String sort) {
        StpUtil.checkRole("TEACHER");
        validatePage(page, size);
        String sortKey = normalizeSort(sort);
        return rankedPage(courseId, sortKey, page, size);
    }

    /**
     * 班级学情 CSV 导出（学期材料）：与列表同一聚合与排序，导出完整筛选结果而非当前分页。
     * 权限与列表一致：TEACHER + 课程归属；姓名脱敏同口径。
     */
    public byte[] exportCsv(long courseId, String sort) {
        StpUtil.checkRole("TEACHER");
        String sortKey = normalizeSort(sort);
        var items = rankedPage(courseId, sortKey, 1, Integer.MAX_VALUE).records();
        List<List<String>> rows = new ArrayList<>(items.size());
        for (TeacherStudentViews.StudentItem item : items) {
            rows.add(List.of(
                    String.valueOf(item.userId()),
                    item.displayName(),
                    str(item.practiceCount()),
                    item.correctRate() == null ? "" : String.valueOf(item.correctRate()),
                    item.avgCostSeconds() == null ? "" : String.valueOf(item.avgCostSeconds()),
                    item.avgMastery() == null ? "" : String.valueOf(item.avgMastery()),
                    str(item.errorCount()),
                    str(item.planDone()),
                    str(item.planTotal()),
                    item.lastActiveAt() == null ? "" : item.lastActiveAt()));
        }
        return CsvWriter.write(CLASS_CSV_HEADER, rows);
    }

    private static final List<String> CLASS_CSV_HEADER = List.of(
            "学生ID", "姓名（脱敏）", "练习次数", "正确率", "平均耗时（秒）",
            "平均掌握度", "错题数", "本周完成题数", "本周计划题数", "最近活跃时间");

    private String normalizeSort(String sort) {
        String sortKey = sort == null || sort.isBlank() ? "lastActiveDesc" : sort.trim();
        if (!SORTS.contains(sortKey)) {
            throw new BizException(ErrorCode.PARAM_ERROR,
                    "sort 仅允许 lastActiveDesc/masteryAsc/practiceDesc");
        }
        return sortKey;
    }

    /** 全班排名后分页。仅按掌握度排序时，排名本身才需要全班的知识点明细。 */
    private TeacherStudentViews.Page rankedPage(long courseId, String sortKey, int page, int size) {
        ensureOwnership(courseId);
        List<String> qIds = questionBankService.listQidsByCourse(courseId);
        if (qIds.isEmpty()) {
            return new TeacherStudentViews.Page(page, size, 0, List.of());
        }
        LocalDateTime now = LocalDateTime.now(ZONE);
        var aggregates = learningRecords.aggregateByUser(qIds, null, aggregateSince(now)).stream()
                .filter(row -> row.getUserId() != null).collect(Collectors.toCollection(ArrayList::new));
        int total = aggregates.size();
        long offset = (long) (page - 1) * size;
        if (offset >= total) {
            return new TeacherStudentViews.Page(page, size, total, List.of());
        }
        int from = (int) offset;
        int to = (int) Math.min(total, offset + size);
        boolean sortByMastery = "masteryAsc".equals(sortKey);
        if (!sortByMastery) {
            // 与返回值一致，时间按秒比较，次数缺失按零处理，并列时按学号排序。
            Comparator<UserPracticeAgg> order = "practiceDesc".equals(sortKey)
                    ? Comparator.comparingInt((UserPracticeAgg row) ->
                            Objects.requireNonNullElse(row.getPracticeCount(), 0)).reversed()
                    : Comparator.comparing(row -> row.getLastActiveAt() == null ? null
                            : row.getLastActiveAt().withNano(0), Comparator.nullsLast(Comparator.reverseOrder()));
            aggregates.sort(order.thenComparing(UserPracticeAgg::getUserId));
        }
        var scope = sortByMastery ? aggregates : aggregates.subList(from, to);
        Set<Long> userIds = scope.stream().map(UserPracticeAgg::getUserId)
                .collect(Collectors.toCollection(LinkedHashSet::new));
        var kpByUser = masteryAggregationService
                .courseMastery(qIds, courseKpIds(courseId), userIds, now, aggregateSince(now)).byUser();
        var rows = new ArrayList<TeacherStudentViews.StudentItem>(scope.size());
        for (var row : scope) {
            rows.add(buildItem(row.getUserId(), row, kpByUser.getOrDefault(row.getUserId(), List.of()),
                    null, new int[2]));
        }
        if (sortByMastery) {
            rows.sort(Comparator.comparing(TeacherStudentViews.StudentItem::avgMastery,
                    Comparator.nullsLast(Double::compareTo)).thenComparing(TeacherStudentViews.StudentItem::userId));
        }
        return new TeacherStudentViews.Page(page, size, total,
                withDisplayDetails(sortByMastery ? rows.subList(from, to) : rows));
    }

    /** 姓名和周计划不参与排名。列表只补齐本页，导出补齐所有已授权的学生。 */
    private List<TeacherStudentViews.StudentItem> withDisplayDetails(List<TeacherStudentViews.StudentItem> items) {
        if (items.isEmpty()) {
            return List.of();
        }
        Set<Long> ids = items.stream().map(TeacherStudentViews.StudentItem::userId)
                .collect(Collectors.toCollection(LinkedHashSet::new));
        Map<Long, int[]> plans = loadPlanProgress(ids);
        Map<Long, String> names = userQueryService.findDisplayNames(ids);
        return items.stream().map(item -> {
            int[] plan = plans.get(item.userId());
            return new TeacherStudentViews.StudentItem(item.userId(), NameMasker.mask(names.get(item.userId())),
                    item.practiceCount(), item.correctRate(), item.avgCostSeconds(), item.avgMastery(),
                    item.errorCount(), plan == null ? 0 : plan[1], plan == null ? 0 : plan[0], item.lastActiveAt());
        }).toList();
    }

    private static String str(int value) {
        return String.valueOf(value);
    }

    /** 单个学生学习记录详情。 */
    public TeacherStudentViews.LearningRecord learningRecords(long courseId, long userId,
                                                              LocalDate from, LocalDate to,
                                                              int page, int size) {
        StpUtil.checkRole("TEACHER");
        validatePage(page, size);
        ensureOwnership(courseId);
        List<String> qIds = questionBankService.listQidsByCourse(courseId);
        if (qIds.isEmpty()) {
            throw new BizException(ErrorCode.NOT_FOUND, "该学生在本课程暂无学习记录");
        }
        List<Long> single = List.of(userId);
        LocalDateTime now = LocalDateTime.now(ZONE);
        List<UserPracticeAgg> aggregateList = learningRecords.aggregateByUser(qIds, single,
                aggregateSince(now));
        if (aggregateList.isEmpty() || aggregateList.get(0).getPracticeCount() == null
                || aggregateList.get(0).getPracticeCount() <= 0) {
            throw new BizException(ErrorCode.NOT_FOUND, "该学生在本课程暂无学习记录");
        }
        UserPracticeAgg aggregate = aggregateList.get(0);
        List<MasteryAggregationService.KpMastery> kpAggs = masteryAggregationService
                .studentCourseMastery(qIds, courseKpIds(courseId), userId, now, aggregateSince(now))
                .kps();
        Map<String, KnowledgePoint> kpById = knowledgePointService.findByIds(courseKpIds(courseId));
        Map<Long, String> names = userQueryService.findDisplayNames(single);
        Map<Long, int[]> planProgress = loadPlanProgress(Set.of(userId));
        TeacherStudentViews.StudentItem summary = buildItem(userId, aggregate, kpAggs,
                mask(names.get(userId)), planProgress.getOrDefault(userId, new int[2]));

        LocalDateTime fromTime = from == null ? null : from.atStartOfDay();
        LocalDateTime toTime = to == null ? null : to.atTime(23, 59, 59);
        long total = learningRecords.countByUserPaged(userId, qIds, fromTime, toTime);
        long offset = (long) (page - 1) * size;
        List<PracticeRecord> rows = total == 0 || offset >= total || offset > Integer.MAX_VALUE
                ? List.of()
                : learningRecords.selectByUserPaged(userId, qIds, fromTime, toTime,
                size, (int) offset);
        Set<String> pageQIds = new LinkedHashSet<>();
        rows.forEach(row -> {
            if (row.getQId() != null && !row.getQId().isBlank()) {
                pageQIds.add(row.getQId());
            }
        });
        Map<String, QuestionBank> questionById = pageQIds.isEmpty() ? Map.of()
                : questionBankService.findByIds(pageQIds);
        List<TeacherStudentViews.PracticeItem> practices = new ArrayList<>(rows.size());
        for (PracticeRecord row : rows) {
            QuestionBank question = questionById.get(row.getQId());
            KnowledgePoint kp = row.getKpId() == null ? null : kpById.get(row.getKpId());
            practices.add(new TeacherStudentViews.PracticeItem(
                    row.getPracticeId(), row.getQId(),
                    question == null ? null : question.getQuestionText(),
                    row.getKpId(), kp == null ? null : kp.getName(),
                    row.getIsCorrect() == null ? null : row.getIsCorrect() == 1,
                    row.getMyAnswer(),
                    question == null ? null : question.getAnswerText(),
                    row.getCostSeconds(), row.getErrorType(), row.getSource(),
                    row.getCreatedAt() == null ? null : DATE_TIME.format(row.getCreatedAt())));
        }

        List<TeacherStudentViews.ErrorItem> errors = loadErrors(userId, kpById);
        List<TeacherStudentViews.KpMastery> kpMastery =
                buildKpMastery(kpAggs, kpById);
        return new TeacherStudentViews.LearningRecord(summary,
                new TeacherStudentViews.PracticePage(page, size, total, practices),
                errors, kpMastery);
    }

    private void validatePage(int page, int size) {
        if (page < 1) {
            throw new BizException(ErrorCode.PARAM_ERROR, "page 必须大于 0");
        }
        if (size < 1 || size > 50) {
            throw new BizException(ErrorCode.PARAM_ERROR, "size 必须在 1—50 之间");
        }
    }

    private Course ensureOwnership(long courseId) {
        if (courseId <= 0) {
            throw new BizException(ErrorCode.PARAM_ERROR, "courseId 非法");
        }
        Course course = courseService.getActiveById(courseId);
        long teacherId = StpUtil.getLoginIdAsLong();
        // P1-1 fail-closed：teacherId 为空一律拒绝，消除「无归属教师即放行」的危险写法。
        if (course.getTeacherId() == null) {
            throw new BizException(ErrorCode.FORBIDDEN, "课程无归属教师，禁止访问");
        }
        if (!Objects.equals(course.getTeacherId(), teacherId)) {
            throw new BizException(ErrorCode.FORBIDDEN, "无权查看其他教师的课程");
        }
        return course;
    }

    private List<String> courseKpIds(long courseId) {
        return courseService.listActiveKnowledgePoints(courseId).stream()
                .map(KnowledgePoint::getKpId)
                .filter(Objects::nonNull)
                .toList();
    }

    private Map<Long, int[]> loadPlanProgress(Set<Long> userIds) {
        if (userIds == null || userIds.isEmpty()) {
            return Map.of();
        }
        LocalDate monday = LocalDate.now(ZONE).with(DayOfWeek.MONDAY);
        LocalDate sunday = monday.plusDays(6);
        List<UserPlanAgg> rows = studyPlanMapper.aggregateProgress(userIds, monday, sunday);
        Map<Long, int[]> result = new HashMap<>();
        for (UserPlanAgg row : rows) {
            if (row.getUserId() == null) {
                continue;
            }
            result.put(row.getUserId(), new int[]{
                    row.getPlanTotal() == null ? 0 : row.getPlanTotal(),
                    row.getPlanDone() == null ? 0 : row.getPlanDone()});
        }
        return result;
    }

    private TeacherStudentViews.StudentItem buildItem(long userId, UserPracticeAgg aggregate,
                                                      List<MasteryAggregationService.KpMastery> kpAggs,
                                                      String displayName, int[] plan) {
        int practiceCount = aggregate.getPracticeCount() == null ? 0 : aggregate.getPracticeCount();
        int wrongCount = aggregate.getWrongCount() == null ? 0 : aggregate.getWrongCount();
        int errorQidCount = aggregate.getErrorQidCount() == null ? 0 : aggregate.getErrorQidCount();
        Double correctRate = practiceCount >= minSamples
                ? round3((practiceCount - wrongCount) / (double) practiceCount) : null;
        Integer avgCostSeconds = aggregate.getAvgCostSeconds() == null ? null
                : (int) Math.round(aggregate.getAvgCostSeconds());
        Double avgMastery = null;
        if (!kpAggs.isEmpty()) {
            double sum = 0;
            for (MasteryAggregationService.KpMastery kp : kpAggs) {
                // 与学生端完全同源：MasteryAggregationService 统一聚合与计算
                sum += kp.mastery();
            }
            avgMastery = round3(sum / kpAggs.size());
        }
        return new TeacherStudentViews.StudentItem(userId, displayName, practiceCount,
                correctRate, avgCostSeconds, avgMastery, errorQidCount,
                // StudentItem 字段顺序是 planDone、planTotal；int[] 是 [total, done]，不要写反
                plan[1], plan[0],
                aggregate.getLastActiveAt() == null ? null : DATE_TIME.format(aggregate.getLastActiveAt()));
    }

    private List<TeacherStudentViews.ErrorItem> loadErrors(long userId,
                                                           Map<String, KnowledgePoint> kpById) {
        List<String> kpIds = new ArrayList<>(kpById.keySet());
        if (kpIds.isEmpty()) {
            return List.of();
        }
        List<StudentErrorRecord> records = learningRecords.latestErrors(userId, kpIds);
        List<TeacherStudentViews.ErrorItem> result = new ArrayList<>(records.size());
        for (StudentErrorRecord record : records) {
            KnowledgePoint kp = record.getKpId() == null ? null : kpById.get(record.getKpId());
            result.add(new TeacherStudentViews.ErrorItem(
                    record.getLogId(), record.getQId(), record.getKpId(),
                    kp == null ? null : kp.getName(), record.getStatus(), record.getErrorType(),
                    record.getOcrConfidence() == null ? null : record.getOcrConfidence().doubleValue(),
                    record.getCreatedAt() == null ? null : DATE_TIME.format(record.getCreatedAt())));
        }
        return result;
    }

    private List<TeacherStudentViews.KpMastery> buildKpMastery(
            List<MasteryAggregationService.KpMastery> kpAggs,
            Map<String, KnowledgePoint> kpById) {
        List<TeacherStudentViews.KpMastery> result = new ArrayList<>();
        for (MasteryAggregationService.KpMastery aggregate : kpAggs) {
            String kpId = aggregate.kpId();
            if (kpId == null || kpId.isBlank()) {
                continue;
            }
            KnowledgePoint kp = kpById.get(kpId);
            // 与学生端 /api/portraits/me 同一入口（MasteryAggregationService）
            result.add(new TeacherStudentViews.KpMastery(kpId,
                    kp == null ? null : kp.getName(),
                    round3(aggregate.mastery()), aggregate.events(), aggregate.errorCount()));
        }
        result.sort(Comparator.comparingDouble(TeacherStudentViews.KpMastery::mastery)
                .thenComparing(TeacherStudentViews.KpMastery::kpId));
        return result;
    }

    /** 姓名脱敏：单一事实源在 {@link NameMasker}（教师端列表与导出共用），此处保留委托供既有调用。 */
    static String mask(String name) {
        return NameMasker.mask(name);
    }

    private double round3(double value) {
        return Math.round(value * 1000.0) / 1000.0;
    }
}
