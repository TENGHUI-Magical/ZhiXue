// 课程 / 章节 / 知识图谱 / 知识点详情（契约 course 组）。
import type { components } from "./types.generated";
import { api } from "./request";

type Schema = components["schemas"];

export type DimensionDef = Schema["DimensionDef"];

export interface Course {
  courseId?: number;
  courseName?: string;
  textbook?: string | null;
  description?: string | null;
  dimensionConfig?: DimensionDef[];
}

export type KnowledgeGraph = Schema["KnowledgeGraph"];
export type GraphNode = NonNullable<KnowledgeGraph["nodes"]>[number];
export type GraphEdge = NonNullable<KnowledgeGraph["edges"]>[number];
export type Chapter = Schema["Chapter"];

export interface KnowledgePointDetail {
  kpId?: string;
  courseId?: number;
  chapterId?: number;
  chapterName?: string | null;
  name?: string;
  conceptText?: string | null;
  misconception?: string | null;
  textbookPage?: string | null;
  trialHint?: string | null;
  sortNo?: number;
  dimensionKey?: string | null;
}

/** 按知识点列题的简要视图；不含答案与解析 */
export type QuestionBrief = Schema["QuestionBrief"];

export const listCourses = () => api.get<Course[]>("/api/courses");

export const getKnowledgeGraph = (courseId: number) =>
  api.get<KnowledgeGraph>(`/api/courses/${courseId}/knowledge-graph`);

export const listChapters = (courseId: number) =>
  api.get<Chapter[]>(`/api/courses/${courseId}/chapters`);

export const getKnowledgePoint = (kpId: string) =>
  api.get<KnowledgePointDetail>(`/api/course/kp/${encodeURIComponent(kpId)}`);

export const listQuestionsByKp = (kpId: string, limit = 20) =>
  api.get<QuestionBrief[]>(
    `/api/questions?kpId=${encodeURIComponent(kpId)}&limit=${Math.max(1, Math.min(limit, 50))}`
  );
