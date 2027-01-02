"""只在本页能区分两种字形时修复，不能用相同列名覆盖真实编号。"""
import numpy as np
import pytest

from app.services import ocr_stems as glyph


def ring(w, h, shift=0):
    a = np.zeros((h+6, w), dtype=float)
    a[3:3+h, :3] = a[3:3+h, -3:] = 220
    a[3:6] = a[h:h+3] = 220
    return np.roll(a, shift, axis=0)


@pytest.mark.parametrize("letter,zero", [(ring(20, 22), ring(15, 22)), (ring(17, 20), ring(17, 23))])
def test_distinguish_width_or_height_even_when_resized_shapes_look_alike(letter, zero):
    assert glyph.round_vote(ring(letter.shape[1], letter.shape[0]-6, 1), letter, [zero]) == "O"
    assert glyph.round_vote(zero, letter, [zero]) == "0"
    assert glyph.round_vote(letter, letter, []) is None
    assert glyph.round_vote(letter, letter, [zero, letter]) is None


def test_ambiguous_forms_never_vote():
    assert glyph.round_vote(ring(18, 21), ring(17, 21), [ring(18, 21)]) is None
    assert glyph.round_vote(ring(18, 21), ring(18, 21), [ring(18, 21)]) is None
    assert glyph.round_vote(np.zeros((30, 16)), ring(19, 22), [ring(14, 22)]) is None


def test_read_individual_positions_and_keep_unrelated_values(monkeypatch):
    fields = ["SELECT axle_0, axle_O", "FROM Rail012", "WHERE axle_0 >= 100", "AND axle_O < 20"]
    items = [(None, t, .99) for t in fields]
    letter, zero = ring(20, 22), ring(15, 22)
    aligned = [[zero for _ in "".join(t.split())] for t in fields]
    aligned[1][2] = aligned[1][8] = aligned[2][10] = aligned[0][-1] = letter
    monkeypatch.setattr(glyph, "_aligned_ink", lambda gray, row: aligned[fields.index(row[1])])
    assert glyph.review_identifiers(items, True) == [fields[0], "FROM RailO12", "WHERE axle_O >= 100", "AND axle_0 < 20"]
    for suffix in [" OR y=2", " -- comment", " UNION SELECT x", " AND name='x'"]:
        updated = items[:-1] + [(None, fields[-1]+suffix, .99)]
        assert glyph.review_identifiers(updated, True) == [t[1] for t in updated]
    assert glyph.review_identifiers(items, None) == fields

def test_vertical_suffix_requires_reference_and_two_independent_votes(monkeypatch):
    texts = ["SELECT label_1, cost", "FROM Rail2", "WHERE label_1 > 28"]
    rows = [(None, t, .99) for t in texts]
    stem = np.ones((23, 9))
    ink = [[stem for _ in "".join(t.split())] for t in texts]
    monkeypatch.setattr(glyph, "_aligned_ink", lambda gray, row: ink[texts.index(row[1])])
    monkeypatch.setattr(glyph, "_letter_score", lambda vector: .87 if vector is not None else 0.)
    assert glyph.review_identifiers(rows, True) == ["SELECT label_l, cost", texts[1], "WHERE label_l > 28"]
    ink[2][11] = ring(16, 22)
    assert glyph.review_identifiers(rows, True) == texts


def test_pair_alignment_is_local_to_one_page_and_reuses_the_condition(monkeypatch):
    texts = ["SELECT axle_0", "FROM Rail", "WHERE axle_0 >= 100"]
    rows = [(None, text, .99) for text in texts]
    letter, zero = ring(20, 22), ring(15, 22)
    letter[:, 8:12] = 220
    calls = []

    def align(gray, row):
        calls.append(row[1])
        masks = [zero] * len("".join(row[1].split()))
        if row[1] == texts[1]:
            masks[2] = letter
        return masks

    monkeypatch.setattr(glyph, "_aligned_ink", align)
    for _ in range(2):
        assert glyph.paired_fields(rows, object()) == {}
        assert sorted(calls) == sorted(texts)
        calls.clear()


def test_vertical_suffix_needs_no_round_reference(monkeypatch):
    rows = [(None, text, .99) for text in ("SELECT cell_1", "FROM Rail", "WHERE cell_1 = 0")]
    calls = []

    def align(gray, row):
        calls.append(row[1])
        return [np.ones((22, 9))] * 20

    monkeypatch.setattr(glyph, "_aligned_ink", align)
    monkeypatch.setattr(glyph, "_letter_score", lambda _: .95)
    assert glyph.paired_fields(rows, object()) == {0: "SELECT cell_l", 2: "WHERE cell_l = 0"}
    assert calls == [rows[0][1], rows[2][1]]


def test_round_vote_checks_size_before_resampling(monkeypatch):
    def unused(*args):
        pytest.fail("候选字宽与两种参照都不符，无需缩放")

    monkeypatch.setattr(glyph, "_round_vector", unused)
    assert glyph.round_vote(ring(17, 22), ring(20, 22), [ring(14, 22)]) is None
