"""只在同一查询条件和两条基线短划同时支持时复核投影列。"""

import pytest

from app.services.ocr_stems import review_identifiers

np = pytest.importorskip("numpy")
pytest.importorskip("cv2")


def sample(column="stock-qty", condition="Stock_qty", mark=66, witness=66, area=True):
    page = np.full((340, 580), 247, np.uint8)
    source = f"SELECT part_id, {column}"
    w = len(source) * 20
    for c, level in (("_", witness), ("-", mark)):
        x = source.index(c) * 20
        if level is not None:
            page[level : level + 3, x + 2 : x + 18] = 16
        if area or c == "_":
            page[43:69, x - 13 : x - 4] = 16
            page[43:69, x + 24 : x + 33] = 16
    lines = [source, "FROM Shelf", "WHERE", f"{condition} >= 20"]
    rows = [
        ([[0, i * 80], [w, i * 80], [w, i * 80 + 80], [0, i * 80 + 80]], s, 0.94)
        for i, s in enumerate(lines)
    ]
    return page, rows


def test_only_separated_baseline_strokes_and_matching_predicate_confirm_the_column():
    page, rows = sample()
    assert review_identifiers(rows, page) == [
        "SELECT part_id, stock_qty",
        "FROM Shelf",
        "WHERE",
        "Stock_qty >= 20",
    ]
    assert rows[0][1] == "SELECT part_id, stock-qty"


@pytest.mark.parametrize(
    "options",
    [
        {"mark": 54},
        {"mark": None},
        {"mark": 39},
        {"witness": None},
        {"witness": 48},
        {"area": False},
        {"condition": "Stock_cost"},
        {"column": "stock - qty"},
        {"column": "stock-qty AS qty"},
        {"column": "stock-qty -- 说明"},
        {"column": "'stock-qty'"},
        {"column": "stock-qty;"},
        {"column": "stock-qty+1"},
    ],
)
def test_protect_arithmetic_ambiguous_punctuation_and_literals(options):
    page, rows = sample(**options)
    assert review_identifiers(rows, page) == [row[1] for row in rows]


@pytest.mark.parametrize(
    "middle", ["FROM Shelf;", "FROM Shelf JOIN Count", "新题", "SELECT", "FROM Shelf --"]
)
def test_other_statements_cannot_supply_a_spelling(middle):
    page, rows = sample()
    rows[1] = (rows[1][0], middle, 0.99)
    assert review_identifiers(rows, page) == [row[1] for row in rows]


@pytest.mark.parametrize("i", [0, 1, 2, 3])
def test_weak_context_keeps_the_printed_operator(i):
    page, rows = sample()
    rows[i] = (rows[i][0], rows[i][1], 0.74)
    assert review_identifiers(rows, page) == [row[1] for row in rows]
