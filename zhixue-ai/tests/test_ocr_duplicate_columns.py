"""同名投影中的竖笔必须有同页证据，不推断学生本来想写哪一列。"""

import pytest

from app.services import ocr_stems as stems

np = pytest.importorskip("numpy")
pytest.importorskip("cv2")


def page(printed=("1", "l", "l", "1"), *, name="level", score=0.99, missing=-1, round_table=False):
    lines = [
        f"SELECT {name}_1, {name}_1",
        "FROM Room11",
        f"WHERE {name}_1 = 14",
        f"AND {name}_1 > 16",
    ]
    pixels = np.full((160, 750), 248, np.uint8)
    if round_table:
        lines[1] = "FROM Line032"
        lines[2] = f"WHERE {name}_1 = 10"
    rows = []
    suffix = iter(printed)
    for i, text in enumerate(lines):
        top = i * 40
        rows.append([[[0, top], [700, top], [700, top + 32], [0, top + 32]], text, score])
        for j, c in enumerate(text):
            if c == " ":
                continue
            if c == "1" and text[j - 1] == "_":
                c = next(suffix)
            if missing == i:
                continue
            x = j * 22 + 4
            block = pixels[top : top + 32, x : x + 11]
            if c in ("1", "l"):
                block[5:25, 5:8] = 16
                block[23:25, :] = 16
                if c == "1":
                    for k in range(6):
                        block[9 - k // 2 : 11 - k // 2, k] = 16
                else:
                    block[5:7, 1:8] = 16
            elif c == "0" and i == 2:
                block[7:24, 1:9] = 16
            else:
                block[7:24, :] = 16
    return rows, pixels


@pytest.mark.parametrize(
    "order", [("1", "l", "l", "1"), ("l", "1", "1", "l"), ("l", "1", "l", "1")]
)
def test_verify_each_suffix_without_assuming_clause_order(order):
    rows, pixels = page(order)
    original = [r[1] for r in rows]
    assert stems.review_identifiers(rows, pixels) == [
        f"SELECT level_{order[0]}, level_{order[1]}",
        "FROM Room11",
        f"WHERE level_{order[2]} = 14",
        f"AND level_{order[3]} > 16",
    ]
    assert [r[1] for r in rows] == original


@pytest.mark.parametrize(
    "options",
    [
        {"printed": ("1", "1", "1", "1")},
        {"printed": ("1", "l", "1", "1")},
        {"printed": ("1", "1", "l", "1")},
        {"printed": ("l", "l", "l", "l")},
        {"score": 0.89},
        {"missing": 0},
        {"missing": 2},
        {"missing": 3},
    ],
)
def test_keep_real_duplicates_and_disagreements(options):
    rows, pixels = page(**options)
    assert stems.review_identifiers(rows, pixels) == [r[1] for r in rows]


@pytest.mark.parametrize(
    "line",
    [
        "SELECT level_1, other_1",
        "SELECT level_1 AS level_1, level_1",
        "SELECT level_1, 'level_1'",
        "SELECT level_1, level_1 -- 重复",
    ],
)
def test_never_treat_alias_literal_or_different_name_as_witness(line):
    rows, pixels = page()
    rows[0][1] = line
    assert stems.review_identifiers(rows, pixels) == [r[1] for r in rows]


@pytest.mark.parametrize("printed", [("1", "1", "1", "1"), ("1", "l", "l", "1")])
def test_repeated_columns_do_not_skip_table_review(printed):
    rows, pixels = page(printed, round_table=True)
    assert stems.review_identifiers(rows, pixels) == [
        f"SELECT level_{printed[0]}, level_{printed[1]}",
        "FROM LineO32",
        f"WHERE level_{printed[2]} = 10",
        "AND level_1 > 16",
    ]
