"""Opt-in integration smoke test. Uses synthetic inputs and an isolated database."""
import argparse
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from fastapi.testclient import TestClient

from app.deepseek import selected_model
from app.main import create_app

PLAN = {
    "question": "调整学习率能否提高分类准确率？",
    "hypothesis": "提高学习率有利于分类。",
    "task_type": "合成分类任务",
    "dataset": "1000 条合成样本，二分类。",
    "split": "在全量数据上拟合标准化器后，随机划分训练和测试数据。",
    "comparison": "实验组同时提高学习率并换用新优化器。",
    "controls": "模型结构不变。",
    "metrics": "重复训练五次，仅报告最佳准确率。",
    "training": "未记录随机种子。",
    "constraints": "每次训练十轮。",
}


def smoke(client, retry_once=False):
    pid = client.post("/api/projects", json={"title": "临时合成评测"}).json()["id"]
    vid = client.post(f"/api/projects/{pid}/versions", json={"content": PLAN}).json()["id"]
    start = client.post(f"/api/versions/{vid}/runs", json={
        "model": selected_model(), "request_id": "live-cloud-check", "cloud_consent": True})
    if start.status_code != 202:
        raise SystemExit(start.json()["detail"])
    rid = start.json()["id"]
    deadline = time.monotonic() + (1300 if retry_once else 1000)
    finished = set()
    while time.monotonic() < deadline:
        run = client.get(f"/api/runs/{rid}").json()
        for step in run["steps"]:
            if step["status"] in ("completed", "failed") and step["dimension"] not in finished:
                finished.add(step["dimension"])
                print(step["dimension"], step["status"], step["error"] or "", flush=True)
        if run["status"] not in {"queued", "running"}:
            failures = [step for step in run["steps"] if step["status"] == "failed"]
            if retry_once and len(failures) == 1 and "超时" in (failures[0]["error"] or ""):
                retry_once = False
                role = failures[0]["dimension"]
                print("仅重试超时视角", role, flush=True)
                response = client.post(f"/api/runs/{rid}/retry/{role}", json={"cloud_consent": True})
                if response.status_code != 202:
                    raise SystemExit("重试未获确认")
                finished.discard(role)
                continue
            break
        time.sleep(1)
    if run["status"] != "completed" or len(run["steps"]) != 4 or run["has_excerpts"]:
        raise SystemExit("四视角审查未通过")
    report = client.get(f"/api/runs/{rid}/report")
    if report.status_code != 200 or selected_model() not in report.text:
        raise SystemExit("报告未通过")
    print("报告已验证，风险数量", len(run["issues"]))
    print("已计量调用", run["usage"]["metered_calls"], "输入与输出 tokens",
          run["usage"]["input_tokens"], run["usage"]["output_tokens"])
    checks = [e for e in run["trace"] if e["event"] == "verify"]
    print("原文匹配 / 提交引文", sum(e["verified"] for e in checks), "/", sum(e["submitted"] for e in checks))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="真实 DeepSeek 测试，可能发生四次付费推理。")
    parser.add_argument("--confirm-billable", action="store_true", required=True)
    parser.add_argument("--retry-one-timeout", action="store_true",
                        help="若只有一个视角超时，同意额外付费重试该视角一次")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as folder, TestClient(create_app(Path(folder) / "test.db")) as client:
        smoke(client, args.retry_one_timeout)
