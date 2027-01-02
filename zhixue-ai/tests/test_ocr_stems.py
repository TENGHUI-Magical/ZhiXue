"""只用人造笔画，验证局部模型与整行复读必须共同支持一次替换。"""
import pytest

from app.services.ocr_reread import refine_texts

np = pytest.importorskip("numpy")
pytest.importorskip("cv2")


def strokes(two=False, digit=False):
    # 字母有平顶，数字有斜挑，大写 I 上下对称。前面的关键字故意粘连。
    p = np.full((32, 210 if two else 190), 246, np.uint8)
    p[6:24, 3:74] = 40
    for x in range(94, p.shape[1], 20):
        p[7:25, x:x+11] = 22
    for x in (134, 154) if two else (134,):
        p[:, x:x+11] = 246
        p[5:25, x+5:x+8] = 16
        p[23:25, x:x+11] = 16
        if digit:
            for j in range(6):
                p[9-j//2:11-j//2, x+j] = 16
        else:
            p[5:7, x+1:x+8] = 16
    return p


def run(p, text, candidate, score=.98):
    w = p.shape[1]
    box = [[0, 0], [w, 0], [w, 32], [0, 32]]
    return refine_texts([(box, text, .99)], lambda *_: (candidate, score), p)[0]


@pytest.mark.parametrize(("old", "target", "two"), [
    ("FROM Pu183", "FROM Pul83", False),
    ("JOIN Pu1183", "JOIN Pull83", True),
    ("INTO PuI83", "INTO Pul83", False),
])
def test_stem_model_aligns_table_even_if_other_words_touch(old, target, two):
    pixels = strokes(two)
    assert run(pixels, old, target) == target
    assert run(strokes(two, digit=True), old, target) == old
    assert run(pixels, old, target, .6) == old
    assert run(pixels, old, target.replace("83", "82")) == old
    assert run(pixels, old, target.replace("Pu", "Ru")) == old


def test_do_not_infer_from_single_line_or_ambiguous_shape():
    original = "FROM Pu183"
    p = strokes()
    assert run(p, original, original) == original
    p[5:7, 134:145] = 16
    assert run(p, original, "FROM Pul83") == original
    p[:, 134:145] = 246
    p[5:25, 139:142] = 16
    assert run(p, original, "FROM Pul83") == original
    for other in ["FROM 'Pu183'", "FROM Pu183 AS a", "WHERE Pu183", "FROM Pu183 --", "FROM Pu18"]:
        assert run(strokes(), other, other.replace("Pu1", "Pul")) == other


def test_adjacent_stems_need_local_consensus_without_changing_real_suffix():
    p = strokes(two=True)
    original = "FROM Pul183"
    full = [[0, 0], [210, 0], [210, 32], [0, 32]]

    def check(gray, *, second="Pull", first="Pull", score=.98, whole=original):
        def read(box, variant):
            if box == full:
                return whole, .99
            return (first if variant == "original" else second), score

        return refine_texts([(full, original, .98)], read, gray)[0]

    assert check(p) == "FROM Pull83"
    assert check(p, second="Pul1") == original
    assert check(p, score=.90) == original
    assert check(p, whole="FROM Pull84") == original
    p[:, 154:165] = strokes(two=True, digit=True)[:, 154:165]
    assert check(p) == original


def test_header_needs_separate_identifier_and_three_identical_case_reads():
    p = np.full((36, 310), 245, np.uint8)
    for left, width in [(6, 60), (82, 44), (152, 65), (240, 60)]:
        p[9:27, left:left+width] = 30
    full = [[0, 0], [310, 0], [310, 36], [0, 36]]
    text = "INSERT INTO HiveROw VALUES"
    target = "INSERT INTO HiveRow VALUES"

    def check(original=text, first="HiveRow", score=.97, pixels=p, confidence=.91):
        def read(box, variant):
            if box == full:
                return text, .96
            assert 144 <= box[0][0] <= 151 and 217 < box[1][0] <= 225
            return (first if variant == "original" else "HiveRow"), score

        return refine_texts([(full, original, confidence), (full, "('A0', 'b1')", .96)], read, pixels)

    assert check() == [target, "('A0', 'b1')"]
    assert check("ORIGINAL IMAGE", confidence=.61)[0] == target
    assert check(confidence=.99)[0] == text
    assert check(first="HiveROw")[0] == text
    assert check(first="HiveR0w")[0] == text
    assert check(score=.80)[0] == text
    assert check(pixels=None)[0] == text
    for value in ["INSERT INTO 'HiveROw' VALUES", "INSERT INTO HiveR0w VALUES",
                  "INSERT INTO HiveROW VALUES", "INSERT INTO HiveROw VALUES('A0')"]:
        assert check(value)[0] == value
    p[9:27, 125:152] = 30
    assert check()[0] == text


@pytest.mark.parametrize(("line", "source", "target"), [
    ("SELECT code, price, f1oor_no FROM Zone", "f1oor_no", "floor_no"),
    ("SELECT item, s0il_id", "s0il_id", "soil_id"),
    ("WHERE id = 3 AND bIll_no = 81", "bIll_no", "bill_no"),
    ("SELECT shop_id, zone__id", "zone__id", "zone_id"),
    ("SELECT shop_id, shopitem_id", "shopitem_id", "shop_item_id"),
])
def test_second_field_requires_a_unique_witness_and_matching_context(line, source, target):
    revised = line.replace(source, target)
    rows = [(0, "ORDER BY " + target, .99), (1, line, .97)]

    def run(items, second):
        return refine_texts(items, lambda _, v: (revised if v == "narrow" else second, .99))[-1]

    assert run(rows, revised) == revised
    assert run(rows, revised + "2") == line
    assert run(rows[1:], revised) == line
    assert run([(0, "WHERE x = '" + target + "'", .98), rows[1]], revised) == line


def test_never_collapse_two_columns_of_the_same_projection():
    line = "SELECT cell_id, cel1_id"
    assert refine_texts([(0, line, .94)], lambda *_: ("SELECT cell_id, cell_id", .99)) == [line]


def test_top_bar_letter_without_foot_needs_two_prefix_reads():
    p = strokes()
    p[:,134:145] = 246
    p[4:26,140:143] = 20
    p[4:6,134:143] = 20
    box = [[0,0],[190,0],[190,32],[0,32]]
    text = "FROM Du183"

    def run_local(answer):
        def read(crop, variant):
            if crop == box:
                return text, .99
            return ("Dul" if variant == "original" else answer), .98
        return refine_texts([(box, text, .97)], read, p)[0]

    assert run_local("Dul") == "FROM Dul83"
    assert run_local("Du1") == text
    assert run_local("Dal") == text


def test_round_letter_uses_page_examples_and_keeps_distinct_real_fields():
    lines = ["SELECT level_O, abc", "FROM Orders", "WHERE level_0 = 13", "AND rate < 90"]

    def check(visible, include_digit=True, **options):
        pixels = np.full((120, 440), 251, np.uint8)
        items = []
        for i, text in enumerate(lines):
            y = i*30
            if i == 3 and not include_digit:
                break
            compact = text.replace(" ", "")
            for j, c in enumerate(compact):
                x = 5 + j*19
                if i in (0, 2) and compact[j-1:j] == "_":
                    c = visible[i//2]
                if i == 1 and j == 8:
                    c = options.get("table", c)
                pixels[y+4:y+25,x:x+13] = 20
                if c in "O0":
                    pixels[y+7:y+22,x+3:x+10] = 251
                    if c == "0" and not options.get("identical"):
                        pixels[y+7:y+22,x+5:x+8] = 20
            right = len(compact)*19 + 2
            items.append(([[0, y], [right, y], [right, y+30], [0, y+30]], text, .98))
        return refine_texts(items, lambda *_: (options.get("read", ""), .99), pixels)

    assert check("OO")[2] == "WHERE level_O = 13"
    assert check("00")[0] == "SELECT level_0, abc"
    assert check("O0") == lines
    assert check("OO", include_digit=False) == lines[:3]
    assert check("OO", identical=True) == lines
    assert check("00", identical=True, read="SELECT level_0, abc")[0] == "SELECT level_0, abc"
    assert check("O0", read="SELECT level_0, abc") == lines
    # 两行读成相同拼写也可能同时读错，只有两处墨迹和同页的两类参照都充分时才还原。
    lines[0] = "SELECT level_0, abc"
    assert check("OO")[:3] == ["SELECT level_O, abc", "FROM Orders", "WHERE level_O = 13"]
    assert check("00") == lines
    assert check("OO", include_digit=False) == lines[:3]
    assert check("OO", identical=True) == lines
    assert check("0O")[2] == "WHERE level_O = 13"
    lines[0] = "SELECT level_0, level_O"
    assert check("OO") == lines
    lines[0] = "SELECT level_O, abc"
    lines[1] = "FROM Line032"
    assert check("O0", table="O")[1] == "FROM LineO32"
    assert check("O0", table="0")[1] == lines[1]
    assert check("O0", table="O", include_digit=False)[1] == lines[1]
    lines[1] = "FROM LineO32"
    assert check("O0", table="0")[1] == "FROM Line032"
    assert check("O0", table="O")[1] == lines[1]
    lines[1] = "FROM Orders"
    lines[0] = "SELECT level_O, level_0"
    assert check("00") == lines
    assert check("OO") == lines
    lines[:3] = ["SELECT till_id, price", "FROM Store", "WHERE til1_id = 15"]
    corrected = "WHERE till_id = 15"
    assert check("ll", read=corrected)[2] == corrected
    assert check("ll", read="WHERE till_id = 16") == lines


def test_confident_local_table_avoids_unused_whole_line_segmentation(monkeypatch):
    from app.services import ocr_regions

    def unused(*args):
        pytest.fail("局部判定已充分，且不存在 il 连笔候选")

    monkeypatch.setattr(ocr_regions, "_flat_stems", unused)
    assert run(strokes(), "FROM Pu183", "FROM Pul83") == "FROM Pul83"
