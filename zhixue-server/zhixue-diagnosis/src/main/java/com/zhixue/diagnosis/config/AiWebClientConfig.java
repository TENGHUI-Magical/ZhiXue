package com.zhixue.diagnosis.config;

import io.netty.channel.ChannelOption;
import org.springframework.context.annotation.Bean;
import org.springframework.context.annotation.Configuration;
import org.springframework.http.client.reactive.ReactorClientHttpConnector;
import org.springframework.web.reactive.function.client.WebClient;
import reactor.netty.http.client.HttpClient;

import java.time.Duration;

/**
 * OCR、语义映射、流式讲解和健康检查共用连接设置与内部鉴权头。
 * 各自的任务截止时间、流中断处理和健康探测超时仍由调用方控制。
 */
@Configuration
public class AiWebClientConfig {

    private final AiClientProperties properties;

    public AiWebClientConfig(AiClientProperties properties) {
        this.properties = properties;
    }

    @Bean
    public WebClient aiWebClient() {
        HttpClient httpClient = HttpClient.create()
                .option(ChannelOption.CONNECT_TIMEOUT_MILLIS, 2000)
                .responseTimeout(Duration.ofSeconds(10))
                .keepAlive(true);

        return WebClient.builder()
                .baseUrl(properties.baseUrl())
                .clientConnector(new ReactorClientHttpConnector(httpClient))
                .defaultHeader("X-Internal-Token", properties.internalToken() == null ? "" : properties.internalToken())
                .build();
    }
}
