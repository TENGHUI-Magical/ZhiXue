package com.zhixue.diagnosis.service;

import com.zhixue.course.service.CourseService;
import com.zhixue.course.service.KnowledgePointService;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.slf4j.MDC;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.boot.autoconfigure.condition.ConditionalOnProperty;
import org.springframework.boot.context.event.ApplicationReadyEvent;
import org.springframework.context.event.EventListener;
import org.springframework.stereotype.Component;

import java.util.UUID;
import java.util.concurrent.TimeUnit;

/** 首位学生提交前预编码课程画像。只读课程数据，不创建学生记录，也不改变请求超时。 */
@Component
@ConditionalOnProperty(name = "mapping.semantic.enabled", matchIfMissing = true)
class MappingWarmup {
    private static final Logger log = LoggerFactory.getLogger(MappingWarmup.class);
    private final CourseService courses;
    private final KnowledgePointService points;
    private final AiMappingRankClient ranker;
    private final boolean includeMisconception;

    MappingWarmup(CourseService courses, KnowledgePointService points, AiMappingRankClient ranker,
                  @Value("${mapping.misconception-in-corpus:true}") boolean includeMisconception) {
        this.courses = courses;
        this.points = points;
        this.ranker = ranker;
        this.includeMisconception = includeMisconception;
    }

    @EventListener(ApplicationReadyEvent.class)
    public void onReady() {
        Thread.ofVirtual().name("mapping-warmup").start(this::prepare);
    }

    void prepare() {
        long start = System.nanoTime();
        try (var ignored = MDC.putCloseable("traceId", "warm-" + UUID.randomUUID())) {
            var active = courses.listActive();
            // 内部服务只缓存一份画像，多课程时不猜测用户将选择哪一门。
            if (active.size() != 1) return;
            var profiles = points.listMatchProfiles(active.getFirst().courseId());
            if (profiles.isEmpty()) return;
            var scores = ranker.rank("课程知识点预热", profiles, includeMisconception);
            // 首批向量可能超过单次 HTTP 限时。让 AI 端完成缓存后只复查一次，学生请求不重试。
            if (scores.isEmpty()) {
                TimeUnit.SECONDS.sleep(3);
                scores = ranker.rank("课程知识点预热", profiles, includeMisconception);
            }
            log.info("BGE 课程画像预热 ready={} count={} elapsedMs={}", scores.isPresent(),
                    profiles.size(), TimeUnit.NANOSECONDS.toMillis(System.nanoTime() - start));
        } catch (InterruptedException interrupted) {
            Thread.currentThread().interrupt();
            log.info("BGE 课程画像预热中断");
        } catch (RuntimeException failure) {
            log.warn("BGE 预热未完成，首次匹配时重试 type={}", failure.getClass().getSimpleName());
        }
    }
}
