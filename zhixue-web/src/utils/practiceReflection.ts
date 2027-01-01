import type { ErrorRecordItem } from "../api/errorBook";

export const ERROR_TYPE_OPTIONS = [
  { value: "CONCEPT_CONFUSION", label: "概念混淆" },
  { value: "METHOD_MISSING", label: "方法缺失" },
  { value: "STEP_OMISSION", label: "步骤遗漏" },
  { value: "CALCULATION_ERROR", label: "计算错误" },
  { value: "BOUNDARY_ERROR", label: "边界条件" },
  { value: "UNCLASSIFIED", label: "暂不确定（未归类）" }
];

export function reflectionExample(question: string) {
  if (/闭包|\([A-Z]+\)[+⁺]/.test(question.normalize("NFKC"))) {
    return "每步一行，如 X0={A}、由 A→B 得 X1={A,B}、最终闭包={A,B,C}";
  }
  if (/SELECT|WHERE|SQL|筛选|查询/i.test(question)) {
    return "如 WHERE score>=60 AND age<30";
  }
  return "每步一行，如 n=3*8，再写 n+5=29";
}

interface Evidence {
  steps: string;
  answer: string;
  standard: string;
  type: string;
  question?: string;
}

type Hint = { type: string | null; reason: string };

// 按实际书写顺序核对，等式只接受能确定为整数的两个操作数。取整、歧义和自然语言描述留给学生。
function workLines(text: string, closure = false) {
  // 依赖中的箭头和集合中的逗号属于表达式，不能拆成单独的步骤。
  const split = closure ? /[\n;。]/ : /[\n;。]|,(?!\d{3}\b)|然后|接着|再算|最后算|→/;
  const lines: string[] = [], numbers: number[] = [];
  let previous = 0;
  for (const part of text.normalize("NFKC").split(split)) {
    const raw = part.trim();
    const prefix = /^(?:第\s*([一二三四五六七八九十]|\d{1,4})\s*步|步骤\s*(\d{1,4}))\s*[:、]?\s*/.exec(raw);
    const line = raw.slice(prefix?.[0].length ?? 0).replace(/^(?:先算|计算|先|再)\s*[:、]?\s*/, "");
    if (!line) continue;
    const label = prefix?.[1] ?? prefix?.[2];
    const step = label ? Number(label) || "〇一二三四五六七八九十".indexOf(label) : previous + 1;
    // 编号跳跃仍沿用原号。逆序或重复时，无法确定先后。
    if (step <= previous) return null;
    numbers.push(step);
    previous = step;
    lines.push(line);
  }
  return { lines, numbers };
}

// 每层限一个二元运算，最多一层括号。只传递能精确复算的整数，拒绝隐含优先级和取整。
const atom = String.raw`(?:-?\d{1,6}|[a-z_]\w*)`;
const operator = String.raw`[+\-*/]`;
const term = atom + "|\\(\\s*" + atom + "\\s*" + operator + "\\s*" + atom + "\\s*\\)";
const binary = new RegExp("^(" + term + ")\\s*(" + operator + ")\\s*(" + term + ")$", "i");

function evaluate(expr: string, known: Map<string, number>): number | undefined {
  if (/^-?\d{1,6}$/.test(expr)) return Number(expr);
  if (known.has(expr)) return known.get(expr);
  if (expr.startsWith("(") && expr.endsWith(")") && expr.indexOf(")") === expr.length - 1) {
    expr = expr.slice(1, -1).trim();
  }
  const pair = binary.exec(expr);
  if (!pair) return;
  const a = evaluate(pair[1], known);
  const b = evaluate(pair[3], known);
  if (a == null || b == null) return;
  const op = pair[2];
  const value = op === "+" ? a + b : op === "-" ? a - b : op === "*" ? a * b : a / b;
  if (Number.isSafeInteger(value)) return value;
}

function arithmetic(work: string[], numbers: number[]) {
  const errors = new Map<string, { index: number; reason: string }>();
  const known = new Map<string, number>();
  for (const [i, line] of work.entries()) {
    const assignment = /^([a-z_]\w*)\s*=\s*(.*)$/i.exec(line);
    const rhs = assignment ? assignment[2] : line;
    const parts = rhs.replace(/×/g, "*").replace(/÷/g, "/").split("=").map(s => s.trim());
    const expr = parts[0];
    if (!assignment && parts.length < 2) continue;
    const expected = evaluate(expr, known);
    // 逐个核对“变量表达式 = 代入式 = 结果”，不把中途写错的数传给下一行。
    const values = parts.slice(1).map(part => /^-?\d{1,12}$/.test(part) ? Number(part) : evaluate(part, known));
    // 代入值计入键，避免两次不同赋值下的同一算式互相覆盖。
    const key = (assignment?.[1] ?? "") + ":" + expr.replace(/[a-z_]\w*/gi, name =>
      String(known.get(name) ?? name)).replace(/\s/g, "");
    if (assignment) known.delete(assignment[1]);
    if (expected == null) continue;
    const mismatch = values.findIndex(v => v !== expected);
    if (mismatch >= 0 && values[mismatch] == null) continue;
    if (mismatch < 0) {
      if (assignment) known.set(assignment[1], expected);
      if (values.length) errors.delete(key);
      continue;
    }
    if (!/[+*/]|.-/.test(expr) || errors.has(key)) continue;
    const where = mismatch < values.length - 1 ? "代入后得到 " + parts[mismatch + 1] : "写的是 " + values[mismatch];
    errors.set(key, { index: i, reason: "第 " + numbers[i] + " 步" + where +
      "，应得 " + expected + "。请检查后续代入。" });
  }
  return errors.values().next().value;
}

const inclusiveLimit = (word: string) => word.startsWith("不") || word === "至少" || word === "至多";
const lowerLimit = (word: string) => /^(至少|不低于|不小于|不少于|大于|超过)$/.test(word);

// 只核对能按字段一一对齐的合取式。先完整验证，再按学生书写顺序提示第一处端点差异。
function combinedBoundary(stem: string, limits: RegExpMatchArray[], work: string[]): Hint | null {
  if (/或|否定|不能|反向|之外|以外|除了|\bOR\b/i.test(stem)) return null;
  for (let i = 1; i < limits.length; i++) {
    const between = stem.slice((limits[i - 1].index ?? 0) + limits[i - 1][0].length, limits[i].index);
    if (!/且|\bAND\b/i.test(between)) return null;
  }
  const expected = new Map<string, {word: string; value: string}>();
  for (const limit of limits) {
    const name = stem.slice(0, limit.index).match(/\b([a-z_]\w*)\s*(?:的值|应|须|需|为)?\s*$/i)?.[1].toLowerCase();
    if (!name || expected.has(name)) return null;
    expected.set(name, { word: limit[1], value: limit[2] });
  }
  const clauses = work.join(" ").replace(/^WHERE\s+/i, "").split(/\s+AND\s+/i);
  if (clauses.length !== expected.size) return null;
  let hint: Hint | null = null;
  for (const [i, clause] of clauses.entries()) {
    const m = /^([a-z_]\w*)\s*([<>]=?)\s*(\d+)$/i.exec(clause);
    if (!m) return null;
    const key = m[1].toLowerCase();
    const limit = expected.get(key);
    if (!limit || m[3] !== limit.value || (m[2][0] === ">") !== lowerLimit(limit.word)) return null;
    expected.delete(key);
    const inclusive = inclusiveLimit(limit.word);
    if (!hint && m[2].endsWith("=") !== inclusive) {
      hint = { type: "BOUNDARY_ERROR", reason: "第 " + (i + 1) + " 个条件写的是 " + clause +
        "。题目要求“" + limit.word + limit.value + "”，" + (inclusive ? "应包含" : "应排除") +
        "等于 " + limit.value + "。请核对等号。" };
    }
  }
  return hint;
}

function boundary(question: string, work: string[]): Hint | null {
  // 只判断方向一致、端点相同且相差一个等号的条件。
  const stem = question.normalize("NFKC").split(/[?？]/,1)[0];
  if (/不是|并非|不满足|不符合|不要求|错误|不正确|不包含|不属于|排除|反例|[.]\d|\d,\d{3}|%/.test(stem)) return null;
  const limits = [...stem.matchAll(/(至少|不低于|不小于|不少于|至多|不超过|不高于|不大于|不多于|大于|小于|超过|低于)\s*(\d{1,9})(?![\d.万千百])/g)];
  if (limits.length > 1) return combinedBoundary(stem, limits, work);
  // 题干写了字段名时，只比较同名条件。不同字段可能恰好有相同的阈值。
  const fields = Array.from(stem.matchAll(/\b[a-z_]\w*\b/gi), m => m[0].toLowerCase())
    .filter(name => !/^(?:sql|where|and|or|select|from)$/.test(name));
  const limitAt = limits[0]?.index ?? stem.indexOf("闭区间");
  const nearest = stem.slice(0, limitAt).match(/\b([a-z_]\w*)\s*(?:的值|应|须|需|为|在)?\s*$/i)?.[1]?.toLowerCase();
  const sameField = (name: string) => !fields.length ||
    (nearest != null && fields.includes(nearest) && nearest === name.toLowerCase());
  const closed = stem.match(/闭区间\s*(\d{1,9})\s*(?:到|至)\s*(\d{1,9})(?![\d.])/);
  const tests = work.filter(s => /[<>]/.test(s));
  if (tests.length !== 1) return null;
  const expression = tests[0].replace(/^WHERE\s+/i,"").replace(/\s/g,"");
  if (closed && limits.length === 0) {
    const m = /^(\d+)(<=?)([a-z_]\w*)(<=?)(\d+)$/i.exec(expression);
    if (m && m[1] === closed[1] && m[5] === closed[2] && sameField(m[3]) && (m[2] === "<" || m[4] === "<")) {
      return { type: "BOUNDARY_ERROR", reason: "闭区间包含两端。代入 " + expression + "，检查是否漏了等号。" };
    }
  } else if (!closed && limits.length === 1) {
    const [,word,n] = limits[0];
    const m = /^([a-z_]\w*)([<>]=?)(\d+)$/i.exec(expression);
    const inclusive = inclusiveLimit(word);
    const direction = lowerLimit(word) ? ">" : "<";
    if (m && sameField(m[1]) && m[3] === n && m[2][0] === direction && m[2].endsWith("=") !== inclusive) {
      return { type:"BOUNDARY_ERROR", reason:"“" + word + n + "”" + (inclusive ? "包含" : "不包含") +
        "等于 " + n + "。代入 " + expression + " 核对。" };
    }
  }
  return null;
}

// 只处理学生写下的一条简单查询或分开的子句，保留原行号，避免把 SELECT 列表的逗号算作步骤。
function groupedFilter(question: string, steps: string, work: string[], numbers: number[], before: number): Hint | null {
  if (!/按.+统计|分组|每组|group\s+by/i.test(question) || /错误|不正确|反例|哪.*不能/.test(question)) return null;
  const sql = steps.normalize("NFKC").trim().replace(/;$/, "").trimEnd();
  if (/[;"'?\x60#]|--|\/\*|否定|不能|不用|错误|不应|例如|举例|反例|排除|\b(?:HAVING|UNION|WITH|OVER)\b/i.test(sql)) return null;
  const where = /^WHERE\s+(?:COUNT|AVG|SUM|MAX|MIN)\s*\(\s*(?:\*|\w+)\s*\)\s*(?:<>|!=|[<>]=?|=)\s*\d+$/i;
  const grouping = /^GROUP\s+BY\s+\w+(?:\.\w+)?$/i;
  let location: string;
  if (/\bSELECT\b/i.test(sql)) {
    if ((sql.match(/\bSELECT\b/gi) ?? []).length !== 1) return null;
    const query = /^SELECT\s+[\w.,()\s*]+\s+FROM\s+\w+\s+(WHERE\b[\s\S]+?)\s+(GROUP\s+BY\b[\s\S]+)$/i.exec(sql);
    if (!query || !where.test(query[1]) || !grouping.test(query[2])) return null;
    location = "第 " + sql.slice(0, sql.search(/\bWHERE\b/i)).split("\n").length + " 行";
  } else {
    const index = work.findIndex(line => where.test(line));
    if (index < 0 || index >= before || !work.some(line => grouping.test(line))
        || work.some(line => !where.test(line) && !grouping.test(line) && !/^[\d\s=+*/().-]+$/.test(line))) return null;
    location = "第 " + numbers[index] + " 步";
  }
  return { type: "CONCEPT_CONFUSION", reason: location +
    " 用 WHERE 筛选了聚合结果。WHERE 筛选分组前的行，HAVING 筛选分组后的统计值。" };
}

// 只解释单个属性集闭包。学生可能一次合并多条依赖，不能按固定的推导顺序扣错。
function closureTrace(question: string, steps: string): Hint | null {
  const stem = question.normalize("NFKC").replace(/\s/g, "");
  if (/错误|不正确|不能|反例|不成立|不属于|↠|分解|最小覆盖/.test(stem)) return null;
  if ([...stem.matchAll(/([A-Z])=\{/g)].some(m => m[1] !== "F" && m[1] !== "U")) return null;
  const dependencies = [...stem.matchAll(/F=\{([^{}]+)\}/g)];
  const goals = [...stem.matchAll(/\(([A-Z]+)\)\+|([A-Z]+)的闭包/g)];
  if (dependencies.length !== 1 || goals.length !== 1 || !/求|计算/.test(stem)) return null;
  const rules: { from: string; to: string }[] = [];
  for (const item of dependencies[0][1].split(",")) {
    const rule = /^([A-Z]+)(?:→|->)([A-Z]+)$/.exec(item);
    if (!rule) return null;
    rules.push({ from: rule[1], to: rule[2] });
  }
  const trace = workLines(steps, true);
  if (!trace || trace.lines.length < 2) return null;
  const lines = trace.lines.map(line => line.replace(/\s/g, ""));
  const states: { attrs: Set<string>; rule?: { from: string; to: string } }[] = [];
  const canonical = (s: string) => [...new Set(s)].sort().join("");
  const final = lines[lines.length - 1].includes("最终闭包=");
  for (const [i, line] of lines.entries()) {
    const before = /^由([A-Z]+)(?:→|->)([A-Z]+)得/.exec(line);
    const after = /\(使用([A-Z]+)(?:→|->)([A-Z]+)\)$/.exec(line);
    if (before && after) return null;
    const applied = before ?? after;
    const state = applied ? line.replace(applied[0], "") : line;
    const match = /^(X\d+|最终闭包)=\{([A-Z](?:,?[A-Z])*)\}$/.exec(state);
    if (!match || match[1] !== (final && i === lines.length - 1 ? "最终闭包" : "X" + i)) return null;
    // 只检查题目明确给出的依赖。未列出的依赖可能是正确的派生结论。
    const rule = applied && rules.find(r => canonical(r.from) === canonical(applied[1])
      && canonical(r.to) === canonical(applied[2]));
    if (applied && (!rule || i === 0)) return null;
    states.push({ attrs: new Set(match[2].replace(/,/g, "")), rule: rule ?? undefined });
  }
  const reachable = new Set(goals[0][1] ?? goals[0][2]);
  const missing = (attrs: string, state: Set<string>) => [...attrs].some(c => !state.has(c));
  if (states[0].attrs.size !== reachable.size || missing([...reachable].join(""), states[0].attrs)) return null;
  let previousSize = 0;
  while (previousSize !== reachable.size) {
    previousSize = reachable.size;
    for (const { from, to } of rules) {
      if (!missing(from, reachable)) for (const c of to) reachable.add(c);
    }
  }
  for (let i = 1; i < states.length; i++) {
    const { attrs: state, rule } = states[i];
    const previous = states[i - 1].attrs;
    const prefix = "第 " + trace.numbers[i] + " 步";
    if (rule) {
      const use = prefix + " 使用 " + rule.from + "→" + rule.to;
      const needed = [...rule.from].filter(c => !previous.has(c));
      // 左部在本行补齐时，可能合并了其他有效推导，不能断定先后。
      const absent = needed.filter(c => !state.has(c) || !reachable.has(c));
      if (absent.length) return { type: "CONCEPT_CONFUSION", reason: use + " 时，上一步的集合还缺少 " +
        absent.join("、") + "。请核对依赖左部。" };
      const omitted = [...rule.to].filter(c => !state.has(c));
      if (omitted.length) return { type: "STEP_OMISSION", reason: use + " 后可能漏写了 " +
        omitted.join("、") + "。请逐个核对右部属性。" };
    }
    const dropped = [...previous].find(c => !state.has(c));
    if (dropped) return { type: "STEP_OMISSION", reason: prefix + " 少了上一步已有的 " + dropped +
      "。扩展闭包须保留已有属性。" };
    const extra = [...state].find(c => !reachable.has(c));
    if (extra) return { type: "CONCEPT_CONFUSION", reason: prefix + " 加入了 " + extra +
      "，初始集合无法推出它。请核对依赖方向。" };
    if (final && i === states.length - 1) {
      const rule = rules.find(({ from, to }) => !missing(from, state) && missing(to, state));
      if (rule) return { type: "STEP_OMISSION", reason: prefix + " 仍能应用 " + rule.from + "→" + rule.to +
        "。请再检查一次，直到集合不再增加。" };
    }
  }
  return null;
}

function choices(text: string) {
  const keys = text.trim().toUpperCase();
  return /^[A-H](?:[\s,，、]*[A-H])*$/.test(keys) ? new Set(keys.match(/[A-H]/g)) : null;
}

/** 只在过程能支持判断时给出具体提示，不能替学生选定错因。 */
export function reflect({ steps, answer, standard, type, question = "" }: Evidence): Hint {
  const trace = workLines(steps);
  const corrected = /改为|改成|更正|划掉|已纠正|已经改|反例|错误示例/.test(steps);
  if (!corrected) {
    const closure = closureTrace(question, steps);
    if (closure) return closure;
  }
  if (!corrected && trace) {
    const { lines: work, numbers } = trace;
    const calculation = arithmetic(work, numbers);
    const bound = boundary(question, work);
    const index = work.findIndex(line => /[<>]/.test(line));
    if (bound && index >= 0 && (!calculation || index < calculation.index)) {
      if (work.length > 1 && !bound.reason.includes("个条件")) {
        return { type: bound.type, reason: "第 " + numbers[index] + " 步，" + bound.reason };
      }
      return bound;
    }
    const grouping = groupedFilter(question, steps, work, numbers, calculation?.index ?? Infinity);
    if (grouping) return grouping;
    if (calculation) return { type: "CALCULATION_ERROR", reason: calculation.reason };
    if (/(?:^|[，。；\n])\s*(?:我)?(?:不知道如何|不知道怎么|不会)(?:计算|写|求|做|判断|使用)/.test(steps)) {
      return { type: "METHOD_MISSING", reason: "先列出已知条件，再选择第一步运算。" };
    }
  }
  if (type === "多选") {
    const selected = choices(answer);
    const expected = choices(standard);
    if (selected && expected && selected.size < expected.size && [...selected].every(k => expected.has(k))) {
      const missing = [...expected].filter(k => !selected.has(k));
      const admission = /(?:^|[，。；\n])\s*(?:我)?(?:提交时|最后|勾选时|答题时)?(?:漏选|漏勾|忘选|忘记勾选)了?\s*([A-H])(?:项|$|[，。；\n])/i.exec(steps.trim());
      const confirmed = admission && !corrected && missing.includes(admission[1].toUpperCase());
      return { type: confirmed ? "STEP_OMISSION" : null, reason: "少选了 " + missing.join("、") +
        (confirmed ? "。请核对你提到的漏选项。" : "。是漏勾了，还是对选项有疑问？") };
    }
  }
  return { type: null, reason: "对照答案找第一处差异。拿不准可跳过。" };
}

export function sameReflection(row: ErrorRecordItem, wanted: {
  qId: string; kpId: string; errorType: string; studentNote: string; correctedText: string;
}) {
  return row.status === "CONFIRMED" && row.qId === wanted.qId && row.kpId === wanted.kpId
    && row.errorType === wanted.errorType && (row.studentNote ?? "") === wanted.studentNote
    && row.correctedText === wanted.correctedText;
}
