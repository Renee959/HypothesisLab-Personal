import io
import tempfile
import unittest
from pathlib import Path

import openpyxl
from fastapi.testclient import TestClient

from app.analysis import compute, parse
from app.main import create_app
from scenario_data import SAMPLE_PLAN


SAMPLE = Path(__file__).parents[1].joinpath("app/static/example.csv").read_bytes()


class Statistics(unittest.TestCase):
    def calculate(self, text, kind="continuous", design="paired", failures="reject"):
        rows = parse("x.csv", text.encode())
        return compute(rows, "结果", design, "up", kind, failures)

    def test_pairing_and_bootstrap(self):
        result = self.calculate(SAMPLE.decode())
        self.assertEqual(result["test"], "配对 t 检验")
        self.assertEqual(result["A"]["n"], 12)
        self.assertAlmostEqual(result["delta"], 32/12)
        self.assertEqual(result["ci"], self.calculate(SAMPLE.decode())["ci"])

    def test_duplicate_incomplete_and_range(self):
        for bad in ["unit_id,A,B\n1,2,3\n1,2,3", "unit_id,arm,value\n01,A,1\n02,B,2",
                    "unit_id,A,B\n01,NaN,3", "unit_id,A,B\n,2,3", "unit_id,A,B\n1,,2"]:
            with self.assertRaises(ValueError):
                self.calculate(bad)
        with self.assertRaises(ValueError):
            self.calculate("unit_id,A,B\n1,2,3", "proportion")

    def test_repeats_and_small_samples(self):
        result = self.calculate("unit_id,A,B,replicate_id\n01,1,3,a\n01,3,6,b\n02,6,5,a")
        self.assertEqual(result["A"]["n"], 2)
        self.assertEqual(result["A"]["mean"], 4.0)
        self.assertIsNone(result["p"])
        self.assertIsNone(result["ci"])

    def test_independent_and_binary(self):
        data = "unit_id,arm,value\n"+"".join(f"{arm}{n},{arm},{n%2}\n" for arm in "AB" for n in range(6))
        self.assertIn("Welch", self.calculate(data, design="independent")["test"])
        self.assertIn("Fisher", self.calculate(data,"binary","independent")["test"])
        paired = "unit_id,A,B\n"+"".join(f"{n},0,1\n" for n in range(6))
        result = self.calculate(paired,"binary")
        self.assertIn("McNemar",result["test"])
        self.assertAlmostEqual(result["p"], .03125)
        self.assertIsNone(result["relative"])
        self.assertEqual(result["points"], 100)
        with self.assertRaises(ValueError):
            self.calculate(paired,design="independent")

    def test_failures(self):
        raw = "unit_id,arm,value,status\n01,A,,failed\n01,B,1,ok"
        with self.assertRaises(ValueError):
            self.calculate(raw)
        result = self.calculate(raw,failures="zero")
        self.assertEqual(result["failed"],1)
        self.assertEqual(result["delta"],1)

    def test_excel(self):
        wb = openpyxl.Workbook()
        wb.active.append(["单位编号","对照组","实验组"])
        wb.active.append(["001",.12,.14])
        output = io.BytesIO()
        wb.save(output)
        self.assertEqual(parse("输入.xlsx",output.getvalue())[0]["unit"],"001")
        wb.active["B2"] = "=1+2"
        output = io.BytesIO()
        wb.save(output)
        with self.assertRaises(ValueError):
            parse("x.xlsx",output.getvalue())


class ResultFlow(unittest.TestCase):
    def test_version_scope_and_sse(self):
        with tempfile.TemporaryDirectory() as folder, TestClient(create_app(Path(folder)/"db")) as c:
            pid = c.post("/api/projects",json={"title":"测试分析"}).json()["id"]
            path = f"/api/projects/{pid}/versions"
            vid = c.post(path,json={"content":SAMPLE_PLAN}).json()["id"]
            other = c.post(path,json={"content":dict(SAMPLE_PLAN, question="另一组问题"),"parent_id":vid}).json()["id"]
            base = f"/api/versions/{vid}"
            url = base+"/experiments?name=obs.csv"
            self.assertEqual(c.put(url+"&preview=true",content=SAMPLE).json()["observations"],24)
            self.assertFalse(c.get(base+"/experiments").json())
            eid = c.put(url,content=SAMPLE).json()["id"]
            self.assertTrue(c.put(url,content=SAMPLE).json()["reused"])
            self.assertEqual(c.put(url,content=b"bad").status_code,422)
            self.assertEqual(c.get(f"/api/versions/{other}/experiments").json(),[])
            value = dict(experiment_id=eid,metric="得分",observed="差值",note="需复核",outcome="inconclusive")
            self.assertEqual(c.post(f"/api/versions/{other}/feedback",json=value).status_code,422)
            self.assertEqual(c.post(base+"/feedback",json=value).status_code,201)
            run = c.post(base+"/runs",json={"request_id":"result-123456"}).json()["id"]
            stream = c.get(f"/api/runs/{run}/events")
            self.assertIn("text/event-stream",stream.headers["content-type"])
            self.assertIn('"done":true',stream.text)
            self.assertNotIn(SAMPLE_PLAN["question"],stream.text)
            report = c.get(f"/api/runs/{run}/report").text
            self.assertIn("配对 t 检验",report)
            self.assertIn("关联实验 "+eid[:8],report)
