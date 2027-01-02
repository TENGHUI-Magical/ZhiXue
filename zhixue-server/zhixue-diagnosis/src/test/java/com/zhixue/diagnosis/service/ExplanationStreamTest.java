package com.zhixue.diagnosis.service;

import com.zhixue.course.entity.KnowledgePoint;
import org.junit.jupiter.api.Test;
import org.mockito.ArgumentCaptor;
import org.springframework.http.codec.ServerSentEvent;
import org.springframework.web.servlet.mvc.method.annotation.SseEmitter;
import reactor.core.publisher.Flux;
import reactor.core.publisher.FluxSink;
import tools.jackson.databind.ObjectMapper;

import java.io.IOException;
import java.util.List;
import java.util.concurrent.CopyOnWriteArrayList;
import java.util.concurrent.CountDownLatch;
import java.util.concurrent.Executors;
import java.util.concurrent.ScheduledThreadPoolExecutor;
import java.util.concurrent.TimeUnit;
import java.util.function.Consumer;

import static org.assertj.core.api.Assertions.assertThat;
import static org.junit.jupiter.api.Assertions.fail;
import static org.mockito.Mockito.*;

class ExplanationStreamTest {
    private final List<ExplanationStream.Result> logs = new CopyOnWriteArrayList<>();
    private final CountDownLatch cancelled = new CountDownLatch(1);
    private FluxSink<ServerSentEvent<String>> upstream;
    private String fallback;
    private ExplanationEvents events;

    private SseEmitter start(ScheduledThreadPoolExecutor timer) {
        timer.setRemoveOnCancelPolicy(true);
        events = spy(new ExplanationEvents(new ObjectMapper(), 10000, "test", "trace"));
        var relay = new ExplanationStream(events, new KnowledgePoint(), Runnable::run,
                () -> fallback == null ? fail("断连或拦截不能补学习卡") : fallback, result -> fail("不完整的讲解不能缓存"), logs::add);
        relay.start(Flux.create(sink -> upstream = sink.onCancel(cancelled::countDown)), timer);
        return events.emitter;
    }

    private void send(String event, String data) {
        upstream.next(ServerSentEvent.builder(data).event(event).build());
    }

    @SuppressWarnings("unchecked")
    private void disconnect(SseEmitter emitter) {
        ArgumentCaptor<Consumer<Throwable>> error = ArgumentCaptor.forClass(Consumer.class);
        var complete = ArgumentCaptor.forClass(Runnable.class);
        verify(emitter).onError(error.capture());
        verify(emitter).onCompletion(complete.capture());
        error.getValue().accept(new IOException("客户端断开"));
        complete.getValue().run();
    }

    @Test
    void downstreamErrorAfterDoneIsStillInterrupted() throws Exception {
        try (var ignored = mockConstruction(SseEmitter.class); var timer = new ScheduledThreadPoolExecutor(1)) {
            var emitter = start(timer);
            send("chunk", "{\"content\":\"已发\"}");
            send("done", "{\"promptVersion\":\"v13\"}");
            disconnect(emitter);
            assertThat(logs).singleElement().satisfies(log -> assertThat(log.outcome().level()).isEqualTo("L2"));
            assertThat(cancelled.getCount()).isZero();
            assertThat(timer.getQueue()).isEmpty();
            verify(emitter, times(3)).send(any(SseEmitter.SseEventBuilder.class));
            verify(emitter, never()).complete();
        }
    }

    @Test
    void slowClientCannotDelayCancellation() throws Exception {
        var sending = new CountDownLatch(1);
        var release = new CountDownLatch(1);
        try (var ignored = mockConstruction(SseEmitter.class); var timer = new ScheduledThreadPoolExecutor(1);
             var pool = Executors.newFixedThreadPool(2)) {
            var emitter = start(timer);
            doAnswer(call -> {
                sending.countDown();
                release.await(5, TimeUnit.SECONDS);
                return null;
            }).when(emitter).send(any(SseEmitter.SseEventBuilder.class));
            var write = pool.submit(() -> send("chunk", "{\"content\":\"部分\"}"));
            try {
                assertThat(sending.await(2, TimeUnit.SECONDS)).isTrue();
                pool.submit(() -> disconnect(emitter)).get(2, TimeUnit.SECONDS);
                assertThat(cancelled.getCount()).isZero();
                assertThat(timer.getQueue()).isEmpty();
                assertThat(logs).singleElement().satisfies(log -> assertThat(log.content()).isEqualTo("部分"));
            } finally {
                release.countDown();
            }
            write.get();
        }
    }

    @Test
    void blockedStreamNeverEmitsFallbackEvenIfTransportFails() {
        try (var ignored = mockConstruction(SseEmitter.class); var timer = new ScheduledThreadPoolExecutor(1)) {
            var emitter = start(timer);
            send("chunk", "{\"content\":\"待拦截\"}");
            send("done", "{\"blocked\":true}");
            upstream.error(new IOException("上游中断"));
            assertThat(logs).singleElement().satisfies(log -> assertThat(log.blocked()).isTrue());
            assertThat(logs.getFirst().content()).isEmpty();
            verify(events).error(eq(60004), anyString(), eq(false));
            verify(events, never()).done(anyInt(), anyBoolean(), anyString(), any());
            verify(emitter, never()).completeWithError(any());
        }
    }

    @Test
    void explicitBlockClearsEarlierContentAndForwardsOriginalErrorOnce() {
        try (var ignored = mockConstruction(SseEmitter.class); var timer = new ScheduledThreadPoolExecutor(1)) {
            start(timer);
            String error = "{\"code\":60004,\"message\":\"已拦截\",\"retryable\":false}";
            send("chunk", "{\"content\":\"待拦截\"}");
            send("error", error);
            upstream.complete();
            assertThat(logs).singleElement().satisfies(log -> {
                assertThat(log.blocked()).isTrue();
                assertThat(log.content()).isEmpty();
            });
            verify(events).sendRaw("error", error);
            verify(events, never()).done(anyInt(), anyBoolean(), anyString(), any());
        }
    }

    @Test
    void emptyDoneFallsBackWithoutCaching() {
        try (var ignored = mockConstruction(SseEmitter.class); var timer = new ScheduledThreadPoolExecutor(1)) {
            fallback = "【学习卡】核对条件";
            start(timer);
            send("done", "{}");
            upstream.complete();
            assertThat(logs).singleElement().satisfies(log -> {
                assertThat(log.outcome().level()).isEqualTo("L3");
                assertThat(log.content()).isEqualTo(fallback);
            });
            verify(events).delta(fallback);
            verify(events).done(eq(0), eq(false), eq(fallback), any());
        }
    }
}
