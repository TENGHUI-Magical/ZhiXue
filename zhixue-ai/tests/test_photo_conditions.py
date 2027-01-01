import numpy as np

from app.services.ocr_reread import recover_rows, refine_texts


def test_two_reads_restore_missing_aggregate_but_keep_low_confidence():
    item = [[[0, 0], [500, 0], [500, 70], [0, 70]], "bad", .48]
    assert recover_rows([item], lambda *_: ("SELECTitem_id, SUMCcost)", .95))[0][1:] == [
        "SELECT item_id, SUM(cost)", .48]
    assert not recover_rows([item], lambda *_: ("SELECTitem_id, SUMCcost)", .76))


def test_split_crossed_number_needs_strike_and_repeated_read():
    img = np.full((60, 400), 255, np.uint8)
    txt = "qty <=+000100"
    rect = [[0, 0], [399, 0], [399, 60], [0, 60]]
    rows = [(rect, txt, .82)]
    for x in (216, 231, 246, 261, 312, 332, 352):
        img[15:45, x:x+4] = 0
    assert refine_texts(rows, lambda *_: ("100", .97), img) == [txt]
    img[29:32, 208:280] = 0
    assert refine_texts(rows, lambda *_: ("100", .97), img) == ["qty <=100"]
    assert refine_texts(rows, lambda *_: ("10", .99), img) == [txt]


def test_table_internal_digit_needs_two_votes():
    txt = "FROM Cost0mer_23"
    rows = [(None, txt, .87)]
    gray = np.zeros((40, 120))
    assert refine_texts(rows, lambda *_: ("FROM Costomer_23", .95), gray) == ["FROM Costomer_23"]
    assert refine_texts(rows, lambda *_: ("FROM Costomer_24", .98), gray) == [txt]
