import numpy as np

from app.services import ocr_stems as g


def test_reject_tiny_empty_and_digit_like_masks():
    def mask(rows):
        return np.repeat(np.array(rows, dtype=float), 3, axis=0)

    one = mask([[0, 0, 1, 1, 0, 0], [0, 1, 1, 1, 0, 0]] + [[0, 0, 1, 1, 0, 0]]*5 + [[1]*6])
    assert g.suffix_class(one) != "l"
    assert g.suffix_class(np.zeros_like(one)) is None
    assert g.suffix_class(np.ones((3, 20))) is None
    assert g.suffix_class(one[:5]) is None


def test_digit_veto_prevents_rewriting_a_valid_suffix(monkeypatch):
    texts = ["SELECT level_1", "FROM Bin", "WHERE level_1 = 1"]
    rows = [(None, text, .99) for text in texts]
    monkeypatch.setattr(g, "_aligned_ink", lambda *_: [np.ones((20, 9))]*30)
    monkeypatch.setattr(g, "_letter_score", lambda _: .99)
    monkeypatch.setattr(g, "suffix_class", lambda _: "1")
    assert g.review_identifiers(rows, object()) == texts
    monkeypatch.setattr(g, "suffix_class", lambda _: "l")
    assert g.review_identifiers(rows, object()) == ["SELECT level_l", "FROM Bin", "WHERE level_l = 1"]
