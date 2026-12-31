package com.zhixue.diagnosis.dto;

import io.swagger.v3.oas.annotations.media.Schema;

import java.util.List;

/**
 * 映射结果（契约 MapResult）。
 *
 * @param decision   AUTO（自动接受）/ CONFIRM（人工确认）/ FAILED（无匹配）
 * @param top1       列表首项，空列表时为 null。低分 FAILED 也可能有候选，是否预选只看 decision
 * @param candidates 按匹配结果排列，保留供学生手动核对的低分项
 * @param degraded   请求启用语义匹配但实际退回词法通道时为真
 */
public record MapResult(@Schema(allowableValues = {"AUTO", "CONFIRM", "FAILED"}) String decision,
                        MapCandidate top1, List<MapCandidate> candidates,
                        boolean degraded) {
}
