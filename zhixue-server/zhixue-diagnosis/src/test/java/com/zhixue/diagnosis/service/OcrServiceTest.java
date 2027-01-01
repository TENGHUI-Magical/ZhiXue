package com.zhixue.diagnosis.service;

import com.baomidou.mybatisplus.core.MybatisConfiguration;
import com.baomidou.mybatisplus.core.conditions.AbstractWrapper;
import com.baomidou.mybatisplus.core.conditions.Wrapper;
import com.baomidou.mybatisplus.core.metadata.TableInfoHelper;
import com.zhixue.common.exception.BizException;
import com.zhixue.diagnosis.config.AiClientProperties;
import com.zhixue.diagnosis.config.AiWebClientConfig;
import com.zhixue.diagnosis.entity.OcrTask;
import com.zhixue.diagnosis.mapper.OcrTaskMapper;
import org.apache.ibatis.builder.MapperBuilderAssistant;
import org.junit.jupiter.api.BeforeAll;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.extension.ExtendWith;
import org.junit.jupiter.api.io.TempDir;
import org.mockito.ArgumentCaptor;
import org.mockito.Mock;
import org.mockito.junit.jupiter.MockitoExtension;
import org.springframework.mock.web.MockMultipartFile;
import tools.jackson.databind.ObjectMapper;

import java.io.IOException;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.nio.file.attribute.FileTime;
import java.time.Duration;
import java.time.Instant;
import java.time.LocalDateTime;
import java.time.ZoneId;
import java.util.List;
import java.util.TimeZone;

import static org.assertj.core.api.Assertions.assertThat;
import static org.assertj.core.api.Assertions.assertThatThrownBy;
import static org.mockito.ArgumentMatchers.any;
import static org.mockito.ArgumentMatchers.isNull;
import static org.mockito.Mockito.never;
import static org.mockito.Mockito.verify;
import static org.mockito.Mockito.when;

/**
 * OCR 状态机单测：回收器必须用条件更新，不能无条件覆盖并发完成的 SUCCESS。
 */
@ExtendWith(MockitoExtension.class)
class OcrServiceTest {

    @Mock
    private OcrTaskMapper ocrTaskMapper;

    private OcrService service;

    @BeforeAll
    static void initTableInfo() {
        TableInfoHelper.initTableInfo(new MapperBuilderAssistant(new MybatisConfiguration(), ""),
                OcrTask.class);
    }

    @BeforeEach
    void setUp() {
        var properties = new AiClientProperties("http://127.0.0.1:1", 1, "");
        service = new OcrService(ocrTaskMapper, new AiWebClientConfig(properties).aiWebClient(), new ObjectMapper());
        // @Value 在纯单测下不注入，maxImageBytes 会保持 0；显式设为 5MB 才能测到后续校验分支
        org.springframework.test.util.ReflectionTestUtils.setField(service, "maxImageBytes", 5_242_880L);
    }

    @Test
    void pollingExpiredTaskDoesNotWaitForTheNextSweepOrExtendTimeOnRunning() {
        org.springframework.test.util.ReflectionTestUtils.setField(service, "ocrTimeoutSeconds", 60L);
        for (String status : List.of("PENDING", "RUNNING")) {
            var stale = task(status, 61);
            var failed = task("FAILED", 61);
            when(ocrTaskMapper.selectById("poll")).thenReturn(stale, failed);
            when(ocrTaskMapper.update(isNull(), any())).thenReturn(1);
            assertThat(service.getTask("poll", 8L).status()).isEqualTo("FAILED");
        }
    }

    @Test
    void losingTimeoutUpdateRereadsTheCompletedTask() {
        org.springframework.test.util.ReflectionTestUtils.setField(service, "ocrTimeoutSeconds", 60L);
        var success = task("SUCCESS", 61);
        success.setResultJson("{\"stem\":\"已完成\"}");
        when(ocrTaskMapper.selectById("poll")).thenReturn(task("RUNNING", 61), success);
        when(ocrTaskMapper.update(isNull(), any())).thenReturn(0);
        var row = service.getTask("poll", 8L);
        assertThat(row.status()).isEqualTo("SUCCESS");
        assertThat(row.ocrText()).isEqualTo("已完成");
    }

    @Test
    void recentOrTerminalTasksRequireNoTimeoutWrites() {
        org.springframework.test.util.ReflectionTestUtils.setField(service, "ocrTimeoutSeconds", 60L);
        for (String status : List.of("PENDING", "RUNNING", "SUCCESS", "FAILED")) {
            when(ocrTaskMapper.selectById("poll")).thenReturn(task(status, status.endsWith("ING") ? 10 : 61));
            assertThat(service.getTask("poll", 8L).status()).isEqualTo(status);
        }
        verify(ocrTaskMapper, never()).update(isNull(), any());
    }

    private static OcrTask task(String status, int ageSeconds) {
        var task = new OcrTask();
        task.setTaskId("poll");
        task.setUserId(8L);
        task.setStatus(status);
        task.setUpdatedAt(LocalDateTime.now(ZoneId.of("Asia/Shanghai")));
        task.setCreatedAt(task.getUpdatedAt().minusSeconds(ageSeconds));
        return task;
    }

    @Test
    void reclaimUsesConditionalUpdateInsteadOfOverwritingById() {
        OcrTask stale = new OcrTask();
        stale.setTaskId("T1");
        stale.setStatus("PENDING");
        stale.setUpdatedAt(LocalDateTime.now().minusMinutes(5));
        when(ocrTaskMapper.selectList(any())).thenReturn(List.of(stale));
        when(ocrTaskMapper.update(isNull(), any())).thenReturn(1);

        service.reclaimStaleTasks();

        @SuppressWarnings("unchecked")
        ArgumentCaptor<Wrapper<OcrTask>> wrapper = ArgumentCaptor.forClass(Wrapper.class);
        verify(ocrTaskMapper).update(isNull(), wrapper.capture());
        String sql = wrapper.getValue().getSqlSegment();
        assertThat(sql).contains("status");
        assertThat(sql).contains("task_id");
        verify(ocrTaskMapper, never()).updateById(any(OcrTask.class));
    }

    /**
     * 回收 deadline 按上海时区计算：把 JVM 默认时区拨到 UTC 后，查询用的 created_at 上界
     * 仍应与上海当前时间同窗。把 {@code now(ZONE)} 回退成裸 {@code now()} 即红（差 8 小时）。
     */
    @Test
    void reclaimDeadlineUsesShanghaiZoneRegardlessOfJvmDefault() {
        when(ocrTaskMapper.selectList(any())).thenReturn(List.of());

        LocalDateTime shanghaiNow;
        TimeZone original = TimeZone.getDefault();
        try {
            TimeZone.setDefault(TimeZone.getTimeZone("UTC"));
            shanghaiNow = LocalDateTime.now(ZoneId.of("Asia/Shanghai"));
            service.reclaimStaleTasks();
        } finally {
            TimeZone.setDefault(original);
        }

        @SuppressWarnings("unchecked")
        ArgumentCaptor<Wrapper<OcrTask>> captor = ArgumentCaptor.forClass(Wrapper.class);
        verify(ocrTaskMapper).selectList(captor.capture());
        AbstractWrapper<?, ?, ?> wrapper = (AbstractWrapper<?, ?, ?>) captor.getValue();
        // LambdaQueryWrapper 的参数在生成 SQL 片段时才写入 paramNameValuePairs
        assertThat(wrapper.getSqlSegment()).contains("created_at").doesNotContain("updated_at");
        LocalDateTime deadline = wrapper.getParamNameValuePairs().values().stream()
                .filter(LocalDateTime.class::isInstance)
                .map(LocalDateTime.class::cast)
                .findFirst().orElseThrow();
        assertThat(Duration.between(shanghaiNow, deadline).abs().getSeconds()).isLessThan(5);
    }

    /**
     * 上传白名单不能被 Content-Type 绕过：.txt 只要把 part 的 Content-Type 伪造成 image/jpeg，
     * 旧实现会因“扩展名非法 → 回落到 Content-Type 推断 jpg”而放行任意字节。
     */
    @Test
    void propertyRacingUploadsKeepOnlyWinningTaskAndNeverLeaveAnImage(@TempDir Path root) throws IOException {
        org.springframework.test.util.ReflectionTestUtils.setField(service, "saveDir", root.toString());
        var winner = new OcrTask();
        winner.setTaskId("first");
        when(ocrTaskMapper.insert(any(OcrTask.class)))
                .thenThrow(new org.springframework.dao.DuplicateKeyException("token"));
        for (String ext : java.util.List.of("png", "jpg", "jpeg")) {
            for (int n : new int[]{1, 100, 1024}) {
                when(ocrTaskMapper.selectOne(any())).thenReturn(null, winner);
                var image = new MockMultipartFile("file", "a." + ext, "image/" + ext, new byte[n]);
                assertThat(service.submit(image, ext + n, 8L)).isEqualTo("first");
                try (var files = java.nio.file.Files.walk(root)) {
                    assertThat(files.filter(java.nio.file.Files::isRegularFile).toList()).isEmpty();
                }
            }
        }
    }

    @Test
    void propertyOnlyOwnerCanPollEveryOcrStateAndRawTextWinsOverStem() {
        var task = new OcrTask();
        task.setTaskId("id");
        task.setUserId(8L);
        when(ocrTaskMapper.selectById("id")).thenReturn(task);
        for (String state : java.util.List.of("PENDING", "RUNNING", "SUCCESS", "FAILED")) {
            task.setStatus(state);
            for (long other : new long[]{0, 7, 9, 9012}) {
                assertThatThrownBy(() -> service.getTask("id", other)).isInstanceOf(BizException.class);
            }
            task.setResultJson("{\"rawText\":\"完整原文\",\"stem\":\"题干\"}");
            assertThat(service.getTask("id", 8L).ocrText()).isEqualTo("完整原文");
            task.setResultJson("{\"stem\":\"题干\"}");
            assertThat(service.getTask("id", 8L).ocrText()).isEqualTo("题干");
        }
    }

    @Test
    void propertyLimitsAndInvalidTypesRejectBeforeStorage() {
        for (int bytes : new int[]{32, 512, 1024 * 1024, 2 * 1024 * 1024}) {
            org.springframework.test.util.ReflectionTestUtils.setField(service, "maxImageBytes", (long) bytes);
            String label = bytes < 1024 * 1024 ? bytes + " 字节" : bytes / 1024 / 1024 + "MB";
            for (String ext : java.util.List.of("jpg", "JPG", "png", "jpeg")) {
                var image = new MockMultipartFile("file", "a." + ext, "image/jpeg", new byte[bytes+1]);
                assertThatThrownBy(() -> service.submit(image, "token", 8L))
                        .isInstanceOf(BizException.class).hasMessageContaining(label);
            }
        }
        for (String ext : java.util.List.of("txt", "pdf", "jpg.exe", "gif")) {
            var image = new MockMultipartFile("file", "a." + ext, "image/jpeg", new byte[]{1});
            assertThatThrownBy(() -> service.submit(image, "token", 8L)).isInstanceOf(BizException.class);
        }
        org.mockito.Mockito.verifyNoInteractions(ocrTaskMapper);
    }

    @Test
    void disguisedNonImageFileIsRejectedEvenWithImageContentType() {
        MockMultipartFile txt = new MockMultipartFile("file", "note.txt", "image/jpeg",
                "hello".getBytes(StandardCharsets.UTF_8));

        assertThatThrownBy(() -> service.submit(txt, "ct-txt-1", 9001L))
                .isInstanceOf(BizException.class)
                .hasMessageContaining("JPG");
    }

    /** 大小限制文案必须跟随配置：把上限改为 1MB 后仍提示 5MB 会误导运维与用户。 */
    @Test
    void oversizeMessageFollowsConfiguredLimit() {
        org.springframework.test.util.ReflectionTestUtils.setField(
                service, "maxImageBytes", 1024 * 1024L);
        MockMultipartFile big = new MockMultipartFile("file", "big.jpg", "image/jpeg",
                new byte[1024 * 1024 + 1]);

        assertThatThrownBy(() -> service.submit(big, "ct-big", 9001L))
                .isInstanceOf(BizException.class)
                .hasMessageContaining("1MB");
    }

    /** 契约 §4 周清理：只删过期文件，保留新文件；腾空的子目录一并移除，根目录保留。 */
    @Test
    void purgeExpiredImagesDeletesOnlyStaleFilesAndEmptyDirs(@TempDir Path root) throws IOException {
        Instant cutoff = Instant.now();
        Path staleDir = root.resolve("1").resolve("202501");
        Path freshDir = root.resolve("2").resolve("202602");
        Files.createDirectories(staleDir);
        Files.createDirectories(freshDir);
        Path staleImage = staleDir.resolve("old.jpg");
        Files.writeString(staleImage, "x");
        Files.setLastModifiedTime(staleImage, FileTime.from(cutoff.minusSeconds(3600)));
        Path freshImage = freshDir.resolve("new.jpg");
        Files.writeString(freshImage, "y");
        Files.setLastModifiedTime(freshImage, FileTime.from(cutoff.plusSeconds(3600)));

        int deleted = OcrService.purgeExpiredImages(root, cutoff);

        assertThat(deleted).isEqualTo(1);
        assertThat(staleImage).doesNotExist();
        assertThat(staleDir).doesNotExist();
        assertThat(freshImage).exists();
        assertThat(freshDir).exists();
        assertThat(root).exists();
    }
}
