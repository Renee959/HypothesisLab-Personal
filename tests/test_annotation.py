import csv
import json
import tempfile
import unittest
from pathlib import Path

from benchmarks.annotate import compare, export, load, rescore
from benchmarks.paired import dataset


class AnnotationTest(unittest.TestCase):
    def test_blind_and_disagreement(self):
        with tempfile.TemporaryDirectory() as tmp:
            a, b, c = [Path(tmp) / name for name in ("a.csv", "b.csv", "c.csv")]
            export(a)
            with a.open(encoding="utf-8-sig") as f:
                header, *rows = csv.reader(f)
            self.assertTrue(all(r[-2:] == ["", ""] for r in rows))
            with self.assertRaises(ValueError):
                load(a)

            def write(path, subset):
                with path.open("w", encoding="utf8", newline="") as f:
                    csv.writer(f).writerows([header, *subset])

            for row in rows:
                row[-2:] = ["0", "synthetic test"]
            write(a, rows)
            rows[0][-2] = "1"
            write(b, rows)
            with self.assertRaises(ValueError):
                compare(a, b)
            write(c, rows[:1])
            labels = compare(a, b, c)
            self.assertEqual(labels["P01"]["method"], 1)
            results = Path(__file__).resolve().parents[1] / "benchmarks/results"
            paths = list(results.glob("paired-*.json"))
            self.assertGreaterEqual(len(paths), 2)
            for path in paths:
                self.assertEqual(rescore(path, labels)["four"]["n"], 32)
                initial = {x["id"]: x["gold"] for x in dataset()}
                self.assertEqual(rescore(path, initial), json.loads(path.read_text("utf8"))["summary"])
            rows[0][3] = "changed"
            write(b, rows)
            with self.assertRaises(ValueError):
                load(b)
