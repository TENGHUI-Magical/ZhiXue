// 题目详情 / 参考答案（契约 V2.1.0）：先做题，再显式查看答案。
import type { components } from "./types.generated";
import { api } from "./request";

type QuestionType = components["schemas"]["QuestionType"];

export interface QuestionOption {
  key: string;
  text: string;
}

export interface QuestionDetail {
  qId?: string;
  courseId?: number;
  kpId?: string;
  kpName?: string | null;
  questionType?: QuestionType;
  questionText?: string;
  options?: QuestionOption[];
  difficulty?: number;
}

export interface QuestionAnswer {
  qId?: string;
  answerText?: string | null;
  analysisText?: string | null;
}

export const getQuestionDetail = (qId: string) =>
  api.get<QuestionDetail>(`/api/questions/${encodeURIComponent(qId)}`);

export const getQuestionAnswer = (qId: string) =>
  api.get<QuestionAnswer>(`/api/questions/${encodeURIComponent(qId)}/answer`);
