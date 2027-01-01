import pytest

from app.services.ocr_layout import visible_answers
from app.services.ocr_reread import refine_texts

np = pytest.importorskip("numpy")
pytest.importorskip("cv2")


def row(x, right, text, y=0, bottom=30):
    return [[[x,y],[right,y],[right,bottom],[x,bottom]], text, .97]


def recover(items, gray):
    return [r[1] for r in visible_answers(items, gray, .75)]


def test_equals_needs_two_strokes_and_numeric_context():
    gray = np.full((60, 260), 150, np.uint8)
    a, b = row(0,130,"AND rate"), row(171,190,"6")
    sign = row(138,160,"二",9,22)
    gray[11:13,141:157] = 18
    assert recover([a,sign,b],gray) == ["AND rate","二","6"]
    gray[17:19,141:157] = 18
    assert recover([a,sign,b],gray) == ["AND rate","=","6"]
    assert recover([a,b],gray) == ["AND rate =", "6"]
    assert recover([row(0,130,"第二章"),sign,b],gray)[1] == "二"
    assert recover([a,sign,row(171,190,"6",35,57)],gray)[1] == "二"
    gray[13:17,131:136] = 18
    assert recover([a,b],gray) == ["AND rate","6"]


def test_thin_equal_in_wide_gap_requires_both_strokes():
    gray = np.full((48,220),255,np.uint8)
    items = [row(0,120,"OR x"),row(140,162,"二"),row(181,206,"4")]
    gray[13,144:157] = 20
    assert recover(items,gray)[1] == "二"
    gray[17,144:157] = 20
    assert recover(items,gray)[1] == "="


def test_in_suffix_requires_short_ink_and_does_not_change_sql_in():
    gray = np.full((60,350),255,np.uint8)
    gray[9:23,158:167] = 0
    gray[9:23,186:195] = 0
    item = row(0,224,"WHERE count in",0,25)
    assert recover([item],gray)==["WHERE count in"]
    gray[28:30,168:184] = 0
    assert recover([item],gray)==["WHERE count_in"]
    assert recover([row(0,300,"WHERE count IN (3)")],gray)==["WHERE count IN (3)"]


def test_similar_glyph_requires_two_matching_reads_and_unambiguous_context():
    text = "WHERE co1or_id = 8"
    items = [row(0,300,"SELECT color_id"),row(0,300,text)]
    def read(b, v):
        return "WHERE color_id = 8", .99
    assert refine_texts(items,read)[1] == "WHERE color_id = 8"
    assert refine_texts(items,lambda b,v: read(b,v) if v=="narrow" else (text,.99))[1]==text
    assert refine_texts(items[1:],read)[0]==text
    assert refine_texts(items+[row(0,300,"SELECT coIor_id")],read)[1]==text
    assert refine_texts([items[0],row(0,300,"WHERE 'co1or_id' = 8")],read)[1]=="WHERE 'co1or_id' = 8"

def test_table_strokes_need_matching_local_glyphs_and_repeated_reading():
    gray = np.full((30, 200), 255, np.uint8)
    # 十个字形，两个易混位置都画出平顶、长竖、平底。
    for left in range(4, 200, 20):
        gray[5:25,left+5:left+8] = 0
        gray[5:7,left+1:left+8] = 0
        gray[23:25,left:left+13] = 0
    original = "FROM Wa1148"
    sample = [row(0,200,original)]
    def mixed(box, variant):
        return "FROM Wal148", .98
    assert refine_texts(sample, mixed, gray) == ["FROM Wall48"]
    assert refine_texts(sample, mixed, None) == [original]
    assert refine_texts(sample, lambda b,v: (original,.99), gray) == [original]
    assert refine_texts(sample, lambda b,v: ("FROM Wal149",.99), gray) == [original]
    assert refine_texts(sample, lambda b,v: ("FROM Wal148",.63), gray) == [original]
    # 右边数字 1 有斜挑，不能因为左侧是字母就把两个一起替换。
    gray[5:7,145:149] = 255
    gray[7:9,145:149] = 0
    assert refine_texts(sample, mixed, gray) != ["FROM Wall48"]
    assert refine_texts([row(0,200,"FROM 'Wa1148'")],mixed,gray)==["FROM 'Wa1148'"]



def test_repeated_field_needs_two_complete_higher_scoring_reads():
    # 第一个字段可以是真实表列，擅自按照上下文修复另一个字段会改变题意。
    original = "WHERE price = 81 OR pric0 <= 4"
    revised = "WHERE price = 81 OR price <= 4"

    def run(text, second, confidence=.89):
        item = row(0, 280, text)
        item[2] = confidence
        return refine_texts([item], lambda _, kind: (revised if kind == "upright_wide" else second, .95))[0]

    assert run(original, revised) == revised
    assert run(original, revised.replace("OR price", "ORprice")) == revised
    for other in (original, revised.replace("81", "8"), revised.replace("<=", "<"),
                  revised.replace("OR", "AND"), revised.replace("price", "prize")):
        assert run(original, other) == original
    assert run(original, revised, .98) == original
    for text in [original.replace("pric0", "pric1"), original.replace("pric0","prico"),
                 original + " -- 确认", original.replace("price", "pric")]:
        assert run(text, revised) == text


def test_mixed_group_keywords_require_consensus_preserving_both_names():
    line = "FRoM Toll24 GRoUP BY lot_no"
    expected = "FROM Toll24 GROUP BY lot_no"
    item = row(0, 295, line)
    item[2] = .9
    assert refine_texts([item], lambda *_: (expected, .96)) == [expected]
    for other in (expected.replace("24", "2"), expected.replace("lot_no", "lotno"), line):
        assert refine_texts([item], lambda _, kind: (expected if kind == "contrast" else other, .96)) == [line]
    lower = "from Toll24 group by lot_no"
    assert refine_texts([row(0, 260, lower)], lambda *_: (expected, .99)) == [lower]


def test_table_pair_read_checks_pixels_and_preserves_real_numbers():
    text = "FROM Ri182"
    sample = [row(0, 180, text)]
    gray = np.full((30, 180), 255, np.uint8)
    # i 的点与主体分离。候选竖笔比右侧两个数字高两像素。
    for n, x in enumerate(range(4, 180, 20)):
        top = 5 if n in (5, 6) else 7
        gray[top:25, x+5:x+8] = 0
        gray[top:top+2, x+1:x+8] = 0
        gray[23:25, x:x+13] = 0
    gray[7:10, 104:117] = 255
    # 表名末尾的数字 8、2 不应与邻接的平顶竖笔同形。
    gray[7:25, 144:147] = 0
    gray[7:25, 154:157] = 0
    gray[7:11, 164:177] = 0

    def run(pixels, *, second="il", score=.99, original=text):
        def read(b, variant):
            if b[0][0] == 0:
                return original, .99
            assert 96 <= b[0][0] <= 104 and 136 <= b[1][0] <= 144
            return ("il" if variant == "original" else second), score
        return refine_texts([row(0, 180, original)], read, pixels)

    assert run(gray) == ["FROM Ril82"]
    assert run(gray, second="i1") == [text]
    assert run(gray, second="Il") == [text]
    assert run(gray, score=.85) == [text]
    assert run(gray, original="FROM Ri112") == ["FROM Ri112"]
    assert run(gray, original="FROM Ro182") == ["FROM Ro182"]
    same_height = gray.copy()
    same_height[5:25, 124:137] = gray[5:25, 144:157]
    assert run(same_height) == [text]
    no_dot = gray.copy()
    no_dot[5:7, 104:117] = 255
    assert run(no_dot) == [text]
    assert refine_texts(sample, lambda *a: ("il", .99), None) == [text]


@pytest.mark.parametrize(("old", "symbol"), [(">", "<"), ("<", ">")])
def test_isolated_comparison_needs_matching_shape_and_two_whole_reads(old, symbol):
    gray = np.full((72, 245), 255, np.uint8)
    for y in range(-8, 9):
        x = 147 + abs(y) if symbol == "<" else 155 - abs(y)
        gray[15 + y, x:x+3] = 0
    items = [row(2, 129, "AND depth"), row(137, 165, old, 4, 27), row(169, 211, "37")]
    correct = f"AND depth {symbol} 37"

    def run(rows=items, pixels=gray, second=correct, confidence=.99):
        calls = []

        def read(box, variant):
            calls.append((box, variant))
            return (correct if len(calls) == 1 else second), confidence

        result = refine_texts(rows, read, pixels)
        return result, calls

    result, calls = run()
    assert result == ["AND depth", symbol, "37"]
    assert len(calls) == 2 and calls[0][1] != calls[1][1]
    assert all(box[0] == [2, 0] and box[2] == [211, 30] for box, _ in calls)
    for second in (correct.replace("37", "31"), correct.replace("depth", "dept"),
                   correct.replace(symbol, old), correct.replace(symbol, symbol+"=")):
        assert run(second=second)[0][1] == old
    assert run(confidence=.8)[0][1] == old
    assert run(pixels=None)[0][1] == old
    backward = gray.copy()
    backward[:, 137:165] = np.fliplr(gray[:, 137:165])
    assert run(pixels=backward)[1] == []
    extra = gray.copy()
    extra[24:26, 142:159] = 0
    assert run(pixels=extra)[1] == []
    assert run(rows=[*items[:2], row(169, 211, "37", 37, 65)])[1] == []
    assert run(rows=[row(2, 129, "'AND depth"), *items[1:]])[1] == []
    assert run(rows=[items[0], row(137, 165, old+"="), items[2]])[1] == []

def test_clause_crop_needs_two_agreeing_reads_and_preserves_identifiers():
    gray = np.full((40, 320), 250, np.uint8)
    for start, end in [(5, 68), (88, 165), (188, 234), (255, 311)]:
        gray[6:24, start:end] = 25
    text = "SELECT pump_id FRoin Pump7"
    calls = []

    def read(box, variant):
        calls.append((box, variant))
        return "FROM", .91

    assert refine_texts([row(0, 320, text)], read, gray) == ["SELECT pump_id FROM Pump7"]
    assert [v for _, v in calls] == ["original", "scale_tall"]
    assert all(165 < box[0][0] < 190 and 233 < box[1][0] < 255 for box, _ in calls)
    for vote in [("FORM", .99), ("FROM", .45), ("FROM Pump", .97)]:
        def disagree(box, variant):
            return ("FROM", .95) if variant == "original" else vote
        assert refine_texts([row(0, 320, text)], disagree, gray) == [text]
    for other in ["SELECT 'FRoin' AS col", "SELECT FRoin FROM Pump7", "UPDATE pump FRoin Pump7"]:
        assert refine_texts([row(0, 320, other)], read, gray) == [other]
    assert refine_texts([row(0, 320, text)], read, gray * 0) == [text]
