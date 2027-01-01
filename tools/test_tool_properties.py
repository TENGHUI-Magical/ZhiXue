"""离线评测与合并脚本的回归属性。无网络、无真实账号，不改仓内种子或预算。"""
import itertools
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import calibrate_mapping
import eval_mapping
import eval_mapping_offline as offline
import eval_ocr
import kappa

ROOT = Path(__file__).resolve().parents[1]


class ToolProperties(unittest.TestCase):
    def test_exact_lead_uses_the_same_boundary_in_scoring_and_calibration(self):
        kp = offline.Kp("K", "关系", "关系", "", 1)
        for second, decision in ((.5, "AUTO"), (.500000000001, "CONFIRM"), (.49, "AUTO")):
            ranked = [offline.Hit(kp, score, score) for score in (.6, second)]
            self.assertEqual(offline.decide(ranked, .35), decision)
            rows = calibrate_mapping.sweep_auto(
                [{"best": .6, "second": second, "hit": True}], auto_thresholds=(.6,), margins=(.1,))
            self.assertEqual(rows[0]["autoRate"], float(decision == "AUTO"))

    def test_reported_precision_decides_the_gate_without_tolerance(self):
        for required in (.35, .6, .733, .8, .867, .91, .931):
            for total in range(1, 101):
                for count in range(total + 1):
                    actual = count / total
                    displayed = float(f"{actual*100:.1f}")
                    self.assertEqual(offline._same_precision(actual, required),
                                     displayed >= float(f"{required*100:.1f}"), (count, total, required))

    def test_variant_metadata_and_case_ids_follow_the_ranked_corpus(self):
        kps = [offline.Kp("K"+str(i), name, name+"示例", "误区"+name, 1)
               for i, name in enumerate(("关系模型", "数据结构", "候选码"))]
        for corpus, include in itertools.product(itertools.permutations(kps), (True, False)):
            scorer = offline.Scorer(list(corpus), use_misconception=include)
            questions = [offline.Question("Q"+kp.kp_id, kp.kp_id, kp.concept, 1) for kp in corpus]
            result = offline.evaluate("test", list(corpus), questions, scorer.rank, keep_cases=True,
                                      use_misconception=include)
            self.assertEqual(result["use_misconception"], include)
            self.assertEqual(result["top1_hits"], len(questions))
            self.assertEqual([case["qId"] for case in result["per_case"]], [q.q_id for q in questions])

    def test_input_paths_stay_in_dataset_and_origin_is_explicit(self):
        for tool in (kappa, eval_ocr, eval_mapping):
            folder = Path(tool.DATA_DIR)
            for name in ("case.csv", "中文题.json", "abc/test.tsv"):
                self.assertEqual(Path(tool.safe_path(str(folder/name))), (folder/name).resolve())
                for other in (folder.parent, folder.with_name("testdata-copy")):
                    with self.assertRaises(SystemExit):
                        tool.safe_path(str(other/name))
        for tool in (eval_ocr, eval_mapping):
            for scheme, host in itertools.product(("http", "https"), ("localhost", "127.0.0.1")):
                origin = f"{scheme}://{host}:8080"
                self.assertEqual(tool.validate_base_url(origin+"/prefix", {host}), origin)
                with self.assertRaises(SystemExit):
                    tool.validate_base_url(origin, {"example.invalid"})

    def test_ratchet_aliases_never_overwrite_the_requested_directory(self):
        with tempfile.TemporaryDirectory() as temp:
            web = Path(temp)/"web"
            dest = web/"perf/bench"
            dest.mkdir(parents=True)
            script = dest/"ratchet.py"
            shutil.copyfile(ROOT/"zhixue-web/perf/bench/ratchet.py", script)
            source = web/"data.json"
            source.write_text(json.dumps({"results": {"A": {"summary": {"ready": {"p75": 5}},
                                                            "url": "test"}}}), "utf-8")
            for alias in ("ceilings.json", "timing-ceilings.json", "reject.json"):
                output = Path(temp)/alias
                result = subprocess.run([sys.executable, str(script), "init", "--result", str(source),
                                         "--ceilings", str(output)], check=False, capture_output=True, timeout=10)
                if alias == "reject.json":
                    self.assertNotEqual(result.returncode, 0)
                else:
                    self.assertEqual(result.returncode, 0, result.stderr)
                    self.assertTrue((dest/alias).is_file())
                self.assertFalse(output.exists())

    @unittest.skipUnless(shutil.which("pwsh"), "合并脚本需要 PowerShell 7")
    def test_seed_freshness_distinguishes_content_changes_from_all_line_endings(self):
        with tempfile.TemporaryDirectory() as temp:
            sql = Path(temp)
            for src in (ROOT/"zhixue-server/sql").glob("seed-*.sql"):
                if src.name.startswith(("seed-kp-", "seed-question-", "seed-prereq-")) or src.name in (
                        "seed-demo-users.sql", "seed-demo-data.sql"):
                    shutil.copyfile(src, sql/src.name)
            changed = sql/"seed-kp-ch01.sql"
            changed.write_text(changed.read_text("utf-8") + "\n-- 测试独立目录\n", "utf-8")

            def run(script):
                return subprocess.run(["pwsh", "-NoProfile", "-File", str(ROOT/"scripts"/script),
                                       "-SqlDir", str(sql)], check=False, timeout=45, capture_output=True,
                                      env={**os.environ, "TEMP": str(sql)})

            build = run("build-seed-all.ps1")
            self.assertEqual(build.returncode, 0, build.stderr)
            combined = sql/"seed-demo-all.sql"
            source = combined.read_text("utf-8")
            self.assertIn("测试独立目录", source)
            for ending, drift in itertools.product(("\n", "\r", "\r\n"), (False, True)):
                with self.subTest(ending=ending, drift=drift):
                    candidate = (source + ("X" if drift else "")).replace("\n", ending).encode("utf-8")
                    combined.write_bytes(candidate)
                    check = run("verify-seed-all-up-to-date.ps1")
                    self.assertEqual(check.returncode, int(drift), check.stderr)
                    self.assertIn(b"STALE" if drift else b"UP-TO-DATE", check.stdout)
                    self.assertEqual(combined.read_bytes(), candidate)
