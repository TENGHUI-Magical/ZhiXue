"""按原始键和答案校验题库，避免先归一化再验收。"""
import json
from itertools import permutations, product

from csv_to_sql import Q_HEADER, read_csv, sql_str
from test_validate_content_rules import ChapterRuleTestBase, vc


class ContentProperties(ChapterRuleTestBase):
    def validate(self, kind, keys, answer):
        vc.errors.clear()
        vc.warnings.clear()
        _, path = self.write_chapter(["concept"], [{
            "qtype": kind, "answerText": answer,
            "optionsJson": json.dumps([{"key": key, "text": f"选项{i}"} for i, key in enumerate(keys)])
        }, {"qtype": "综合"}])
        vc.load_questions(path, {"KP8001"}, strict=True)
        return list(vc.errors)

    def test_multiline_answers_keep_the_same_sql_across_line_endings(self):
        # CSV 字段中的换行不能在 Windows 写入 SQL 时重复转义。保留空行、缩进和引号。
        for parts in (["SELECT name", "  FROM student;"], ["第一行", "", "  第二行"], ["'文本'", "末行"]):
            for ending in ("\n", "\r\n", "\r"):
                with self.subTest(parts=parts, ending=repr(ending)):
                    _, path = self.write_chapter(["concept"], [{
                        "qtype": "综合", "answerText": ending.join(parts)
                    }])
                    saved = read_csv(path, Q_HEADER)[0]["answerText"]
                    self.assertEqual(saved, "\n".join(parts))
                    self.assertEqual(sql_str(saved), "'" + "\n".join(parts).replace("'", "''") + "'")

    def test_non_choice_types_reject_options_and_accept_plain_text(self):
        for kind, size in product(("填空", "简答", "综合", "编程"), range(5)):
            with self.subTest(kind=kind, size=size):
                errors = self.validate(kind, "ABCD"[:size], "参考答案")
                if size:
                    self.assertTrue(any(f"{kind}题不应提供选项" in e for e in errors), errors)
                else:
                    self.assertEqual(errors, [])

    def test_choice_key_case_and_uniqueness_survive_all_permutations(self):
        for kind, answer in [("单选", "A"), ("多选", "AC")]:
            for keys in permutations("ABCD"):
                with self.subTest(kind=kind, keys=keys):
                    self.assertFalse(self.validate(kind, keys, answer))
                    for i in range(4):
                        changed = list(keys)
                        changed[i] = keys[i].lower()
                        self.assertTrue(self.validate(kind, changed, answer))
                        changed[i] = keys[(i+1) % 4]
                        self.assertTrue(self.validate(kind, changed, answer))

    def test_multiple_answers_are_distinct_uppercase_keys_from_the_question(self):
        for length in range(1, 4):
            for keys in product("ABCXb,", repeat=length):
                answer = "".join(keys)
                valid = len(set(keys)) == length and length >= 2 and set(keys) <= set("ABCD")
                with self.subTest(answer=answer):
                    self.assertEqual(not self.validate("多选", "ABCD", answer), valid)

    def test_judge_only_accepts_corresponding_answer_and_option_counts(self):
        for size, answer in product(range(6), ("T", "F", "是", "否", "对", "错", "0", "1", "A")):
            with self.subTest(size=size, answer=answer):
                valid = size in (0, 2) and answer in ("T", "F", "是", "否", "对", "错")
                self.assertEqual(not self.validate("判断", "ABCDEF"[:size], answer), valid)
