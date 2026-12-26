import json
import os
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

import httpx
from fastapi.testclient import TestClient

from app.deepseek import BUPT_URL, CLOUD_MODEL, ProviderError, check_connection, complete, selected_model
from app.main import create_app
from configure_deepseek import configure
from scenario_data import SAMPLE_PLAN


class CloudTests(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.path = Path(self.folder.name)
        self.token = "test-not-a-real-token"
        for mock in [patch.dict(os.environ, DEEPSEEK_API_KEY=self.token, DEEPSEEK_BASE_URL="https://api.deepseek.com"),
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

    @patch("app.deepseek.httpx.request")
    def test_bupt_no_fallback(self, http):
        with patch.dict(os.environ, DEEPSEEK_BASE_URL=BUPT_URL, BUPT_API_KEY=""):
            with self.assertRaises(ProviderError):
                check_connection()
        with patch.dict(os.environ, DEEPSEEK_BASE_URL="https://other.invalid", BUPT_API_KEY="test"):
            with self.assertRaises(ProviderError):
                check_connection()
        http.assert_not_called()
        with patch.dict(os.environ, DEEPSEEK_BASE_URL=BUPT_URL, BUPT_API_KEY="campus-token"):
            http.return_value = httpx.Response(401, json={"error":{"message":"campus-token"}})
            res = self.client.post("/api/deepseek/check")
            self.assertEqual(res.status_code, 503)
            self.assertNotIn("campus-token", res.text)
            self.assertIn("401", res.text)
            self.assertEqual(http.call_args.args, ("GET", BUPT_URL + "/models"))
            self.assertEqual(http.call_args.kwargs["headers"]["Authorization"], "Bearer campus-token")
            self.assertEqual(self.client.post(self.url, json=self.body).status_code, 409)
        http.assert_called_once()

    @patch("app.deepseek.httpx.request")
    def test_bupt_review_and_usage(self, http):
        seen = []
        def respond(method, url, **kw):
            seen.append((method, url, kw))
            if method == "GET":
                return httpx.Response(200, json={"data":[{"id":"test-flash"}]})
            return httpx.Response(200, json={"choices":[{"finish_reason":"stop",
                "message":{"content":'{"findings":[]}'}}],
                "usage":{"prompt_tokens":24, "completion_tokens":5}})
        http.side_effect = respond
        with patch.dict(os.environ, DEEPSEEK_BASE_URL=BUPT_URL+"/", BUPT_API_KEY="campus-token",
                        BUPT_MODEL="test-flash"):
            config = self.client.get("/api/config")
            self.assertNotIn("campus-token", config.text)
            model = next(m for m in config.json()["review_models"] if m.get("cloud"))
            self.assertEqual(model["name"], selected_model())
            self.assertEqual(model["label"], "北邮网关")
            self.assertEqual(self.client.post(self.url, json=dict(self.body, model=selected_model(),
                             use_memory=True)).status_code, 422)
            rid = self.client.post(self.url, json=dict(self.body, model=selected_model())).json()["id"]
            run = self.wait(rid)
            self.assertEqual(run["status"], "completed")
            self.assertIsNone(run["usage"]["estimated_cny"])
            self.assertEqual(run["usage"]["input_tokens"], 96)
            self.assertEqual(run["usage"]["output_tokens"], 20)
            report = self.client.get(f"/api/runs/{rid}/report").text
            self.assertIn("北邮网关", report)
            self.assertNotIn("¥", report)
            self.assertEqual(len(seen), 5)
            for method, url, kw in seen:
                self.assertFalse(kw["follow_redirects"])
                self.assertEqual(kw["headers"]["Authorization"], "Bearer campus-token")
                if method == "POST":
                    self.assertEqual(url, BUPT_URL+"/chat/completions")
                    self.assertEqual(kw["json"]["model"], "test-flash")
                    self.assertNotIn("thinking", kw["json"])
                    self.assertNotIn("私有片段", str(kw["json"]))
        with self.assertRaises(ProviderError):
            complete("test", [], {}, model="bupt/test-flash")
        self.assertEqual(len(seen), 5)

    @patch("app.deepseek.httpx.request")
    def test_campus_flash_completion(self, http):
        with patch.dict(os.environ, DEEPSEEK_BASE_URL=BUPT_URL, BUPT_API_KEY="campus-token",
                        BUPT_MODEL="deepseek-v4.1-flash-1214"):
            http.return_value = httpx.Response(200, json={"choices":[{"finish_reason":"length",
                "message":{"content":'{"findings":['}}]})
            with self.assertRaisesRegex(ProviderError, "长度上限"):
                complete("test", [], {})
            payload = http.call_args.kwargs["json"]
            self.assertEqual(payload["model"], "deepseek-v4.1-flash-1214")
            self.assertEqual(payload["thinking"]["type"], "disabled")
            self.assertEqual(payload["max_tokens"], 6144)
            self.assertEqual(http.call_args.kwargs["timeout"].read, 225)
            http.assert_called_once()

    @patch("app.deepseek.httpx.request")
    def test_smoke_retries_only_one_timeout_when_requested(self, http):
        from contextlib import redirect_stdout
        from io import StringIO
        from live_deepseek import smoke

        calls = []
        def respond(method, url, **kw):
            if method == "GET":
                return httpx.Response(200, json={"data": [{"id": CLOUD_MODEL}]})
            calls.append(kw["json"])
            if len(calls) == 2:
                raise httpx.ReadTimeout("timeout")
            return httpx.Response(200, json={"choices": [
                {"finish_reason":"stop", "message":{"content":'{"findings":[]}'}}]})

        http.side_effect = respond
        with redirect_stdout(StringIO()):
            smoke(self.client, retry_once=True)
        self.assertEqual(len(calls), 5)
        self.assertEqual(calls[1], calls[-1])
        calls.clear()
        with redirect_stdout(StringIO()), self.assertRaises(SystemExit):
            smoke(self.client)
        self.assertEqual(len(calls), 4)

    def test_switching_keeps_separate_credentials(self):
        path = self.path / ".env"
        configure(path, "sk-official")
        configure(path, "sk-campus", bupt=True)
        content = path.read_text("utf8")
        self.assertIn("BUPT_API_KEY=sk-campus", content)
        self.assertIn("BUPT_MODEL=deepseek-v4.1-flash-1214", content)
        self.assertIn("DEEPSEEK_API_KEY=sk-official", content)
        self.assertIn("DEEPSEEK_BASE_URL="+BUPT_URL, content)
        configure(path, "sk-new")
        self.assertNotIn("DEEPSEEK_BASE_URL=", path.read_text("utf8"))
        self.assertIn("BUPT_API_KEY=sk-campus", path.read_text("utf8"))

    def test_rotate(self):
        path = self.path / ".env"
        path.write_text("HYPOTHESISLAB_PG_PASSWORD=keep\nDEEPSEEK_API_KEY=old\n", encoding="utf8")
        configure(path, "sk-test")
        self.assertEqual(path.read_text(), "HYPOTHESISLAB_PG_PASSWORD=keep\nDEEPSEEK_API_KEY=sk-test\n")
        with self.assertRaises(ValueError):
            configure(path, "invalid")
