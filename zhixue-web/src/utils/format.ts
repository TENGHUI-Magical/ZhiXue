/** 跨页共用展示格式化（F1）：百分比 / 日期工具 / 做题时长，统一行为与空值口径。 */

export function pct(value?: number | null) {
  return typeof value === "number" ? `${Math.round(value * 100)}%` : "—";
}

export function pad(value: number) {
  return String(value).padStart(2, "0");
}

export function formatDate(date: Date) {
  return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())}`;
}

/** 列表按服务端给出的当地时间展示到分钟，不触发浏览器的跨时区换算。 */
export function displayTime(value?: string | null, empty = "—") {
  if (!value) return empty;
  const timestamp = /^(\d{4}-\d{2}-\d{2})[T ](\d{2}:\d{2})/.exec(value);
  return timestamp ? timestamp[1] + " " + timestamp[2] : value;
}

export function addDays(date: Date, days: number) {
  const next = new Date(date);
  next.setDate(next.getDate() + days);
  return next;
}

export function mondayOf(date: Date) {
  const next = new Date(date);
  next.setDate(next.getDate() - ((next.getDay() + 6) % 7));
  return next;
}

/** 平均做题时长（秒）；与 TeacherClass 原行为一致 */
export function duration(seconds?: number | null) {
  if (typeof seconds !== "number" || seconds <= 0) return "—";
  if (seconds < 60) return `${seconds} 秒`;
  if (seconds < 3600) return `${Math.floor(seconds / 60)} 分`;
  return `${Math.floor(seconds / 3600)} 小时`;
}

/** 推荐接口允许缺少层级。找题页没有难度时不显示标签。 */
export function layerLabel(layer?: string | null, fallback = "推荐") {
  if (layer === "CONSOLIDATE") return "同点巩固";
  if (layer === "VARIANT") return "变式迁移";
  if (layer === "ADVANCE") return "进阶挑战";
  return layer || fallback;
}
