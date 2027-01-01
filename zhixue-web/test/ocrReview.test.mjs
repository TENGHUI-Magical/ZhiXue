import { test } from "node:test";
import assert from "node:assert/strict";
import { ocrReviewHints as reviewItems } from "../src/utils/ocrReview.ts";

const ocrReviewHints = text => reviewItems(text).map(hint => hint.title);

test("即使两行都高分，也应定位同形竖笔、断裂后缀和表名中的连续竖笔", () => {
  for (const [name, condition] of [["task_I", "task_|"], ["task_I", "task_I"]]) {
    const sql = "SELECT " + name + ", fee\nFROM Yard\nWHERE " + condition + " > 15";
    const rows = sql.split("\n").map(text => ({text, score:.999}));
    assert.ok(reviewItems(sql, rows).some(h => h.row === 3 && h.target === condition), sql);
  }
  assert.equal(reviewItems("FROM We11123", [{text:"FROM We11123",score:.997}])[0]?.target, "We11123");
  for (const [first, second] of [["mark_1", "mark_I"], ["mark_I", "mark_1"]]) {
    const sql = "SELECT " + first + ", fee\nFROM Yard\nWHERE " + second + " > 15";
    const rows = sql.split("\n").map(text => ({text, score:.999}));
    assert.deepEqual(reviewItems(sql, rows), []);
    rows[2].score = .93;
    assert.equal(reviewItems(sql, rows)[0]?.target, second);
  }
  for (const text of ["WHERE flags | 2 > 0", "WHERE label = 'col_| < 5'", "FROM Unit110",
    "SELECT code_1, code_l FROM t WHERE code_1=4"]) assert.deepEqual(reviewItems(text), []);
});

test("跨行表名、条件断词和表名中的相似笔画要复核，保留原名", () => {
  assert.match(ocrReviewHints("SELECT f\nFROM School\n28\nWHERE f > 3").join(), /表名间隔/);
  assert.match(ocrReviewHints("WHERE\nrate v >=\n3").join(), /字段间隔/);
  for (const text of ["FROM Til140", "JOIN Fi1129 ON a=b"]) {
    assert.match(ocrReviewHints(text).join(), /表名中的数字/);
  }
  for (const text of ["FROM City14", "FROM Mill58", "FROM Plan110", "WHERE\nfee >= 5", "SELECT 'FROM Ai1170'", "FROM City;\n10"]) {
    assert.deepEqual(ocrReviewHints(text), []);
  }
});

test("同一查询中对照断开的投影列与条件列，保留正常别名和重复下划线", () => {
  for (const field of ["unit cost", "unit.\ncost", "unit_\ncost", "unit\ncost", "unit__cost"]) {
    const sql = "SELECT id, " + field + "\nFROM Rates\nWHERE unit_cost > 60";
    assert.match(ocrReviewHints(sql).join(), /字段下划线/);
  }
  for (const sql of [
    "SELECT unit cost FROM Rates WHERE unit > 1",
    "SELECT unit__cost FROM Rates WHERE unit__cost > 1",
    "SELECT unit AS cost FROM Rates WHERE unit_cost > 2",
    "SELECT unit cost FROM Rates;\nSELECT unit_cost FROM Rates",
    "SELECT 'unit cost' FROM Rates WHERE unit_cost = 3",
    "SELECT t.cost FROM Rates t WHERE cost > 2"
  ]) assert.deepEqual(ocrReviewHints(sql), []);
});

test("标记跨行倒置后悬空的左括号，完整括号和分行子查询不受影响", () => {
  assert.match(ocrReviewHints("WHERE debt < 20\n0\nOR flag = (").join(), /跨行顺序/);
  assert.deepEqual(ocrReviewHints("WHERE debt < 20\nOR flag = (\nSELECT MAX(flag) FROM Flags)"), []);
});

test("同题中阈值末尾零的个数不同，保留原值并标出行号", () => {
  const text = "单价不低于1的记录\nA.price>=1000\nB.price=100";
  const hints = ocrReviewHints(text).join(" ");
  assert.match(hints, /数字.*1.*1000.*100/);
  assert.match(hints, /第1行/);
  assert.match(ocrReviewHints("须金0到Sco之间").join(" "), /数字.*Sco/);
  assert.match(ocrReviewHints("WHERE cost>=1O00").join(" "), /数字.*1O00/);
});

test("识别可疑比较符、聚合式和标识符，不改写输入", () => {
  const text = "price>二1000\nSELECT deVice_t)Pe, COUNTCK)>2\nASdevice-count\nORDER BY device_count";
  const hints = ocrReviewHints(text).join(" ");
  assert.match(hints, /第1行.*运算符.*>二/);
  assert.match(hints, /第2行.*COUNTCK\)/);
  assert.match(hints, /标识符.*device-count/i);
  assert.match(ocrReviewHints("时按device-type分组").join(" "), /标识符/);
  assert.match(ocrReviewHints("VALUES C'MOI5").join(" "), /MOI5/);
  assert.match(ocrReviewHints("分组查询\n答：HAVZNG").join(" "), /HAVZNG/);
});

test("正常 SQL、减法、负数、时间和独立的编号不触发", () => {
  for (const text of [
    "请判断条件 Grade > 60 是否成立", "WHERE code7=100 AND age < 10.5",
    "SELECT a-b, device_type, COUNT(*) FROM t HAVING COUNT(*) >= 10",
    "price <= -100 OR price <> 2", "WHERE cost != 0", "M015 C03 2026-12-25",
    "按device_type分组，数量大于2", "题目1\n第100页", ""
  ]) assert.deepEqual(ocrReviewHints(text), [], text);
});

test("聚合符、列名缺字、编号和引号异常引导回看照片", () => {
  assert.match(ocrReviewHints("SELECT COUNT(大) FROM t").join(" "), /第1行.*COUNT\(大\)/);
  assert.match(ocrReviewHints("表中有 device_id\nSELECT devce_id FROM devices").join(" "), /第2行.*devce_id/);
  assert.match(ocrReviewHints("VALUES('M015,E02,'2026-12-25');").join(" "), /引号/);
  assert.deepEqual(ocrReviewHints("VALUES('M015', 'C03', 'O''Brien');\nSELECT COUNT(x), cost_id, costs_id FROM t"), []);
  assert.deepEqual(ocrReviewHints("SELECT COUNT(人数) FROM 表"), []);
});

test("数字边界条件缺少比较符时须复核，但允许不同阈值或合法大于等于", () => {
  assert.match(ocrReviewHints("单价不低于1000\nWHERE price = 1000").join(" "), /第2行.*运算符/);
  assert.deepEqual(ocrReviewHints("单价不低于1000\nWHERE price >= 1000 AND id = 42"), []);
  assert.deepEqual(ocrReviewHints("单价不低于1000\nWHERE price = 1000.50"), []);
});

test("单独检查每个 SQL 选项，前后两条漏引号不能互相抵消", () => {
  const text = "A. status = '在用 AND cost>=1000\nB. status = 停用' OR cost=1";
  const hints = ocrReviewHints(text).join(" ");
  assert.match(hints, /第1行.*引号/);
  assert.match(hints, /第2行.*引号/);
  assert.match(ocrReviewHints("A. status =在用”ORprice>=1000").join(" "), /引号/);
  assert.deepEqual(ocrReviewHints("WHERE name='O''Brien' AND id=3\nA. flag='在用'\nB. flag='停用'"), []);
  assert.deepEqual(ocrReviewHints("WHERE name='a' -- don't change\n常见英文单词 it's"), []);
});

test("范围说明只检查有数字上下界的疑似端点误读", () => {
  assert.match(ocrReviewHints("值在0到5000之间（\n含西端）。").join(" "), /第2行.*范围/);
  assert.deepEqual(ocrReviewHints("值在0到5000之间（含两端）。\n含西端站的班次"), []);
  assert.deepEqual(ocrReviewHints("含西端站的班次"), []);
});

test("同题标识符后半段缺字或大小写不一致时给出具体位置", () => {
  assert.match(ocrReviewHints("SELECT device_type\nGROUP BY device_tpe").join(" "), /第2行.*device_tpe/);
  assert.match(ocrReviewHints("device_id CHAR(8)\nFOREIGN KEY(device_Id)").join(" "), /第2行.*大小写/);
  assert.deepEqual(ocrReviewHints("SELECT order_id, order_ids, order_id2, cost, total_cost FROM t"), []);
});

test("定位可疑字段和复合条件，只提醒，不按 SQL 语法替用户作答", () => {
  assert.match(ocrReviewHints("SELECT crew_id, crew-name FROM Staff").join(" "), /crew-name/);
  assert.match(ocrReviewHints("FROM 1ibrary_code").join(" "), /1ibrary_code/);
  assert.match(ocrReviewHints("WHERE amount=100 OR amount <= 100").join(" "), /重复阈值/);
  assert.match(ocrReviewHints("WHERE rate > = 12").join(" "), /运算符/);
  assert.match(ocrReviewHints("每年分组\nWHERE HAVING").join(" "), /划改/);
  assert.deepEqual(ocrReviewHints("SELECT a-b, total_cost FROM temp WHERE p >= 9 OR x = 9"), []);
  assert.deepEqual(ocrReviewHints("SELECT 'crew-name', crew_id FROM Staff -- FROM 1ibrary_code"), []);
});

test("核对条件中断开的列名和表名，同时保留别名、否定条件及引号", () => {
  for (const [text, target] of [
    ["WHERE list price >= 36", "list price"], ["AND ref_ code = 3", "ref_ code"],
    ["FROM record 17", "record 17"], ["SELECT lot_id\nFROMhistory_20", "FROMhistory_20"],
    ["WHEREHAVING", "WHEREHAVING"], ["HAVZNGCOUNT(*)>6", "HAVZNGCOUNT"],
  ]) {
    assert.equal(reviewItems(text)[0]?.target, target);
  }
  for (const text of [
    "SELECT fee total FROM invoices i WHERE NOT paid = 1",
    "WHERE BINARY name = 'FROM users 123'", "WHERE flag = 1 -- AND stock count = 3",
    "FROMage_id = 24", "SELECT lot_id\nFROM history_20", "WHERE ref_code = 3",
  ]) assert.deepEqual(reviewItems(text), []);
});

test("区分列、区间端点、编号与独立题干的数字，仍检查同一条件的位数", () => {
  const query = "WHERE fee >= 1000 AND qty = 1\nWHERE fee = 1000 OR fee <= 100\n每组至少10条记录";
  assert.deepEqual(reviewItems(query), []);
  assert.deepEqual(reviewItems("WHERE age >= 10 AND age <= 100"), []);
  assert.deepEqual(reviewItems("WHERE sku = 'fee=1000' AND qty=1 -- fee=1"), []);
  assert.match(ocrReviewHints("WHERE rate >= 1000\nWHERE rate >= 1").join(" "), /数字位数/);
  assert.match(ocrReviewHints("费用不低于1000\nWHERE price >= 1").join(" "), /数字位数/);
});

test("核对条件换行处漏掉的符号或横线，保护正常换行和谓词", () => {
  assert.match(ocrReviewHints("OR shop code\n4").join(" "), /第1行.*shop code/);
  assert.match(ocrReviewHints("WHERE total pay\n<>\n150").join(" "), /字段间隔/);
  assert.match(ocrReviewHints("AND seats\n5").join(" "), /运算符/);
  assert.deepEqual(reviewItems("WHERE total_pay\n<>\n150\nAND seats\n>= 5"), []);
  assert.deepEqual(reviewItems("WHERE price BETWEEN\n1 AND 100"), []);
});

test("SQL 条件中的倒置符号和独占一行的二需要核对，字面量和中文序号不受影响", () => {
  assert.match(ocrReviewHints("WHERE weight\n=>\n65").join(" "), /第2行.*运算符/);
  assert.match(ocrReviewHints("WHERE total =< 200").join(" "), /运算符/);
  assert.match(ocrReviewHints("AND item_id\n二\n32").join(" "), /第2行.*运算符/);
  assert.deepEqual(reviewItems("WHERE flag = '=>'\n二\n数据库建模"), []);
  assert.deepEqual(reviewItems("题目\n二\n9"), []);
});

test("高分也核对列名中可疑的断开、粘连及数字首字母", () => {
  for (const [text, target] of [
    ["SELECT course id, credit FROM Schedule", "course id"],
    ["SELECT x, parcel code FROM Box", "parcel code"],
    ["SELECT list_price FROM Bill\nWHERE 1ist_price >= 2100", "1ist_price"],
    ["SELECT 0rder_no FROM Ship", "0rder_no"],
    ["SELECT batch_id FROM T\nGROUP BY batchid", "batchid"],
    ["SELECT user_key FROM T\nWHERE userkey = 1", "userkey"],
  ]) assert.equal(reviewItems(text)[0]?.target, target, text);
  for (const text of [
    "SELECT id AS code, price total FROM t WHERE id = 1e3",
    "SELECT 'course id', count(*) FROM t -- WHERE 1ist_price = 2",
    "SELECT DISTINCT id FROM t", "SELECT user_id FROM t; SELECT userid FROM u",
    "SELECT `course id` FROM t", "SELECT 1e3, 0xCAFE FROM t",
    "“每组至少10条记录，使用______子句。” HAVING.",
  ]) assert.deepEqual(reviewItems(text), [], text);
});

test("同一语句内分组列错一字或表名前的关键字受损需核对", () => {
  for (const [text, target] of [
    ["SELECT dock_id, dock_name FROlu Dock", "FROlu"],
    ["SELECT parcel_id, COUNT(*)\nFROM Parcel GROUP BY parcal_id", "parcal_id"],
    ["SELECT avg_load, COUNT(*) FROM Meter\nGROUP BY avg_l0ad", "avg_l0ad"],
    ["INSERT INJO Station VALUES", "INJO"],
  ]) assert.equal(reviewItems(text)[0]?.target, target, text);
  for (const text of [
    "SELECT dock_id, dock_name FROM Dock", "SELECT fruit, price FROM list",
    "SELECT unit_id, COUNT(*) FROM Warehouse GROUP BY unit_id",
    "SELECT truck_id, COUNT(*) FROM t GROUP BY truck_id, track_id",
    "SELECT stock_id, COUNT(*) FROM t;\nSELECT COUNT(*) FROM u GROUP BY stack_id",
    "SELECT abc_id AS xyz_id, COUNT(*) FROM t GROUP BY xyz_id",
    "SELECT 'field FROMm XYZ' AS title", "INSERT INTO Station VALUES",
  ]) assert.deepEqual(reviewItems(text), [], text);
});

test("表名粘连、单列下划线前的空格需复核，保留单独别名和普通单词", () => {
  assert.equal(reviewItems("SELECT trip _no, fee FROM Bus")[0]?.target, "trip _no");
  assert.equal(reviewItems("SELECT fee\nFROMBills\nWHERE fee>10")[0]?.target, "FROMBills");
  for (const text of ["SELECT trip AS _no FROM Bus", "SELECT t, _no FROM t", "FROMage", "SELECT fee FROM t\nFROMage"])
    assert.deepEqual(reviewItems(text), []);
});

test("比较末尾与换行数据一起核对，不拦截数字、字符串或正常换行", () => {
  for (const [text, target] of [
    ["AND row_id =\nL", "L"],
    ["WHERE cost>100\n8\nAND seq =", "AND seq ="],
    ["WHERE seats\n<>\n35\nORprice\n<= 30", "ORprice"],
  ]) assert.equal(reviewItems(text)[0]?.target, target, text);
  for (const text of [
    "AND row_id =\n7", "WHERE high =\nlow", "WHERE flag = 'L'", "WHERE flag =\n'L'",
    "SELECT ORprice FROM t", "ORDER BY price", "WHERE x = 9\nOR price\n>= 8",
  ]) assert.deepEqual(reviewItems(text), [], text);
});

test("表名区分普通三位编号和连续竖笔，保留 SQL 原值", () => {
  for (const t of ["Ri110", "Mi120", "Ai199", "Mill58", "Line115", "abc_1103"]) {
    assert.deepEqual(reviewItems("SELECT k FROM " + t), [], t);
  }
  for (const t of ["Ha1161","We1142","Til140","Fi1129"]) {
    assert.equal(reviewItems("SELECT k FROM " + t)[0]?.target,t);
  }
});

test("只放过行文和分数对应的高分纯编号，保留 lI 连写的提醒", () => {
  const hints = (t,score,text=t) => reviewItems("FROM "+t,[{text:"FROM "+text,score}]);
  assert.deepEqual(hints("Shop1120",.994), []);
  for (const t of ["Foo1100", "Ma1150"]) {
    assert.equal(hints(t,.92)[0]?.target,t);
    assert.equal(hints(t,.999,"Other")[0]?.target,t);
    assert.equal(hints(t,1.1)[0]?.target,t);
  }
  for (const t of ["CalI43","Roll145"]) assert.equal(hints(t,.999)[0]?.target,t);
  for (const t of ["Ball30", "SQLII32", "clientI5"]) assert.deepEqual(hints(t,.91), []);
});

test("同类疑点有数量上限，重复调用不串题", () => {
  const text = "x>二99\n".repeat(200);
  assert.ok(ocrReviewHints(text).length <= 4);
  assert.deepEqual(ocrReviewHints(text), ocrReviewHints(text));
  assert.deepEqual(ocrReviewHints("x>=99"), []);
});

test("条件字段与短后缀分成两行时，回看原文，不误报正常运算与关键字", () => {
  const sql = "SELECT item, rate\nK\nFROM prices\nWHERE item = 2\nAND rate\nK\n>=\n90";
  const h = reviewItems(sql)[0];
  assert.equal(h?.row, 5);
  assert.equal(h?.target, "rate");
  assert.match(h?.title, /字段间隔.*rate.*K/);
  for (const s of ["WHERE rate\n>=\n90", "WHERE item\nIS\nNULL", "WHERE NOT\nK\n= 2",
    "SELECT item, rate\nK\nFROM prices\nWHERE rate > 0", "WHERE a\nOR\nb > 0", "WHERE flag\nIN\n(1, 2)"])
    assert.deepEqual(reviewItems(s), [], s);
});

test("带长数字后缀的表名使用同一行分数，仍检查连写的竖笔和低分行", () => {
  const hints = (word, score) => reviewItems("FROM "+word, [{text:"FROM "+word,score}]);
  assert.deepEqual(hints("Pool1126",.99), []);
  assert.equal(hints("Pool1126",.90)[0]?.target,"Pool1126");
  assert.equal(hints("Shell1126",.99)[0]?.target,"Shell1126");
  assert.equal(hints("Cal145",.99)[0]?.target,"Cal145");
  assert.equal(hints("CalI43",.99)[0]?.target,"CalI43");
});

test("同一查询的短列名提供首位形近字证据，数字常量和其他语句不参与", () => {
  for (const [name, broken] of [["level","1evel"],["owner","0wner"],["item","1tem"]]) {
    const hint = reviewItems("SELECT qty, "+name+" FROM t\nWHERE qty=3 OR "+broken+" = 7")[0];
    assert.equal(hint?.row, 2);
    assert.equal(hint?.target, broken);
    assert.match(hint?.title, /字段首字符/);
  }
  for (const s of ["SELECT level FROM t;\nSELECT id FROM t WHERE 1evel=4",
    "SELECT list FROM t WHERE 1ist2=1", "SELECT ie12 FROM t WHERE 1e12=4",
    "SELECT oxcd FROM t WHERE 0xcd=7", "SELECT owner FROM t WHERE tag='OR 0wner=7'",
    "SELECT score FROM t WHERE 1evel=3", "SELECT item FROM t WHERE item=3"])
    assert.deepEqual(reviewItems(s), [], s);
});

test("逗号后独占两行的字段按实际行号定位，只接受条件中对应的完整列名", () => {
  const sql = "SELECT type,\nwidth\nm\nFROM Goods\nWHERE width_m > 6";
  const hint = reviewItems(sql)[0];
  assert.equal(hint?.row, 2);
  assert.equal(hint?.target, "width");
  assert.match(hint?.title, /下划线/);
  assert.deepEqual(reviewItems(sql.replace("width_m", "width")), []);
  assert.deepEqual(reviewItems(sql.replace("m\nFROM", "m;\nFROM")), []);
});

test("高分也核对残缺连接词，忽略注释、字符串和合法条件", () => {
  for (const text of ["WHEREcost>=350 AD cnt=4", "WHERE distance=9 0R distance<5", "WHERE price=9 ANO stock>0"]) {
    const hints = reviewItems(text, [{ text, score: .997 }]);
    assert.match(hints.map(x => x.title).join(), /条件连接词/);
  }
  for (const text of ["WHERE cost>=350 AND cnt=4", "WHERE ad=3 OR cnt<6", "WHERE code='fee=3 AD qty=1'",
    "WHERE col=3 -- rate=8 AD col=9", "SELECT x=9 AD y=4", "WHERE qty BETWEEN 1 AND 4"]) {
    assert.deepEqual(ocrReviewHints(text), [], text);
  }
});

test("提醒异常大小写和条件列末尾重读，保留正常驼峰、缩写和其他语句", () => {
  assert.match(ocrReviewHints("INSERT INTO TRIpBOx VALUES").join(), /表名中的大小写/);
  assert.match(ocrReviewHints("AND book_id\nd <> 5").join(), /字段间隔/);
  assert.match(ocrReviewHints("SELECT price,\nnet\nw\nFROM p\nAND\nnet w\n>\n5").join(), /字段间隔/);
  for (const text of ["INSERT INTO TripBox VALUES", "FROM HTTPServer", "FROM XMLToJSON",
    "FROM URLId", "SELECT 'FROM TRIpBOx'", "WHERE unit_id\nx >= 3", "AND unit_id\n>= 3",
    "WHERE\nname IS\nNULL", "SELECT price AS net FROM p"]) {
    assert.deepEqual(ocrReviewHints(text), [], text);
  }
});

test("高分时比较同一单表查询中的形近列名，定位条件原文", () => {
  for (const [name, other] of [["area_O","area_0"],["mark_I","mark_1"],["plan_l","plan_1"],
    ["b0x_id","box_id"],["rate_S","rate_5"],["item_B","item_8"]]) {
    const text = "SELECT " + name + ", total\nFROM Sales\nWHERE " + other + " >= 7";
    const hint = reviewItems(text, text.split("\n").map(text => ({text,score:.989})))[0];
    assert.equal(hint?.target, other, text);
    assert.equal(hint?.row, 3);
    assert.ok(hint.title.includes(name));
  }
  for (const text of [
    "SELECT area_O, area_0 FROM t WHERE area_0 = 2", "SELECT area_O AS a FROM t WHERE area_0 = 2",
    "SELECT area_O FROM x JOIN y ON x.id=y.id WHERE area_0=4",
    "SELECT area_O FROM x; SELECT price FROM y WHERE area_0 > 7",
    "SELECT area_O FROM x WHERE name='AND area_0>7' -- AND area_0>7",
    "SELECT area_O FROM x WHERE area_2>8", "SELECT area_O FROM x WHERE area_O>4",
    "SELECT area_O FROM x WHERE x_id IN (SELECT x_id FROM y WHERE area_0=2)",
    "SELECT area_O FROM x /* WHERE area_0=2 */", "SELECT price, item FROM t WHERE price=1"
  ]) assert.deepEqual(reviewItems(text), [], text);
});

test("两列被读成同一编号时提示重复，独立且清晰的字母数字后缀不强行合并", () => {
  for (const text of ["SELECT pass_1, pass_1 FROM Gate WHERE pass_1=1",
    "SELECT part_O, part_O\nFROM t\nWHERE part_O>9"]) {
    assert.match(ocrReviewHints(text).join(" "),/重复列名/);
  }
  for (const text of ["SELECT code_B, weight\nFROM box\nWHERE code_8 = 10",
    "SELECT key_S, quantity\nFROM bin\nWHERE key_5 = 7"]) {
    const lines = text.split("\n").map((text,i)=>({text,score:i===0 ? .999 : .96}));
    assert.deepEqual(reviewItems(text,lines),[]);
    assert.match(reviewItems(text,[lines[0],lines[1],{text:"other",score:.98}])[0]?.title,/形近字段/);
  }
  for (const text of ["SELECT cost, cost FROM t", "SELECT part_2, part_2 FROM x",
    "SELECT key_1, key_l FROM x WHERE key_1=7", "SELECT t.user_1, s.user_1 FROM x"]) {
    assert.deepEqual(reviewItems(text), []);
  }
});

test("条件中单独的小写 o 同时有列名和行分数支持才提示", () => {
  const sql = "SELECT dock_o, price\nFROM Market\nWHERE dock_o>6";
  const rows = sql.split("\n").map(text=>({text,score:.96}));
  assert.equal(reviewItems(sql,rows)[0]?.target,"dock_o");
  assert.deepEqual(reviewItems(sql), []);
  assert.deepEqual(reviewItems(sql,rows.map(v=>({...v,score:.999}))), []);
  assert.deepEqual(reviewItems(sql,rows.map(v=>({...v,text:"other"}))), []);
});

test("合法短后缀只在独立行的两份高分原文都能对齐时放行，词中混入数字仍需复核", () => {
  const text = "SELECT room_O, amount\nFROM Cost\nWHERE room_0>6";
  const rows = text.split("\n").map(text => ({ text, score: .998 }));
  assert.deepEqual(reviewItems(text, rows), []);
  for (const change of [{text:"WHERE area_0>6"}, {score:.94}, {score:1.02}, {score:NaN}]) {
    assert.equal(reviewItems(text, [rows[0],rows[1],{...rows[2],...change}])[0]?.target,"room_0");
  }
  const inline = "SELECT room_O FROM Cost WHERE room_0>6";
  assert.equal(reviewItems(inline, [{ text:inline, score:1 }])[0]?.target, "room_0");
  const mixed = "SELECT price_code\nFROM Cost\nWHERE pr1ce_code>6";
  assert.equal(reviewItems(mixed, mixed.split("\n").map(text => ({text,score:.999})))[0]?.target,"pr1ce_code");
});

test("核对混在表名词干或编号中的字形，不能因为高分放过两根连续的字母竖笔", () => {
  const hints = (name, score=.998, text="FROM "+name) => reviewItems("FROM "+name, [{text,score}]);
  for (const name of ["G1ass22", "Fi1e026", "Track2o", "Build1O23", "Wall154", "ValI43"]) {
    assert.equal(hints(name)[0]?.target, name, name);
  }
  for (const name of ["Build207", "Tool145", "UnitI128", "Table2D", "OAuth2", "Zoo210"]) {
    assert.deepEqual(hints(name), [], name);
  }
  assert.equal(hints("Tool145",.97)[0]?.target,"Tool145");
  assert.equal(hints("Tool145",.999,"FROM Other")[0]?.target,"Tool145");
});

test("高分下的数字断词和同形列冲突需回看，合法区间、常量和分句不受影响", () => {
  const check = text => reviewItems(text, text.split("\n").map(text=>({text,score:.999})));
  for (const text of ["WHERE box 1 > 90", "SELECT rack_O, rack 0 FROM Boxes",
    "SELECT rack_O, rack_0\nFROM Boxes\nWHERE rack_0 = 16\nAND rack_0 > 42",
    "SELECT lane_1, lane_I\nFROM Bin\nWHERE lane_I <= 19"]) {
    assert.ok(check(text).length, text);
  }
  for (const text of ["SELECT rack_O, rack_0 FROM Boxes WHERE rack_0 = 12 OR rack_0 > 22",
    "WHERE box_1 > 90", "SELECT rack_O, rack_0 FROM Boxes WHERE rack_0 > 12 AND rack_0 < 22",
    "SELECT rack_O, rack_0 FROM Boxes WHERE rack_O = 16 AND rack_0 > 42",
    "SELECT DISTINCT 1 FROM Boxes", "WHERE tag = 'box 1 > 90'"]) assert.deepEqual(check(text), [], text);
});

test("形近投影下的矛盾区间和断行后缀要复核，合法区间不提示", () => {
  const sql = "SELECT size_1, size_l FROM Packs WHERE size_1 < 5 ";
  assert.match(ocrReviewHints(sql+"AND size_1 > 10").join(), /形近字段/);
  assert.deepEqual(ocrReviewHints(sql+"AND size_1 > 2"), []);
  assert.deepEqual(ocrReviewHints(sql+"OR size_1 > 10"), []);
  assert.match(ocrReviewHints("SELECT item_O, item\n0\nFROM Bags WHERE item_0 > 5").join(), /字段下划线/);
  assert.deepEqual(ocrReviewHints("SELECT item_O, item\n0\nFROM Bags WHERE price > 5"), []);
});
