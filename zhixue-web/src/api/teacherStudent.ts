// 教师查看学生学习记录（契约 C12）
import { type PageResult, api, downloadCsv } from "./request";
import type { components } from "./types.generated";
import { shanghaiDateStamp } from "./filenameDate";

export type TeacherStudentItem = components["schemas"]["TeacherStudentItem"];
export type TeacherStudentPage = PageResult<TeacherStudentItem>;
export type StudentPracticeItem = components["schemas"]["StudentPracticeItem"];
export type StudentErrorItem = components["schemas"]["StudentErrorItem"];
export type StudentKpMastery = components["schemas"]["StudentKpMastery"];

export interface StudentLearningRecord {
  summary: TeacherStudentItem;
  practices: PageResult<StudentPracticeItem>;
  errors: StudentErrorItem[];
  kpMastery: StudentKpMastery[];
}

export const listCourseStudents = (params: {
  courseId: number;
  page: number;
  size: number;
  sort: string;
}) => api.get<TeacherStudentPage>("/api/teacher/students", params);

export const getStudentLearningRecords = (
  userId: number,
  params: { courseId: number; from?: string; to?: string; page: number; size: number }
) => api.get<StudentLearningRecord>(`/api/teacher/students/${userId}/learning-records`, params);

/** 班级学情 CSV 导出（V2.2.8）：完整筛选结果而非当前分页 */
export const exportClassLearning = (courseId: number, sort: string) => {
  const date = shanghaiDateStamp();
  return downloadCsv(
    "/api/teacher/students/export",
    { courseId, sort },
    `class-learning-${courseId}-${date}.csv`
  );
};
