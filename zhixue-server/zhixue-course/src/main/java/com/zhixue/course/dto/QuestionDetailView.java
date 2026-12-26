package com.zhixue.course.dto;

import io.swagger.v3.oas.annotations.media.Schema;

import java.util.List;

/**
 * 题目详情视图（契约 openapi QuestionDetail）。
 * 明确不包含 answerText/analysisText：学生先独立作答，再调用答案接口。
 */
public record QuestionDetailView(String qId, Long courseId, String kpId, String kpName,
                                 @Schema(
                                         allowableValues = {"单选", "多选", "判断", "填空", "简答", "综合", "编程"},
                                         description = "规范题型枚举；“判断题”仅为既有数据兼容别名，不纳入题库导入与接口枚举")
                                 String questionType, String questionText,
                                 List<QuestionOption> options, Integer difficulty) {

    public record QuestionOption(String key, String text) {
    }
}
