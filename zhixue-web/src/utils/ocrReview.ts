/** 只标出需回看原图的片段。题目本身可能故意写错，不按 SQL 语法自动改题。 */
export interface ReviewHint {
  row: number;
  title: string;
  target: string;
}

// 只在同一条简单查询里比对投影列和条件列。相似不代表相同，保留两个原词供核对。
function shapeKey(name: string) {
  return name.replace(/[Oo]/g, "0").replace(/[liI]/g, "1").replace(/S/g, "5").replace(/B/g, "8");
}

type OcrSource = { text?: string; score?: number }[];

function checkSimilarFields(lines: string[], source: OcrSource | undefined,
  note: (row: number, label: string, value: string, target: string) => void) {
  const fields = new Map<string, { name: string; row: number }>();
  const duplicates = new Set<string>();
  let previous: { word: string; op: string; value: number } | undefined;
  const score = (i: number) => {
    const item = source?.length === lines.length ? source[i] : undefined;
    return item?.text === lines[i] && typeof item.score === "number" && item.score >= 0 && item.score <= 1 ? item.score : 0;
  };
  let inSelect = false;
  let from = false;
  let filtering = false;
  let blocked = false;
  for (const [i, line] of lines.entries()) {
    const clean = line.replace(/'(?:[^']|'')*'|"[^"]*"|`[^`]*`|--.*$/g, " ");
    for (const [n, raw] of clean.split(";").entries()) {
      const start = /^\s*SELECT\b/i.test(raw);
      if (n || start) {
        previous = undefined;
        fields.clear();
        duplicates.clear();
        inSelect = start;
        from = filtering = blocked = false;
      }
      if (!inSelect || blocked) continue;
      let code = raw.replace(/^\s*SELECT\s+(?:(?:ALL|DISTINCT)\s+)?/i, "");
      // 子查询、联表及带表达式的投影无法确定字段的来源。
      if (/\/\*|\*\/|\b(?:SELECT|JOIN|UNION|INTERSECT|EXCEPT|WITH)\b|['"\x60]/i.test(code)) {
        blocked = true;
        continue;
      }
      if (!from) {
        const index = code.search(/\bFROM\b/i);
        const list = index < 0 ? code : code.slice(0, index);
        for (const part of list.split(",")) {
          const field = part.trim();
          if (!field) continue;
          if (!/^[a-z_]\w{0,62}$/i.test(field)) {
            blocked = true;
            break;
          }
          if (field.includes("_") && field.length >= 4) {
            const key = shapeKey(field);
            const prior = fields.get(key);
            if (prior?.name === field && /_[OolI01]$/.test(field)) duplicates.add(field);
            fields.set(key, { name: prior && prior.name !== field ? "" : field, row: i });
          }
        }
        if (blocked || index < 0) continue;
        from = true;
        code = code.slice(index + 4);
      }
      if (code.includes(",") || /\bFROM\b/i.test(code)) {
        blocked = true;
        continue;
      }
      for (const name of duplicates) {
        const field = fields.get(shapeKey(name));
        if (field?.name === name) note(field.row + 1, "重复列名", name, name);
      }
      duplicates.clear();
      filtering ||= /\bWHERE\b/i.test(code);
      if (!filtering) continue;
      for (const [, name] of code.matchAll(/\b(?:WHERE|AND|OR)\s+(\w+_\|)\s*(?=[=<>!])/gi)) {
        note(i + 1, "字段末尾竖笔", name, name);
      }
      for (const [, clause, word, op, n] of code.matchAll(/\b(WHERE|AND|OR)\s+([a-z_]\w{3,62})\s*([<>!]=?|=)(?:\s*(\d{1,12})(?![\w.+*/-]))?/gi)) {
        const prior = fields.get(shapeKey(word));
        const clash = previous?.word === word && /^AND$/i.test(clause) && (previous.op === "=" ||
          (previous.op === "<" && op === ">" && previous.value <= Number(n)) ||
          (previous.op === ">" && op === "<" && previous.value >= Number(n)));
        if (prior?.name === "" && (word.endsWith("_I") || clash)) {
          note(i + 1, "形近字段", word, word);
        }
        previous = { word, op, value: Number(n) };
        if (!prior?.name) continue;
        if (prior.name === word) {
          // 小写 o 没有数字笔画参照时容易在两个位置一起误读，仅提示行分偏低的一处。
          const a = score(i), b = score(prior.row);
          if (prior.row !== i && word.endsWith("_I") && a && b) {
            note(i + 1, "字段末尾竖笔", word, word);
          } else if (prior.row !== i && word.endsWith("_o") && a && b && Math.min(a, b) < .97) {
            note((a <= b ? i : prior.row) + 1, "字母 o 与数字 0", word, word);
          }
          continue;
        }
        if ([...prior.name].filter((c, j) => c !== word[j]).length !== 1) continue;
        // 字段末尾的单字编码可能本来不同。O/0 与连续竖笔的误读更常见，两行都要有更强证据。
        if (prior.row !== i && /_[OolI01SB58]$/.test(word) && word.slice(0, -1) === prior.name.slice(0, -1)) {
          const a = score(i), b = score(prior.row);
          const floor = /_[SB58]$/.test(word) ? .90 : .97;
          if (Math.min(a, b) >= floor && Math.max(a, b) >= .99) continue;
        }
        note(i + 1, "形近字段", word + " / " + prior.name, word);
      }
    }
  }
}

export function ocrReviewHints(text: string, source?: OcrSource): ReviewHint[] {
  const normalized = text.normalize("NFKC");
  const lines = normalized.split(/\r?\n/);
  const hints = new Map<string, ReviewHint[]>();
  const bounds = new Set(Array.from(
    normalized.matchAll(/(?:不低于|不高于|至少|至多)\s*(\d+)(?![\d.])/g), m => m[1]
  ));
  const columns = new Map<string, string>();
  for (const [token] of normalized.matchAll(/\b[a-z][a-z0-9]{2,30}_\w{1,32}\b/gi)) {
    if (!columns.has(token.toLowerCase())) columns.set(token.toLowerCase(), token);
  }
  const numbers = new Map<string, Map<string, number>>();
  const note = (row: number, label: string, value: string, target = value) => {
    const examples = hints.get(label) ?? [];
    if (examples.length < 2 && !examples.some(h => h.row === row && h.target === target)) {
      examples.push({ row, title: `第${row}行 · ${label}「${value.slice(0, 36)}」`, target });
    }
    hints.set(label, examples);
  };
  const joinedNames = new Map<string, string>();
  checkSimilarFields(lines, source, note);
  const projection = new Map<string, { row: number; target: string }>();
  const ambiguousInitials = new Map<string, string>();
  let countedField = "";
  const promptNumbers = new Map<string, { value: string; row: number }>();
  for (const [index, line] of lines.entries()) {
    const row = index + 1;
    const sql = line.replace(/'(?:[^']|'')*'/g, " ").split("--", 1)[0];
    // 只在同列同一比较方向内比位数。题干约束仅参考后续相邻的 SQL，选项可共用题干。
    for (const [, value] of sql.matchAll(/(?:不低于|不高于|大于|小于|至少|至多)\s*(\d+)(?![\d.])/g)) {
      promptNumbers.set(value.replace(/0+$/, ""), { value, row });
    }
    for (const [, field, op, value] of sql.matchAll(/\b([a-z_]\w*)\s*(>=|<=|<>|!=|[<>]二|[=<>])\s*(\d+)(?![\w.])/gi)) {
      const base = value.replace(/0+$/, "");
      const scope = /^[A-H][.、]/i.test(sql.trimStart()) ? "选项" : op;
      const key = field.toLowerCase() + scope + ":" + base;
      const group = numbers.get(key) ?? new Map<string, number>();
      const prompt = promptNumbers.get(base);
      if (prompt && row - prompt.row <= 5 && !group.has(prompt.value)) group.set(prompt.value, prompt.row);
      if (!group.has(value)) group.set(value, row);
      numbers.set(key, group);
    }
    for (const match of line.matchAll(/(?:[<>=]|到|至)\s*([0-9OoIlSc]{2,})(?![\w.])/g)) {
      if (/[A-Za-z]/.test(match[1])) note(row, "数字与字母", match[1]);
    }
    for (const match of line.matchAll(/\b[A-Za-z_]\w*\s*=\s*(\d+)(?![\w.])/g)) {
      if (bounds.has(match[1])) note(row, "比较运算符", match[0]);
    }
    const operator = sql.match(/[<>]\s*[二一]|[=<>]{3,}|COUNTC[A-Za-z*+]?\)/i);
    if (operator) note(row, "运算符或括号", operator[0]);
    const identifier = line.match(/(?:^|\s)AS\s*([A-Za-z]\w*-[A-Za-z]\w*)|[A-Za-z]\w*-[A-Za-z]\w*(?=分组|排序|为|CHAR|INT)|\w+_\w+\)[A-Za-z]+|['‘][A-Za-z][OIlo]{1,3}\d+/i);
    if (identifier) note(row, "英文标识符或编号", identifier[1] ?? identifier[0]);
    const aggregate = line.match(/\bCOUNT\s*\(\s*[大米十✳]\s*\)/i);
    if (aggregate) note(row, "聚合符号", aggregate[0]);
    // 比较符可能被单独识别为一行。限于条件上下文，不改动题干。
    const previous = lines[index - 1] ?? "";
    const unfinished = /^\s*(?:WHERE|AND|OR|HAVING)\s+\w+\s*(?:<>|!=|[<>=]=?)\s*$/i;
    if (unfinished.test(previous) && /^[IOlLZS]$/.test(line.trim())) {
      note(row, "数字与字母", line.trim());
    }
    if (unfinished.test(line.replace(/\(\s*$/, "")) && /^\s*\d+\s*$/.test(previous) && !lines[index + 1]?.trim()) {
      note(row, "跨行顺序", line.trim());
    }
    const joint = sql.match(/^\s*((?:OR|AND)[a-z]\w*)\s*(?=[<>=!]|$)/);
    if (joint && /\d\s*$/.test(previous)
        && (/[=<>!]/.test(sql) || /^\s*[=<>!]/.test(lines[index + 1] ?? ""))) {
      note(row, "条件关键字", joint[1]);
    }
    // 只在两个完整数值条件之间检查残缺的连接词，保留学生的原始表达。
    if (/^\s*WHERE(?:\s+|(?=[a-z]))/.test(sql) || /\bWHERE\s+/i.test(sql)) {
      const pair = sql.match(/[<>=]\s*-?\d+(?:\.\d+)?\s+(AD|ANO|AHD|0R)\s+[a-z_]\w*\s*(?:<>|!=|[<>]=?|=)\s*-?\d+\b/i);
      if (pair) note(row, "条件连接词", pair[1]);
    }
    const reversed = sql.match(/=[<>]/);
    if (reversed && /\b(?:WHERE|AND|OR|HAVING)\b/i.test(sql + "\n" + previous)) {
      note(row, "比较运算符", reversed[0]);
    }
    if (sql.trim() === "二" && /^\s*\d+\s*[;。]?$/.test(lines[index + 1] ?? "")
        && /\b(?:WHERE|AND|OR|HAVING)\s+[A-Za-z_]\w*(?:\s+\w+)?\s*$/i.test(previous)) {
      note(row, "比较运算符", "二");
    }
    // 数字开头的表名、同一列清单混用的两种横线需要对照笔迹，不能把减法改成下划线。
    const table = sql.match(/\b(?:FROM|INTO|JOIN)\s+(\d+[A-Za-z_]\w*)/i);
    if (table) note(row, "表名首字符", table[1]);
    // 在当前语句内找同名列，跨分号不互相提示。只给出位置，不猜测字母或改写别名。
    for (const [pos, statement] of sql.split(";").entries()) {
      if (pos || /^\s*SELECT\b/i.test(statement)) {
        joinedNames.clear();
        projection.clear();
        ambiguousInitials.clear();
        countedField = "";
      }
      const code = statement.replace(/`[^`]*`|"[^"]*"/g, " ");
      // 投影列可能被识别成别名或拆到下一行。仅同一语句的条件中有对应带下划线字段才提醒。
      if (/^\s*SELECT\b/i.test(code)) {
        let list = code.split(/\s+FROM\b/i, 1)[0].replace(/^\s*SELECT\s+/i, "");
        const next = lines[index + 1]?.trim();
        if (!/\bFROM\b/i.test(code) && pos === 0 && !sql.includes(";") && /^(?:[a-z]\w*|[01])$/i.test(next ?? "")) {
          const suffix = lines[index + 2]?.trim();
          if (/,\s*$/.test(list) && /^[a-z]\w{1,30}$/i.test(next ?? "")
              && /^[a-z]\w{0,30}$/i.test(suffix ?? "") && /^\s*FROM\b/i.test(lines[index + 3] ?? "")) {
            projection.set((next + "_" + suffix).toLowerCase(), { row: row + 1, target: next });
          }
          list += "\n" + next;
        }
        for (const field of list.split(",")) {
          const name = field.trim();
          if (/^[ilo][a-z][a-z0-9]{2,30}$/i.test(name)) {
            const initial = /^o/i.test(name) ? "0" : "1";
            ambiguousInitials.set(initial + name.slice(1).toLowerCase(), name);
          }
          const m = name.match(/^([a-z][a-z0-9]{1,30})[._]?\s+([a-z]\w{0,30}|[01])$/i);
          if (m && !/^(?:DISTINCT|ALL)$/i.test(m[1])) {
            projection.set((m[1] + "_" + m[2]).toLowerCase(), { row, target: m[0].split("\n")[0] });
          }
        }
      }
      // 只比对单个非聚合列和单个分组键，避免把别名、多列分组当成错字。
      const count = code.match(/^\s*SELECT\s+([a-z]\w*_\w+)\s*,\s*COUNT\b/i);
      if (count) countedField = count[1];
      const group = code.match(/\bGROUP\s+BY\s+([a-z]\w*_\w+)(?=\s*(?:[.。]?$|HAVING\b|ORDER\b))/i);
      if (group && countedField && group[1].length === countedField.length) {
        const field = group[1].toLowerCase();
        const diff = Array.from(countedField.toLowerCase()).filter((ch, i) => field[i] !== ch);
        if (diff.length === 1) note(row, "分组字段", group[1] + " / " + countedField, group[1]);
      }
      const into = code.match(/^\s*INSERT\s+(IN[A-Z0-9]O)\s+\w+\s+VALUES\b/i);
      if (into && !/^INTO$/i.test(into[1])) note(row, "SQL 关键字", into[1]);
      for (const [name] of code.matchAll(/\b[A-Za-z]\w{1,30}_\w{1,32}\b/g)) {
        const key = name.toLowerCase().replace(/_/g, "");
        const prior = joinedNames.get(key);
        if (prior && prior.toLowerCase() !== name.toLowerCase()) {
          note(row, "字段下划线", name + " / " + prior, name);
        }
        joinedNames.set(key, name);
      }
      const field = code.match(/\b(?:SELECT|WHERE|AND|OR|ON|HAVING|BY)\s+(?:\w+\.)?([01][A-Za-z]\w*_\w+)\b/i);
      if (field) note(row, "字段首字符", field[1]);
      // 无下划线的列还需要同一查询的投影列佐证，保留科学计数法和进制常量。
      for (const [, token] of code.matchAll(/\b(?:WHERE|AND|OR|ON)\s+(?:\w+\.)?([01][a-z]\w{2,30})\b/gi)) {
        const original = ambiguousInitials.get(token.toLowerCase());
        if (original && !/^(?:1e\d+|0x[0-9a-f]+|0b[01]+)$/i.test(token)) {
          note(row, "字段首字符", token + " / " + original, token);
        }
      }
      for (const [, name] of code.matchAll(/\b(?:WHERE|AND|OR|ON|BY)\s+(?:\w+\.)?([A-Za-z]\w+)\b/gi)) {
        const splitColumn = projection.get(name.toLowerCase());
        if (splitColumn) note(splitColumn.row, "字段下划线", splitColumn.target + " / " + name, splitColumn.target);
        const other = joinedNames.get(name.toLowerCase());
        if (other) note(row, "字段下划线", name + " / " + other, name);
      }
      if (/^\s*SELECT\b/i.test(code)) {
        const from = code.match(/\w\s+(FR[O0][a-z0-9]{1,2})\s+\w+\s*[.。]?\s*$/i);
        if (from && !/\bFROM\b/i.test(code)) note(row, "SQL 关键字", from[1]);
        const list = code.split(/\s+FROM\b/i, 1)[0];
        const gap = list.match(/(?:\bSELECT\s+|,\s*)((?!(?:DISTINCT|ALL|AS)\b)[a-z]\w{2,}\s+(?:id|no|code|key|[01]|_[a-z0-9]\w*))(?=\s*(?:,|$))/i);
        if (gap) note(row, "字段间隔或别名", gap[1]);
      }
    }
    // 条件左侧的断词可能是漏识别的下划线。
    const broken = sql.match(/\b(?:WHERE|AND|OR|HAVING)\s+((?!NOT\b|BINARY\b|EXISTS\b)[A-Za-z_]\w*\s+(?!AND\b|OR\b|IS\b)(?:[A-Za-z_]\w*|[01]))\s*(?=[=<>!])/i);
    if (broken) note(row, "字段间隔", broken[1]);
    const tail = sql.match(/\b(?:WHERE|AND|OR|HAVING)\s+([A-Za-z_]\w*(?:\s+[A-Za-z_]\w*)?)\s*$/i);
    if (tail && !/\b(?:NOT|IS|IN|LIKE|BETWEEN|EXISTS|BINARY|AND|OR)\b/i.test(tail[1])) {
      const next = lines[index + 1]?.trim() ?? "";
      // 条件列结尾的字母在下一行再次出现，且紧跟比较符，按重复笔画提示。
      if (/_\w+$/.test(tail[1]) && /^[a-z]\s*(?:!=|[<>=])/i.test(next)
          && tail[1].toLowerCase().endsWith(next[0].toLowerCase())) {
        note(row, "字段间隔", tail[1] + " / " + next[0], tail[1]);
      }
      if (/^\d+(?:\.\d+)?[;。]?$/.test(next)) note(row, "比较运算符", tail[1]);
      else if (/^[a-z]$/i.test(next) && /^\s*(?:[<>]=?|!=|=)/.test(lines[index + 2] ?? "")) {
        note(row, "字段间隔", tail[1] + " / " + next, tail[1]);
      } else if (/\s/.test(tail[1]) && /^[<>=!]/.test(next)) note(row, "字段间隔", tail[1]);
    }
    const suffix = sql.match(/\b(?:FROM|JOIN|INTO)\s+([A-Za-z_]\w*\s+\d+)(?=\s|[;,]|$)/i);
    if (suffix) note(row, "表名间隔", suffix[1]);
    // 独立数字挤到表名下一行时，不能直接拼回去。标出可在原文中定位的那一段。
    const splitTable = sql.match(/\b(?:FROM|JOIN|INTO)\s+([A-Za-z_]\w*)\s*$/i);
    if (splitTable && /^\s*\d+\s*;?\s*$/.test(lines[index + 1] ?? "")) {
      note(row, "表名间隔", splitTable[1] + " / " + lines[index + 1].trim(), splitTable[1]);
    }
    if (/^\s*(?:WHERE|AND|OR|HAVING)\s*$/i.test(previous)) {
      const pair = sql.match(/^\s*((?!NOT\b|BINARY\b)\w+\s+(?!IS\b|IN\b|LIKE\b)\w+)\s*[=<>!]/i);
      if (pair) note(row, "字段间隔", pair[1]);
      const brokenField = sql.trim().match(/^([a-z]\w+)\s+([a-z]\w*)$/i);
      if (brokenField && projection.has((brokenField[1] + "_" + brokenField[2]).toLowerCase())
          && /^\s*[<>=!]/.test(lines[index + 1] ?? "")) note(row, "字段间隔", brokenField[0]);
    }
    // 长编号开头的 1 和相邻竖笔易混。只提示核对，合法数字表名不做替换。
    for (const [, name] of sql.matchAll(/\b(?:FROM|JOIN|INTO)\s+([A-Za-z_]\w*)\b/gi)) {
      // 只有独占一行、原文逐字对应时，才用行分数排除普通长编号。混合字形仍需核对。
      const hit = source?.length === lines.length ? source[index] : undefined;
      const strong = hit?.text === line && typeof hit.score === "number" && hit.score >= .97 && hit.score <= 1
        && /^\s*(?:FROM|JOIN|INTO)\s+\w+;?\s*$/i.test(line);
      if (/[a-z]lI\d{2,}$|[A-Z]{2,}[a-z][A-Z]{2,}[a-z]/.test(name)) note(row, "表名中的大小写", name);
      else if (/^[a-z]+[01][a-z]+\d{2,}$|^[a-z]+\d+o\d*$|^[a-z]+111\d+$/i.test(name)) note(row, "表名中的数字", name);
      // 只有逐行对齐、分数很高且编号前仅有一根字母竖笔，才按常规三位编号处理。
      else if (strong && (hit.score ?? 0) >= .995 && /[^lI1][lI]1\d{2}$/.test(name)) continue;
      // 高分长编号前只有一根小写 l 时沿用普通编号规则，连续竖笔仍须复核。
      else if (strong && /[a-km-z]l11\d{2,}$/.test(name)) continue;
      else if (/[lI]1\d{2,}$/.test(name) || (!strong && /[A-Za-z]11\d{2,}$/.test(name))) {
        note(row, "表名中的数字", name);
      }
    }
    const glued = sql.match(/^\s*(FROM[a-z]\w+)\s*;?\s*$/i);
    if (glued && /^\s*SELECT\b/i.test(previous) && !/\bFROM\b|;/i.test(previous)
        && (glued[1].includes("_") || /^\s*(?:WHERE|ORDER BY|GROUP BY|HAVING)\s/i.test(lines[index + 1] ?? ""))) {
      note(row, "表名间隔", glued[1]);
    }
    const clause = sql.match(/^\s*(HAV[1ZLI]NGCOUNT)(?=\s*\()/i);
    if (clause) note(row, "SQL 关键字", clause[1]);
    if (/^\s*SELECT\b/i.test(sql)) {
      const names = sql.split(/\s+FROM\s+/i, 1)[0];
      for (const [value, prefix] of names.matchAll(/\b([a-z]\w{2,})-[a-z]\w*\b/gi)) {
        if (names.includes(prefix + "_")) note(row, "字段横线", value);
      }
    }
    const split = sql.match(/[<>]\s+=/);
    if (split) note(row, "比较运算符", split[0]);
    const repeated = sql.match(/\b([A-Za-z_]\w*)\s*=\s*(\d+)\s+OR\s+\1\s*[<>]=\s*\2(?![\w.])/i);
    if (repeated) note(row, "重复阈值", repeated[0]);
    if (/^\s*(?:WHERE?\s*HAVING|HAVING\s*WHERE)\s*[.。]?\s*$/i.test(sql)) note(row, "检查划改", sql);
    if (/^\s*\(\s*'/.test(line) && sql.includes("'") && /\bVALUES\s*$/i.test(lines[index - 1] ?? "")) {
      note(row, "编号或引号", line);
    }
    if (/['“”‘’]/.test(sql) && !/^\s*“[^”']*[\u4e00-\u9fff][^”']*”\s*(?:WHERE|HAVING)[.。]?\s*$/i.test(sql) && /\bVALUES\s*\(|\b(?:WHERE|HAVING|AND|OR)\b|^[A-H][.、]\s*\w+\s*[=<>]/i.test(sql)) {
      const literal = line.match(/(?:[=<>]\s*|VALUES\s*\()[^,;\n]{1,32}/i);
      note(row, "编号或引号", literal?.[0] ?? line);
    }
    const endpoint = line.match(/含[一-鿿]端(?=[),。;]|$)/);
    if (endpoint && !/含[两双二]端/.test(endpoint[0])
        && /\d+\s*[到至]\s*\d+\s*(?:之间)?\s*\(?\s*$/.test((lines[index - 1] ?? "") + line.slice(0, endpoint.index))) {
      note(row, "范围端点", endpoint[0]);
    }
    // 核对同题字段的大小写和内部缺字，排除末尾复数和数字后缀。
    for (const [column] of line.matchAll(/\b[a-z][a-z0-9]{2,30}_\w{1,32}\b/gi)) {
      const name = column.toLowerCase();
      const first = columns.get(name);
      if (first && first !== column) note(row, "字段大小写", column + " / " + first, column);
      for (const known of columns.keys()) {
        if (known.length !== name.length + 1) continue;
        const i = [...name].findIndex((ch, pos) => ch !== known[pos]);
        if (i > 0 && /[a-z]/.test(known[i]) && name[i] !== "_" && /[a-z]/.test(name[i]) && name.slice(i) === known.slice(i + 1)) {
          note(row, "英文标识符", column + " / " + known, column);
          break;
        }
      }
    }
    const keyword = line.match(/\bHAV[1ZL]NG\b/i);
    if (keyword && /分组|GROUP\s*BY/i.test(text)) note(row, "SQL 关键字", keyword[0]);
  }
  // 多个条件刻意设不同阈值也合法。只提醒核对相差末尾零的写法。
  for (const group of numbers.values()) {
    if (group.size > 1) note(group.values().next().value!, "数字位数", Array.from(group.keys()).join(" / "), group.keys().next().value!);
  }
  const groups = Array.from(hints.values());
  return [...groups.map(g => g[0]), ...groups.flatMap(g => g.slice(1))].slice(0, 4);
}
