import csv
import json
import shutil
import tempfile
import unittest
from pathlib import Path

from benchmarks.export_study import annotations, blank, render, release
from benchmarks.study import ROOT, ROLES, dataset
from benchmarks.repeat import FILE, metrics, schedule


class StudyTests(unittest.TestCase):
    def test_blind_labels_and_domain_holdout(self):
        data=release()
        cases=data["cases"]
        self.assertEqual(len({c["id"] for c in cases}),60)
        groups={part:{c["task"] for c in cases if c["partition"]==part} for part in ("dev","holdout")}
        self.assertFalse(groups["dev"] & groups["holdout"])
        self.assertEqual(len(groups["holdout"]),3)
        self.assertEqual([c["id"] for c in cases if c["blind"]!=c["gold"]],["H47","H51"])
        self.assertEqual(render(),(ROOT.parent/"web-workbench/client/assets/study-data.js").read_text("utf8"))

    def test_paired_worker_probe(self):
        from benchmarks.review_probe import comparison, release, tally
        self.assertEqual(release(),(ROOT.parent/"web-workbench/client/assets/probe-summary.js").read_text("utf8"))
        a,b=comparison().values()
        for score in (a,b):
            self.assertEqual(score["full"]["total"],80)
            self.assertGreater(score["tokens"],0)
        self.assertEqual(a["common"]["total"],b["common"]["total"])
        self.assertEqual(a["common"]["total"],80-len({
            (r["id"],k) for v in ("v2","v3") for r in json.loads(
                (ROOT/"results"/f"worker-{v}.json").read_text("utf8"))["rows"] for k in r["failed"]}))
        self.assertEqual(tally([dict(id="mock",failed=["data"],gold=["data"],pred=[])])["correct"],3)

    def test_blank_sheet_excludes_answers(self):
        with tempfile.TemporaryDirectory() as root:
            path=Path(root)/"blank.csv"
            blank(path)
            with path.open(encoding="utf-8-sig") as f:
                rows=list(csv.DictReader(f))
            self.assertEqual(len(rows),60)
            self.assertTrue(all(not r["risk_"+k] for r in rows for k in ROLES))
            self.assertFalse({"gold","blind","partition"}.intersection(rows[0]))
            with self.assertRaises(ValueError):
                annotations(path)
            for r in rows:
                r.update({"risk_"+k:"0" for k in ROLES})
                r["reason"]="checked"
            with path.open("w",encoding="utf8",newline="") as f:
                writer=csv.DictWriter(f,fieldnames=list(rows[0]))
                writer.writeheader()
                writer.writerows(rows)
            self.assertEqual(len(annotations(path)),60)

    @unittest.skipUnless(shutil.which("node"),"Node required for production planner")
    def test_recorded_routing_and_scores(self):
        children,_,masks=schedule()
        recorded=json.loads(FILE.read_text("utf8"))
        self.assertEqual([c["id"] for c in children],recorded["config"]["ids"])
        self.assertEqual(masks,recorded["config"]["masks"])
        labels={c["id"]:c["gold"] for c in dataset()}
        for r in recorded["rows"]:
            self.assertEqual(metrics(r,labels),r["summary"])
            if r["mode"]=="dynamic":
                for call in r["calls"]:
                    self.assertEqual(call["ids"],[k for k in masks if call["roles"][0] in masks[k]])
        r=recorded["rows"][0]
        r["answers"][next(iter(r["answers"]))]={}
        self.assertEqual(metrics(r,labels)["failed"],4)
