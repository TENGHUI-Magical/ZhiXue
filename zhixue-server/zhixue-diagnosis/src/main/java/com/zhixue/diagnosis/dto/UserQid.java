package com.zhixue.diagnosis.dto;

/** 学生练过的题目投影（user_id + q_id），用于批量判断“错题是否已由练习计入”。 */
public record UserQid(Long userId, String qId) {
}
