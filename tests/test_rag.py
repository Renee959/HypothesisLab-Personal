import os
import tempfile
from pathlib import Path
import unittest
from uuid import uuid4
from unittest.mock import patch

import httpx
from fastapi.testclient import TestClient

from app.knowledge import REFERENCES
from app.main import create_app
from app.retrieval import keyword_ranks
from app.review import LocalReviewer
from app.vector_rag import RagUnavailable, VectorRAG, vector_literal
from scenario_data import SAMPLE_PLAN


class RagUnitTests(unittest.TestCase):
    def test_keyword_rank_understands_research_shorthand(self):
        chunks = [
            {"id": heading, "name": title, "locator": heading, "text": content}
            for title, url, sections in REFERENCES for heading, content in sections
        ]
        for query, expected in (
            ("Should normalization learn from the held-out test fold?", "先划分再拟合"),
            ("How should I estimate uncertainty on the same examples?", "统计比较与重复"),
            ("需要保存什么设置，之后再做一遍？", "复现记录"),
        ):
            self.assertIn(expected, keyword_ranks(query, chunks, 3))

    def test_requires_valid_bge_vector(self):
        for vector in ([1.0] * 1023, [0.0] * 1024, [float("nan")] * 1024):
            with self.assertRaises(RagUnavailable):
                vector_literal(vector)

    def test_local_model_uses_ollama_and_validates_structure(self):
        request = httpx.Request("POST", "http://127.0.0.1:11434/api/chat")
        response = httpx.Response(200, request=request, json={"message": {"content": '{"findings":[]}'}})
        with patch.dict(os.environ, {"HYPOTHESISLAB_OLLAMA_URL": "http://127.0.0.1:11434"}):
            reviewer = LocalReviewer()
            with patch("app.review.httpx.post", return_value=response) as post:
                self.assertEqual(reviewer.review(SAMPLE_PLAN, "method", [], reviewer.model), [])
        self.assertEqual(post.call_args.args[0], "http://127.0.0.1:11434/api/chat")
        self.assertIn("findings", post.call_args.kwargs["json"]["format"]["properties"])
        self.assertNotIn("headers", post.call_args.kwargs)


class ModelSetupTests(unittest.TestCase):
    def test_user_requests_the_missing_model_before_download_starts(self):
        events = [{"completed": 5, "total": 10}, {"done": True}]
        with tempfile.TemporaryDirectory() as tmp, \
                patch("app.main.installed_models", return_value={"qwen2.5:3b"}), \
                patch("app.main.download_progress", return_value=iter(events)) as download, \
                TestClient(create_app(Path(tmp) / "setup.sqlite3", LocalReviewer())) as client:
            status = client.get("/api/config").json()
            self.assertTrue(status["local_models"]["review"]["ready"])
            self.assertFalse(status["local_models"]["embedding"]["ready"])
            download.assert_not_called()
            self.assertEqual(client.post("/api/models/unknown/download").status_code, 404)
            self.assertEqual(client.post("/api/models/review/download").json(), {"done": True})
            download.assert_not_called()
            result = client.post("/api/models/embedding/download")
            self.assertEqual(result.status_code, 200)
            self.assertIn('"total":10', result.text)
            self.assertIn('"done":true', result.text)
            download.assert_called_once_with("bge-m3")


@unittest.skipUnless(os.getenv("HYPOTHESISLAB_TEST_LIVE_RAG") == "1", "需要本地 BGE-M3 和 pgvector")
class LiveRagTests(unittest.TestCase):
    def test_cross_language_recall_and_project_isolation(self):
        rag = VectorRAG()
        project_id = uuid4().hex
        chunks = [
            {"id": uuid4().hex, "document_id": title, "name": title, "text": content,
             "locator": heading, "url": url}
            for title, url, sections in REFERENCES for heading, content in sections
        ]
        self.addCleanup(rag.remove, project_id, [c["id"] for c in chunks])
        questions = {
            "preprocessing": "Should my imputation and normalization learn from the held-out test fold?",
            "ablation": "检索器和提示语同时发生变化，该怎样独立确认是谁带来的差异？",
            "statistics": "What uncertainty should I report when comparing both models on the same examples?",
            "repro": "哪些设置需要写下来让别人把试验再做一遍？",
        }
        expected = {
            "preprocessing": "先划分再拟合", "ablation": "单因素消融",
            "statistics": "统计比较与重复", "repro": "复现记录",
        }
        results = rag.search(project_id, chunks, questions)
        for name, topic in expected.items():
            self.assertIn(topic, [hit["locator"] for hit in results[name]], name)
            self.assertTrue(all(hit["url"] and "similarity" in hit for hit in results[name]))
        other_id = uuid4().hex
        other = dict(chunks[0], id=uuid4().hex)
        self.addCleanup(rag.remove, other_id, [other["id"]])
        other_results = rag.search(other_id, [other], {"query": questions["ablation"]})
        self.assertEqual([row["id"] for row in other_results["query"]], [other["id"]])
        self.assertEqual(rag.search(project_id, [], {"query": "配置"}), {"query": []})
