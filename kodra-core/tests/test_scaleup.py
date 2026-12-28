import json, sys, tempfile, unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from datasets.scaleup_dataset import build_records, write_dataset, _record, PROTOCOL
from datasets.tool_dataset import TAUGHT_TOOLS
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

    def test_github_fix_records_are_pure_json_steps(self):
        # Regression for B4 HOLD (JSON 0.0 / tool 0.0): assistant text was
        # the ToolExample dataclass repr and the task was missing.
        rows = build_records(ROOT, tool_count=50)
        fix = [r for r in rows if r["task_type"] == "github_fix"]
        self.assertGreater(len(fix), 50)  # one record per assistant step
        for r in rows:
            for m in r["messages"]:
                self.assertNotIn("ToolExample", m["content"])
        for r in fix:
            user, assistant = (m["content"] for m in r["messages"])
            self.assertTrue(user.startswith(PROTOCOL + "\nTask: "), user[:120])
            obj = json.loads(assistant)  # ONLY valid JSON, nothing else
            if "final" in obj:
                self.assertTrue(str(obj["final"]).strip())
            else:
                self.assertIn(obj["tool"], TAUGHT_TOOLS)
                self.assertIsInstance(obj["args"], dict)
        first = [r for r in fix if r.get("first")]
        self.assertGreaterEqual(len(first), 50)
        # Step-0 user text is exactly the B4 prompt shape (no history yet).
        self.assertTrue(all("Previous steps:" not in r["messages"][0]["content"]
                            for r in first))

    def test_no_eval_prompt_leakage(self):
        rows = build_records(ROOT, tool_count=20)
        users = [r["messages"][0]["content"] for r in rows]
        for c in CASES:
            if c["task_type"] == "github_fix":
                self.assertNotIn(f"{PROTOCOL}\nTask: {c['prompt']}", users)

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
