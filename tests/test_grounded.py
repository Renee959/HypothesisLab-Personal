import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from benchmarks.annotate import rescore
from benchmarks.grounded import DIM, dataset, digest, parse, row, run, stats
from benchmarks.recheck import pending

ROOT = Path(__file__).resolve().parents[1] / "benchmarks" / "results"


class GroundedTests(unittest.TestCase):
    def test_source_and_span(self):
        fields = dataset()[0]["fields"]

        def status(src, text):
            obj = {"data": dict(answer="已发生", source=src, quote=text)}
            return parse(json.dumps(obj), fields, ["data"])["data"]["citation"]

        self.assertEqual(status("data", fields["data"]), "exact")
        self.assertEqual(status("method", fields["method"]), "other_field")
        self.assertEqual(status("data", fields["data"][:-2]), "partial")
        self.assertEqual(status("data", ""), "missing")
        self.assertEqual(status("data", "不存在的原文"), "unmatched")
        with self.assertRaises(ValueError):
            parse('{"data":{"answer":"错误"}}', fields, ["data"])

    def test_failures_are_not_abstentions(self):
        item = row(
            "P01", "one", [dict(error="timeout", answers={}, input=0, output=0, ms=50, metered=False)]
        )
        result = stats([item], {"P01": dataset()[0]["gold"]})
        self.assertEqual((result["correct"], result["missing_items"], result["abstain"]), (0, 4, 0))
        self.assertEqual((result["failed_calls"], result["unmetered"]), (1, 1))

    def test_run_reuses_completed_requests(self):
        with (
            tempfile.TemporaryDirectory() as tmp,
            patch("benchmarks.grounded.check_connection"),
            patch("benchmarks.grounded.infer") as infer,
        ):
            infer.side_effect = lambda model, fields, keys: dict(
                keys=list(keys),
                answers={k: dict(answer=2, citation="missing", source="") for k in keys},
                ms=50,
                input=23,
                output=10,
                metered=True,
            )
            with patch("builtins.print"):
                for _ in range(2):
                    run("bupt/fake", Path(tmp) / "test.json")
            self.assertEqual(infer.call_count, 40)
            for _, fields, _ in [args.args for args in infer.call_args_list]:
                self.assertEqual(set(fields), set(DIM))

    def test_reproduce_all_summaries(self):
        labels = {r["id"]: r["gold"] for r in dataset()}
        for tag in ("1.5b", "3b", "bupt"):
            path = ROOT / ("evidence-" + tag + ".json")
            report = json.loads(path.read_text("utf8"))
            for r in report["rows"]:
                self.assertEqual(row(r["id"], r["mode"], r["calls"]), r)
            self.assertEqual(rescore(path, labels), report["summary"])
        extra = json.loads((ROOT / "evidence-followup.json").read_text("utf8"))
        self.assertEqual(extra["original_sha256"], digest(report))
        cases = [(r["id"], tuple(r["call"]["keys"])) for r in extra["results"]]
        self.assertCountEqual(cases, list(pending(report)))
