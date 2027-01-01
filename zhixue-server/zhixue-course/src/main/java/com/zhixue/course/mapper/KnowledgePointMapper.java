package com.zhixue.course.mapper;

import com.baomidou.mybatisplus.core.mapper.BaseMapper;
import com.zhixue.course.dto.KpMatchProfile;
import com.zhixue.course.entity.KnowledgePoint;
import org.apache.ibatis.annotations.Param;
import org.apache.ibatis.annotations.Select;

import java.util.List;

/**
 * 知识点 Mapper（MyBatis-Plus BaseMapper，CRUD 免写 SQL）。
 */
public interface KnowledgePointMapper extends BaseMapper<KnowledgePoint> {

    /** 映射只读课程内已启用的知识点，列顺序与 KpMatchProfile 构造参数一致。 */
    @Select("""
            SELECT kp_id AS kpId, name, chapter_id AS chapterId, concept_text AS conceptText, misconception
            FROM knowledge_point
            WHERE course_id = #{courseId} AND is_active = 1
            """)
    List<KpMatchProfile> selectMatchProfiles(@Param("courseId") Long courseId);

    /** 契约 KnowledgePoint.chapterName 来源：按章节 ID 取标题 */
    @Select("SELECT title FROM course_chapter WHERE chapter_id = #{chapterId} LIMIT 1")
    String selectChapterTitle(@Param("chapterId") Long chapterId);
}