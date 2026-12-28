import sys, tempfile, unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from datasets.scaleup_dataset import build_records, write_dataset, _record
from evaluation.scaleup_eval import score, decision, CASES

ROOT = Path(__file__).resolve().parents[2]

class ScaleupDatasetTest(unittest.TestCase):
    def test_builds_deduped_licensed_split_records(self):
        rows = build_records(ROOT, tool_count=50)
        self.assertGreater(len(rows), 50)
        self.assertEqual(len({r["id"] for r in rows}), len(rows))
        self.assertTrue(all(r["license"] == "Kodra-original" for r in rows))
        self.assertTrue(all(r["split"] in {"train", "val", "test"} for r in rows))
        self.assertTrue({"ask", "build", "github_fix"} <= {r["task_type"] for r in rows})

    def test_secret_and_bad_license_rejected(self):
        self.assertIsNone(_record("ask", "hi", "key sk-" + "a" * 24, "x"))
        self.assertIsNone(_record("ask", "hi", "ok", "x", license_="GPL-3.0"))

    def test_write_manifest(self):
        with tempfile.TemporaryDirectory() as d:
            m = write_dataset(ROOT, d, tool_count=20)
            self.assertEqual(m["total"], sum(m["splits"].values()))
            self.assertTrue((Path(d) / "train.jsonl").exists())

class ScaleupEvalTest(unittest.TestCase):
    def _perfect(self):
        out = {}
        for c in CASES:
            out[c["id"]] = ('{"tool": "%s", "args": {}, "rationale": "x"}' % c["expected_tool"]
                            if c["task_type"] == "github_fix" else " ".join(c["must_include"]))
        return out

    def test_perfect_candidate_promotes(self):
        s = score(self._perfect())
        self.assertEqual((s["json_validity"], s["tool_match"], s["ask_build_pass"]), (1.0, 1.0, 1.0))
        self.assertTrue(decision(s, s)["promote"])

    def test_empty_candidate_holds(self):
        s = score({})
        self.assertFalse(decision(s)["promote"])

if __name__ == "__main__":
    unittest.main()
