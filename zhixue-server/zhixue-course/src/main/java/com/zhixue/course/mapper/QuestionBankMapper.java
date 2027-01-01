package com.zhixue.course.mapper;

import com.baomidou.mybatisplus.core.conditions.Wrapper;
import com.baomidou.mybatisplus.core.mapper.BaseMapper;
import com.zhixue.course.entity.QuestionBank;
import org.apache.ibatis.annotations.Param;
import org.apache.ibatis.annotations.Select;

import java.util.List;

/**
 * 题库 Mapper（MyBatis-Plus BaseMapper）。
 */
public interface QuestionBankMapper extends BaseMapper<QuestionBank> {

    /**
     * 主知识点 + question_kp 多对多关联的并集查询（05 §3.1 变式/拓展池）。
     * 参数一律 #{} 绑定，禁止拼接（安全约束）。
     */
    @Select("SELECT qb.* FROM question_bank qb "
            + "LEFT JOIN question_kp qk ON qk.q_id = qb.q_id "
            + "WHERE qb.course_id = #{courseId} AND qb.is_active = 1 "
            + "AND (qb.primary_kp_id = #{kpId} OR qk.kp_id = #{kpId}) "
            + "GROUP BY qb.q_id "
            + "ORDER BY qb.difficulty ASC, qb.q_id ASC")
    List<QuestionBank> selectByKpIncludeSecondary(@Param("courseId") Long courseId,
                                                  @Param("kpId") String kpId);

    /**
     * 批量版主知识点 + question_kp 关联并集查询（推荐先修/后继池，避免逐 kp N+1）。
     * 先修边和历史题目不随停用删除。题目的主点和实际用于匹配的关联点都必须启用。
     * kpIds 由先修/后继集合传入，有界，IN 参数逐个 #{} 绑定。
     */
    @Select("""
            <script>
            SELECT qb.* FROM question_bank qb
            JOIN knowledge_point main_kp ON main_kp.kp_id = qb.primary_kp_id
              AND main_kp.course_id = qb.course_id AND main_kp.is_active = 1
            LEFT JOIN question_kp qk ON qk.q_id = qb.q_id
            LEFT JOIN knowledge_point linked ON linked.kp_id = qk.kp_id
              AND linked.course_id = qb.course_id AND linked.is_active = 1
            WHERE qb.course_id = #{courseId} AND qb.is_active = 1
              AND (qb.primary_kp_id IN
                   <foreach collection="kpIds" item="kp" open="(" separator="," close=")">#{kp}</foreach>
                   OR linked.kp_id IN
                   <foreach collection="kpIds" item="kp" open="(" separator="," close=")">#{kp}</foreach>)
            GROUP BY qb.q_id
            ORDER BY qb.difficulty ASC, qb.q_id ASC
            </script>
            """)
    List<QuestionBank> selectByKpIdsIncludeSecondary(@Param("courseId") Long courseId,
                                                    @Param("kpIds") List<String> kpIds);

    /**
     * 按 wrapper 过滤并限制条数；LIMIT 参数绑定，替代 `.last("LIMIT ...")` 字符串拼接。
     * `${ew.customSqlSegment}` 为 MyBatis-Plus 生成的 WHERE/ORDER BY 片段，不含 last()。
     */
    @Select("SELECT * FROM question_bank ${ew.customSqlSegment} LIMIT #{limit}")
    List<QuestionBank> selectByWrapperLimit(@Param("ew") Wrapper<QuestionBank> wrapper,
                                            @Param("limit") int limit);
}
