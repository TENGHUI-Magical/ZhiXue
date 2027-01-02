/**
 * 契约一致性编译期检查（EN-01）。
 *
 * 背景：`npm run gen:types` 生成的 `types.generated.ts` 如果没人引用，
 * openapi.yaml 这个「唯一事实源」在编译期等于失效——前端手写类型怎么漂移都不会被发现。
 * 这个文件不产生任何运行时代码，只把「前端实际用的端点 / 字段」钉在契约类型上：
 * - 端点写错、契约删了某个 path → `satisfies` 直接编译失败；
 * - 手写 interface 多出契约里没有的字段 → 报错信息里会列出那个字段名。
 *
 * 修改契约后：`npm run gen:types` → `vue-tsc --noEmit`，两步都过才算对齐。
 */
import type { components, paths } from "./types.generated";
import type { PracticeSubmitPayload, PracticeSubmitResult, Recommendation } from "./diagnosis";
import type { Portrait } from "./portrait";
import type { ReviewItem } from "./review";
import type { ErrorRecordItem } from "./errorBook";
import type { QuestionDetail } from "./questions";
import type { QuestionBrief } from "./course";
import type { StudyPlan } from "./plan";

type Schema<K extends keyof components["schemas"]> = components["schemas"][K];
type ApiPath = keyof paths;
type DataOf<K extends keyof components["schemas"]> =
  Schema<K> extends { data?: infer D } ? NonNullable<D> : never;

/** 多余字段会以具体字段名报错。读接口可以按页面需要保留可选字段。 */
type Matches<Manual, Contract> =
  Exclude<keyof Manual, keyof Contract> extends never ? true : Exclude<keyof Manual, keyof Contract>;
type AssertAll<Checks extends Record<keyof Checks, true>> = Checks;

/**
 * 前端实际调用的静态端点（参数化端点见下方单独断言）。
 * 这里的每一项都必须能在 openapi.yaml 的 paths 里找到同名 key。
 */
const STATIC_ENDPOINTS = [
  "/api/auth/login",
  "/api/auth/logout",
  "/api/auth/me",
  "/api/courses",
  "/api/questions",
  "/api/error/upload",
  "/api/error/records",
  "/api/diagnosis/map",
  "/api/diagnosis/explain",
  "/api/recommendations",
  "/api/practices",
  "/api/practices/start",
  "/api/portraits/me",
  "/api/plans",
  "/api/plans/due-reviews",
  "/api/plans/generate",
  "/api/teacher/reviews",
  "/api/teacher/reviews/export",
  "/api/teacher/students",
  "/api/teacher/students/export",
  "/api/system/health"
] satisfies ApiPath[];

/** 参数化端点单独钉住，避免把 `{id}` 写成 `:id` 也能通过 */
const TEMPLATE_ENDPOINTS = [
  "/api/courses/{courseId}/chapters",
  "/api/courses/{courseId}/knowledge-graph",
  "/api/course/kp/{kpId}",
  "/api/questions/{qId}",
  "/api/questions/{qId}/answer",
  "/api/error/tasks/{taskId}",
  "/api/error/records/{logId}",
  "/api/error/records/{logId}/confirm",
  "/api/diagnosis/explain/{explainId}",
  "/api/portraits/class/{courseId}",
  "/api/plans/{planId}/checkin",
  "/api/teacher/reviews/{logPk}",
  "/api/teacher/students/{userId}/learning-records"
] satisfies ApiPath[];

/** 编译期校验，避免误拼的作答字段在提交后丢失。 */
export type ContractFieldCheck = AssertAll<{
  PracticeSubmitPayload: Matches<PracticeSubmitPayload, Schema<"PracticeCreate">>;
  PracticeSubmitResult: Matches<PracticeSubmitResult, DataOf<"PracticeResponse">>;
  Recommendation: Matches<Recommendation, Schema<"Recommendation">>;
  Portrait: Matches<Portrait, Schema<"Portrait">>;
  ReviewItem: Matches<ReviewItem, Schema<"ReviewItem">>;
  ErrorRecordItem: Matches<ErrorRecordItem, Schema<"ErrorRecord">>;
  QuestionBrief: Matches<QuestionBrief, Schema<"QuestionBrief">>;
  QuestionDetail: Matches<QuestionDetail, Schema<"QuestionDetail">>;
  StudyPlan: Matches<StudyPlan, Schema<"Plan">>;
}>;

// 仅用于让 `satisfies` 断言参与编译；运行时不读取
export const CONTRACT_ENDPOINT_COUNT =
  STATIC_ENDPOINTS.length + TEMPLATE_ENDPOINTS.length;
