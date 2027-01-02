package com.zhixue.diagnosis.dto;

/**
 * 课程维度按错因类型聚合的计数（班级画像 errorDist）。
 * 仅统计标注了知识点且作答错误的记录，与掌握度事件口径一致。
 */
public record ErrorTypeAgg(String errorType, Integer cnt) {
}
