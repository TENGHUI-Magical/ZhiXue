package com.zhixue.diagnosis.dto;

import java.time.LocalDateTime;

/**
 * 按（用户, 知识点, 题目）聚合的复习信号；SQL GROUP BY 一次取回，不拉明细。
 * 到期复习选题用（05 §3.8）：lastWrongAt 非空的题优先重做（最近失败的最值得重测），
 * 其次 lastCorrectAt 非空的题（同题重测保留率），都没有时用未练过的题兜底。
 */
public record QuestionPracticeSignal(String kpId, String qId,
                                     LocalDateTime lastWrongAt, LocalDateTime lastCorrectAt) {
}
