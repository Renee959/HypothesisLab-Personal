import json
import os
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

import httpx
from fastapi.testclient import TestClient

from app.deepseek import CLOUD_MODEL, ProviderError, check_connection, complete
from app.main import create_app
from configure_deepseek import configure
from scenario_data import SAMPLE_PLAN


class CloudTests(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.path = Path(self.folder.name)
        self.token = "test-not-a-real-token"
        for mock in [patch.dict(os.environ, DEEPSEEK_API_KEY=self.token),
                     patch("app.main.installed_models", return_value=None)]:
            mock.start()
            self.addCleanup(mock.stop)
        self.client = TestClient(create_app(self.path / "test.sqlite3"))
        self.client.__enter__()
        self.addCleanup(self.client.__exit__, None, None, None)
        pid = self.client.post("/api/projects", json={"title": "私有项目标题"}).json()["id"]
        base = "/api/projects/" + pid
        self.client.post(base + "/documents", json={
            "name": "私有文件名", "content": "实验组固定检索方式、数据划分、指标与提示词。私有片段。"})
        vid = self.client.post(base + "/versions", json={"content": SAMPLE_PLAN}).json()["id"]
        self.url = f"/api/versions/{vid}/runs"
        self.body = dict(request_id="cloud-0001", model=CLOUD_MODEL, cloud_consent=True)

    def wait(self, rid):
        for _ in range(100):
            run = self.client.get(f"/api/runs/{rid}").json()
            if run["status"] not in {"queued", "running"}:
                return run
            time.sleep(.05)
        self.fail("worker timeout")

    @patch("app.deepseek.httpx.request")
    def test_no_implicit_cloud_or_secret_in_config(self, http):
        cfg = self.client.get("/api/config")
        self.assertNotIn(self.token, cfg.text)
        self.assertEqual(cfg.json()["model"], "规则预审")
        for flag in [False, "true", 1]:
            denied = self.client.post(self.url, json=dict(self.body, cloud_consent=flag))
            self.assertEqual(denied.status_code, 422)
        self.assertEqual(self.client.post("/api/models/review/download?model="+CLOUD_MODEL).status_code, 422)
        http.assert_not_called()

    @patch("app.deepseek.httpx.request")
    def test_auth_errors_are_redacted_and_do_not_enqueue(self, http):
        http.return_value = httpx.Response(401, text=self.token)
        failed = self.client.post(self.url, json=self.body)
        self.assertEqual(failed.status_code, 503)
        self.assertIn("401", failed.text)
        self.assertNotIn(self.token, failed.text)
        self.assertEqual(self.client.get(self.url).json(), [])
        self.assertEqual(http.call_args.args, ("GET", "https://api.deepseek.com/models"))
        self.assertIsNone(http.call_args.kwargs["json"])
        with patch.dict(os.environ, DEEPSEEK_API_KEY=""):
            with self.assertRaises(ProviderError):
                check_connection()
        http.assert_called_once()

    @patch("app.deepseek.httpx.request")
    def test_excerpts_and_retry(self, http):
        requests = []

        def respond(method, url, **kwargs):
            if method == "GET":
                return httpx.Response(200, json={"data": [{"id": CLOUD_MODEL}]})
            requests.append(kwargs)
            if len(requests) == 1:
                return httpx.Response(429, text=self.token)
            return httpx.Response(200, json={"choices": [{
                "finish_reason": "stop", "message": {"content": '{"findings":[]}'}}]})

        http.side_effect = respond
        rid = self.client.post(self.url, json=self.body).json()["id"]
        partial = self.wait(rid)
        self.assertEqual(partial["status"], "partial")
        self.assertFalse(partial["has_excerpts"])
        step = next(s for s in partial["steps"] if s["status"] == "failed")
        retry = f"/api/runs/{rid}/retry/{step['dimension']}"
        self.assertEqual(self.client.post(retry).status_code, 422)
        self.assertEqual(self.client.post(retry, json={"cloud_consent": True}).status_code, 202)
        self.assertEqual(self.wait(rid)["status"], "completed")
        self.assertEqual(len(requests), 5)
        self.assertNotIn("私有片段", str(requests))
        self.assertIn("仅当前方案字段", self.client.get(f"/api/runs/{rid}/report").text)
        rid = self.client.post(self.url, json=dict(self.body, request_id="cloud-0002",
                                                    include_excerpts=True)).json()["id"]
        self.assertTrue(self.wait(rid)["has_excerpts"])
        self.assertIn("私有片段", str(requests))
        self.assertNotIn("私有文件名", str(requests))
        self.assertNotIn("私有项目标题", str(requests))
        for request in requests:
            self.assertFalse(request["follow_redirects"])
            self.assertEqual(request["headers"]["Authorization"], "Bearer " + self.token)
            self.assertNotIn(self.token, json.dumps(request["json"]))

    @patch("app.deepseek.httpx.request")
    def test_reject_invalid_output(self, http):
        for invalid in [" ", '{"findings":[{}]}', '{"findings":null}']:
            http.return_value = httpx.Response(200, json={"choices": [
                {"finish_reason": "stop", "message": {"content": invalid}}]})
            with self.assertRaises(ProviderError):
                complete("test", [], {})

    def test_rotate(self):
        path = self.path / ".env"
        path.write_text("HYPOTHESISLAB_PG_PASSWORD=keep\nDEEPSEEK_API_KEY=old\n", encoding="utf8")
        configure(path, "sk-test")
        self.assertEqual(path.read_text(), "HYPOTHESISLAB_PG_PASSWORD=keep\nDEEPSEEK_API_KEY=sk-test\n")
        with self.assertRaises(ValueError):
            configure(path, "invalid")
