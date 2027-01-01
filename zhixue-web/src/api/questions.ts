// 题目详情 / 参考答案（契约 V2.1.0）：先做题，再显式查看答案。
import type { components } from "./types.generated";
import { api } from "./request";

type Schema = components["schemas"];

/** 页面需要完整的选项键与文字，保留这两项在前端的必填约束。 */
export type QuestionOption = Required<Schema["QuestionOption"]>;
export type QuestionDetail = Omit<Schema["QuestionDetail"], "options"> & { options?: QuestionOption[] };
export type QuestionAnswer = Schema["QuestionAnswer"];

export const getQuestionDetail = (qId: string) =>
  api.get<QuestionDetail>(`/api/questions/${encodeURIComponent(qId)}`);

export const getQuestionAnswer = (qId: string) =>
  api.get<QuestionAnswer>(`/api/questions/${encodeURIComponent(qId)}/answer`);
