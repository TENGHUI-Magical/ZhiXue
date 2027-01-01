"""只按墨迹、上下文及局部复读修复 SQL，不用题库纠错。"""
import pytest


def line(text, width=400, height=40, x=0, y=0, score=.96):
    return [[[x, y], [x+width, y], [x+width, y+height], [x, y+height]], text, score]


def paper():
    np = pytest.importorskip("numpy")
    pytest.importorskip("cv2")
    return np.full((120, 640), 245, np.uint8)


def test_baseline_mark_below_box_but_not_alias_minus_or_rule():
    from app.services.ocr_layout import visible_answers

    text = "SELECT flight no, gate"
    width = len(text)*20
    row = line(text, width, 30)
    x = text.index(" no")*20
    pixels = paper()
    pixels[8:25, x-17:x-3] = 10
    pixels[8:25, x+23:x+37] = 10
    for y, start, end in [(14, x, x+19), (32, 0, width), (31, x+30, x+48)]:
        sample = pixels.copy()
        sample[y:y+2, start:end] = 0
        assert visible_answers([row], sample, .75) == [row]
    pixels[32:34, x:x+19] = 0
    assert visible_answers([row], pixels, .75)[0] == line("SELECT flight_no, gate", width, 30)
    for other in ["SELECT 'flight no', gate", "SELECT flight-no, gate", "SELECT flight AS no"]:
        original = line(other, width, 30)
        assert visible_answers([original], pixels, .75) == [original]


def test_separate_operator_boxes_do_not_jump_over_the_previous_field():
    from app.services.ocr_layout import reading_order

    left = line("AND term", 147, 28, 114, 243)
    op = line("=", 40, 19, 251, 247)
    number = line("1", 21, 25, 300, 244)
    lower = line("OR amount", 160, 24, 110, 268)
    assert reading_order([op, number, lower, left]) == [left, op, number, lower]
    other = line("=", 40, 20, 251, 291)
    assert reading_order([other, left]) == [left, other]


def test_identifier_needs_another_spelling_and_two_matching_image_votes():
    from app.services.ocr_reread import refine_texts

    rows = [line("SELECT label_id, zone_code FROM Hub"), line("WHERE 1abel_id >= 120", score=.99)]
    corrected = "WHERE label_id >= 120"
    def result(items, first, second):
        reads = iter([first, second])
        return refine_texts(items, lambda *_: next(reads))[-1]

    ok = (corrected, .99)
    assert result(rows, ok, ok) == corrected
    for bad in [(corrected, .68), ("WHERE label_id >= 12", .99), ("WHERE 1abel_id >= 120", .98)]:
        assert result(rows, ok, bad) == rows[-1][1]
    assert result(rows[1:], ok, ok) == rows[-1][1]
    glued = [rows[0], line("GROUP BY zonecode")]
    assert result(glued, ("GROUP BY zone_code", .99), ("GROUP BY zone_code", .98)) == "GROUP BY zone_code"
    assert result([line("SELECT zonecode, zone_code FROM Hub")], ok, ok) == "SELECT zonecode, zone_code FROM Hub"


def test_clause_boundaries_require_syntax_and_preserve_data():
    from app.services.ocr_layout import restore_sql

    assert restore_sql(["SELECT parcel_id", "FROMarchive_42", "GROUP BY parcel_id"]) == [
        "SELECT parcel_id", "FROM archive_42", "GROUP BY parcel_id"]
    assert restore_sql(["SELECT depot_id, COUNT(*)", "FROM TripGROUP BY depot_id", "HAVINGCOUNT(*)>4"]) == [
        "SELECT depot_id, COUNT(*)", "FROM Trip GROUP BY depot_id", "HAVING COUNT(*)>4"]
    assert restore_sql(["INSERT INTORouteLogVALUES", "('S76', 2);"]) == ["INSERT INTO RouteLog VALUES", "('S76', 2);"]
    for lines in [["SELECT 'FROMarchive_42'"], ["FROMage_id = 24"], ["FROM TripGROUP BY x"],
                  ["INSERT INTORouteLogVALUES"], ["SELECT a FROM b", "FROMage_id"], ["-- FROM TripGROUP BY a"]]:
        assert restore_sql(lines) == lines


@pytest.mark.parametrize("text", ["WHEREHAVING", "WHERHAVING"])
def test_glued_keyword_requires_local_crossing(text):
    from app.services.ocr_layout import visible_answers

    row = line(text, 320, 60)
    image = paper()
    assert visible_answers([row], image, .75) == [row]
    image[29:33, :] = 0
    assert visible_answers([row], image, .75) == [row]
    image[29:33, 142:] = 245
    assert visible_answers([row], image, .75)[0][1] == "HAVING"
    low = line(text, 320, 60, score=.59)
    assert visible_answers([low], image, .75) == [low]


def test_partial_group_correction_requires_strike_over_old_word_only():
    from app.services.ocr_layout import visible_answers

    row = line("FROM T GROUP BY metar meter_id", 600, 60)
    gray = paper()
    for x in range(326, 419, 12):
        gray[12:46, x:x+3] = 0
    assert visible_answers([row], gray, .75) == [row]
    gray[29:32, 320:424] = 0
    assert visible_answers([row], gray, .75)[0][1] == "FROM T GROUP BY meter_id"
    gray[29:32, :] = 0
    assert visible_answers([row], gray, .75) == [row]


def test_restarted_insert_requires_struck_prefix_and_aligned_new_tuple():
    from app.services.ocr_layout import visible_answers

    row = line("INSERT INTO Bus VALUES('B17', 'Y7',", 600)
    values = line("('B17','Y7',5);", 260, y=48)
    gray = paper()
    gray[18:21, 380:600] = 0
    assert visible_answers([row, values], gray, .75)[0][1] == "INSERT INTO Bus VALUES"
    for other in [line("('R11','G8',8);", y=48), line("('B17','Y7',5);", y=80),
                  line("('B17','Y7',5);", y=48, score=.5)]:
        assert visible_answers([row, other], gray, .75) == [row, other]
    gray[18:21, :] = 0
    assert visible_answers([row, values], gray, .75) == [row, values]


def test_gently_sloped_sibling_separators_require_matching_ink_levels():
    from app.services.ocr_layout import visible_answers

    text = "SELECT motel_id, motel-type FROM Motel"
    row = line(text, 608, 70)
    image = paper()
    for mark in ("_", "-"):
        x = 16*text.index(mark)
        image[24:52, x-15:x-4] = 20
        for i in range(16):
            image[49-i//3:52-i//3, x+i] = 20
    assert visible_answers([row], image, .75)[0][1] == text.replace("-", "_")
    image[40:54, x:x+16] = 245
    image[29:31, x:x+16] = 0
    assert visible_answers([row], image, .75) == [row]


def test_field_dash_requires_matching_group_and_baseline():
    from app.services.ocr_layout import visible_answers

    a = line("SELECT route-id, COUNT(*)", 500, 60)
    b = line("FROM Ride GROUP BY route_id", y=65)
    image = paper()
    image[20:45, 220:235] = 0
    image[41:44, 240:258] = 0
    assert visible_answers([a, b], image, .75)[0][1] == "SELECT route_id, COUNT(*)"
    assert visible_answers([a], image, .75) == [a]
    image[41:44, 240:258] = 245
    image[24:27, 240:258] = 0
    assert visible_answers([a, b], image, .75) == [a, b]

def test_numeric_table_suffix_requires_a_low_stroke_and_from_needs_context():
    from app.services.ocr_layout import restore_sql, visible_answers

    image = paper()
    row = line("FROM Staff 32", 260, 30)
    image[8:25, 183:197] = 10
    image[8:25, 223:237] = 10
    assert visible_answers([row], image, .75) == [row]
    image[31:33, 200:219] = 0
    assert visible_answers([row], image, .75)[0][1] == "FROM Staff_32"
    query = ["SELECT day_no", "FROMTrips", "WHERE day_no = 4"]
    assert restore_sql(query) == [query[0], "FROM Trips", query[2]]
    for other in [["FROMTrips"], ["SELECT day_no", "FROMTrips"], ["SELECT * FROM t", "FROMTrips", query[2]]]:
        assert restore_sql(other) == other

def test_isolated_value_with_overlapping_box_stays_after_its_comparison():
    from app.services.ocr_layout import reading_order

    row = line("OR pass_id =", 221, 31, 114, 243)
    tail = line("5", 24, 24, 325, 246)
    assert reading_order([tail, row]) == [row, tail]
    next_row = line("4", 24, 24, 325, 278)
    assert reading_order([next_row, row]) == [row, next_row]


def test_table_number_attaches_only_when_a_faint_baseline_is_visible():
    from app.services.ocr_layout import visible_answers

    gray = paper()
    row = line("FROM Track57", 260, 30)
    gray[8:25, 183:197] = 135
    gray[8:25, 223:237] = 135
    assert visible_answers([row], gray, .75) == [row]
    gray[31:33, 200:219] = 206
    assert visible_answers([row], gray, .75)[0][1] == "FROM Track_57"
    gray[31:33, :] = 206
    assert visible_answers([row], gray, .75) == [row]


def test_glued_logical_operator_needs_a_preceding_numeric_predicate():
    from app.services.ocr_layout import restore_sql

    assert restore_sql(["WHERE x", "<>", "23", "ORrate", "<= 8"]) == [
        "WHERE x", "<>", "23", "OR rate", "<= 8"]
    assert restore_sql(["WHERE id=5", "ANDamount >= 10"]) == ["WHERE id=5", "AND amount >= 10"]
    for lines in [["ORrate", "<= 8"], ["WHERE c=1", "ORDER BY x"], ["SELECT x", "ORder_no = 3"],
                  ["WHERE x=5;", "ANDdate > 9"], ["WHERE x=2", "ANDnote = 'text'"]]:
        assert restore_sql(lines) == lines
