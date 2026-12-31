"""复合 SQL 和改写答案以完整上下文与笔迹为依据。"""
import pytest


def reread(text, answers, score=.89, following=None):
    from app.services.ocr_reread import refine_texts

    rows = [(0, text, score)]
    if following:
        rows.append((1, following, .99))
    readings = iter(answers)
    return refine_texts(rows, lambda *_: next(readings))[0]


def test_compound_condition_requires_identical_context():
    old = "WHERE pay = 80 OR pay <= 80"
    new = "WHERE pay = 800 OR pay <= 80"
    votes = [(new, .93)] * 3
    assert reread(old, votes) == new
    assert reread(old, votes[:2] + [(old, .97)]) == old
    for other in ("WHERE pay = 800 OR pay <= 800", "WHERE age = 800 OR pay <= 80",
                  "WHERE pay = 800 AND pay <= 80", "WHERE pay = 8 OR pay <= 80"):
        assert reread(old, [(other, .98)] * 3) == old
    assert reread(old, votes, .98) == old
    assert reread("WHERE a = 1 AND b > 3", [("WHERE a >= 1 AND b > 3", .96)] * 3, .7) == (
        "WHERE a >= 1 AND b > 3")
    assert reread("WHERE a = '1' AND b > 3", votes) == "WHERE a = '1' AND b > 3"


def test_recovers_damaged_statement_only_with_high_scoring_crops():
    old, new = "ISN OU SET", "INSERT INTO Members VALUES"
    votes = [(new, .96)] * 3
    assert reread(old, votes, .6, "('X01', 45);") == new
    assert reread(old, votes, .6) == old
    assert reread(old, votes[:2] + [(new.replace("Members", "Teams"), .97)], .6, "('A');") == old
    assert reread("HAUING SUM(n) > 4", [("HAVING SUM(n)>4", .94)]*3) == "HAVING SUM(n) > 4"
    assert reread("HAUING SUM(n) > 4", [("HAVING SUM(n)>5", .94)]*3) == "HAUING SUM(n) > 4"


def test_rejoined_condition_has_context_and_does_not_change_literals():
    from app.services.ocr_layout import restore_sql

    lines = ["WHEREprice > 200 AND a=3", "WHERE price > 1", "GROUP BY dept", "HAVINGCOUNT(x)>4"]
    assert restore_sql(lines) == ["WHERE price > 200 AND a=3", lines[1], lines[2], "HAVING COUNT(x)>4"]
    for line in ["WHEREprice=200", "HAVINGCOUNT(x)>4", "SELECT 'WHEREprice > 2'", "SELECT a-b FROM T"]:
        assert restore_sql([line]) == [line]


def test_strike_needs_visible_ink_and_a_replacement():
    np = pytest.importorskip("numpy")
    from app.services.ocr_layout import visible_answers

    gray = np.full((80, 300), 255, np.uint8)
    box = [(0, 0), (280, 0), (280, 60), (0, 60)]
    row = [box, "WHERE HAVING", .93]
    assert visible_answers([row], gray, .75) == [row]
    gray[30:35, 4:123] = 0
    assert visible_answers([row], gray, .75)[0][1] == "HAVING"
    gray[30:35, :] = 0
    assert visible_answers([row], gray, .75) == [row]
    assert visible_answers([[box, "WHERE", .95]], gray, .75)[0][1] == "WHERE"

def test_field_hyphen_needs_two_matching_baseline_strokes():
    np = pytest.importorskip("numpy")
    pytest.importorskip("cv2")
    from app.services.ocr_layout import visible_answers

    text = "SELECT meter_key, meter-name FROM Meter"
    row = [[(0, 0), (800, 0), (800, 60), (0, 60)], text, .94]
    gray = np.full((60, 800), 250, np.uint8)
    for pos in (text.index("_"), text.index("-")):
        x = round(800 * (pos + .5) / len(text))
        gray[20:44, x-25:x-15] = 0
        gray[40:44, x-9:x+9] = 0
    assert visible_answers([row], gray, .75)[0][1] == text.replace("-", "_")
    gray[40:44, x-9:x+9] = 250
    gray[28:32, x-9:x+9] = 0
    assert visible_answers([row], gray, .75)[0][1] == text
    assert visible_answers([[row[0], "SELECT cost-tax FROM OrderItem", .98]], gray, .75)[0][1] == (
        "SELECT cost-tax FROM OrderItem")

def test_unreadable_long_line_needs_two_consistent_readings_and_keeps_score():
    from app.services.ocr_reread import recover_rows

    box = [[0, 0], [640, 10], [640, 72], [0, 62]]
    items = [(box, "S", .38), (box, "bad", .59), (box, "SELECT ok FROM t", .97)]
    select = "SELECT demo_id, demo_name FROM Demo"
    cond = "WHERE a >= 100 AND b = 2"
    reads = iter([(select, .95), (select, .94), (cond, .92), (cond, .97)])
    out = recover_rows(items, lambda *_: next(reads))
    assert [v[1] for v in out] == [select, cond, items[-1][1]]
    assert [v[2] for v in out] == [.38, .59, .97]
    for dissent in ((select, .4), ("SELECT other FROM T", .98)):
        reads = iter([(select, .93), dissent])
        assert recover_rows(items[:1], lambda *_: next(reads)) == []
    assert recover_rows(items[1:], lambda *_: ("普通文字", .98)) == items[1:]


def test_glued_filter_only_repairs_operator_on_three_perspective_votes():
    old = "WHERErate = 15 OR rate = 5"
    new = "WHERE rate = 15 OR rate <= 5"
    assert reread(old, [(new, .95)] * 3, .93) == new
    assert reread(old, [(new, .95)] * 2 + [(old, .96)], .93) == old
    assert reread(old, [(new.replace("5", "6"), .98)] * 3, .93) == old
    assert reread(old, [(new, .95)] * 3, .99) == old


def test_weak_retries_are_bounded_and_skip_narrow_regions():
    from app.services.ocr_reread import recover_rows

    calls = []
    rows = [([[0, 0], [12, 0], [12, 30], [0, 30]], "x", .4)]
    rows += [([[0, 0], [520, 0], [520, 50], [0, 50]], "y", .3)] * 20

    def fail(*args):
        calls.append(args)
        raise ValueError("private")

    assert recover_rows(rows, fail) == []
    assert len(calls) == 2 and all(box == rows[1][0] for box, _ in calls)
