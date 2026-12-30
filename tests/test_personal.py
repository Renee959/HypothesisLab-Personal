import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

from app.main import create_app
from app.rules import RULE_MODEL, check_rules
from scenario_data import SAMPLE_PLAN


class PersonalTests(unittest.TestCase):
    def test_offline_review(self):
        with tempfile.TemporaryDirectory() as folder, \
                patch("app.main.installed_models", return_value=None), \
                patch("app.review.LocalReviewer.review", side_effect=AssertionError("Unexpected LLM call")), \
                patch("app.vector_rag.VectorRAG.search", side_effect=AssertionError("Unexpected vector call")), \
                TestClient(create_app(Path(folder) / "test.sqlite3")) as client:
            self.assertEqual(client.get("/health").json()["storage"], "sqlite")
            config = client.get("/api/config").json()
            self.assertFalse(config["ollama_ready"])
            self.assertEqual(config["model"], RULE_MODEL)
            denied = client.post("/api/projects", headers={"origin": "https://example.org"},
                                 json={"title": "外部请求"})
            self.assertEqual(denied.status_code, 403)
            self.assertEqual(client.get("/api/projects").json(), [])
            pid = client.post("/api/projects", json={"title": "分类评测"}).json()["id"]
            url = f"/api/projects/{pid}"
            self.assertEqual(client.post(url + "/knowledge").status_code, 201)
            search = client.post(url + "/search", json={"q": "数据泄漏"}).json()
            self.assertEqual(search["model"], "关键词")
            self.assertTrue(search["results"])
            plan = dict(SAMPLE_PLAN, split="先对全量数据标准化，再划分训练集和测试集。",
                        comparison="同时调整学习率和优化器。", metrics="仅报告最佳准确率。",
                        training="未记录随机种子。")
            vid = client.post(url + "/versions", json={"content": plan}).json()["id"]
            body = {"request_id": "offline-0001", "model": RULE_MODEL}
            endpoint = f"/api/versions/{vid}/runs"
            rid = client.post(endpoint, json=body).json()["id"]
            self.assertEqual(client.post(endpoint, json=body).json()["id"], rid)
            for _ in range(100):
                result = client.get(f"/api/runs/{rid}").json()
                if result["status"] not in {"queued", "running"}:
                    break
                time.sleep(0.05)
            self.assertEqual(result["status"], "completed", result["steps"])
            self.assertEqual({i["field"] for i in result["issues"]},
                             {"comparison", "split", "metrics", "training"})
            for issue in result["issues"]:
                ref = issue["proposals"][0]["evidence"][0]
                self.assertIn(ref["quote"], plan[issue["field"]])
            report = client.get(f"/api/runs/{rid}/report")
            self.assertIn(RULE_MODEL, report.text)

    def test_review_precision(self):
        for field,role,bad,clean in [
            ("controls","data","根据测试集得分选择阈值","不得在测试集上调参"),
            ("training","repro","运行环境及依赖未保存","已排除未记录随机种子的运行"),
            ("comparison","method","基线用逻辑回归，实验组加入标题且用决策树","基线用逻辑回归，实验组加入标题且用逻辑回归"),
            ("metrics","metrics","只用推理耗时评价分类质量","不采用仅保留最高分的做法"),
        ]:
            self.assertTrue(check_rules({field:bad},role))
            self.assertFalse(check_rules({field:clean},role))

    def test_negation(self):
        self.assertFalse(check_rules({"metrics": "不要仅报告最佳准确率。"}, "metrics"))
