package com.zhixue.course.dto;

/** 课程模块提供的映射投影。章节只限定候选，概念和误区分别进入配置指定的打分通道。 */
public record KpMatchProfile(String kpId, String name, Long chapterId,
                             String conceptText, String misconception) {
}
