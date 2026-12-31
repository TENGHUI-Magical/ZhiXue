"""校准和评估对领先差的判定应当一致。"""
import unittest

import calibrate_mapping
import eval_mapping_offline as offline


class MappingMarginTest(unittest.TestCase):
    def test_exact_lead_uses_the_same_boundary_in_scoring_and_calibration(self):
        kp = offline.Kp("K", "关系", "关系", "", 1)
        for second, decision in ((.5, "AUTO"), (.500000000001, "CONFIRM"), (.49, "AUTO")):
            ranked = [offline.Hit(kp, score, score) for score in (.6, second)]
            self.assertEqual(offline.decide(ranked, .35), decision)
            rows = calibrate_mapping.sweep_auto(
                [{"best": .6, "second": second, "hit": True}], auto_thresholds=(.6,), margins=(.1,))
            self.assertEqual(rows[0]["autoRate"], float(decision == "AUTO"))
