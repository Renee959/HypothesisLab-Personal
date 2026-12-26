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


def smoke(client):
    pid = client.post("/api/projects", json={"title": "临时合成评测"}).json()["id"]
    vid = client.post(f"/api/projects/{pid}/versions", json={"content": PLAN}).json()["id"]
    start = client.post(f"/api/versions/{vid}/runs", json={
        "model": selected_model(), "request_id": "live-cloud-check", "cloud_consent": True})
    if start.status_code != 202:
        raise SystemExit(start.json()["detail"])
    rid = start.json()["id"]
    deadline = time.monotonic() + 420
    while time.monotonic() < deadline:
        run = client.get(f"/api/runs/{rid}").json()
        if run["status"] not in {"queued", "running"}:
            break
        time.sleep(1)
    for step in run["steps"]:
        print(step["dimension"], step["status"], step["error"] or "")
    if run["status"] != "completed" or len(run["steps"]) != 4 or run["has_excerpts"]:
        raise SystemExit("四视角审查未通过")
    report = client.get(f"/api/runs/{rid}/report")
    if report.status_code != 200 or selected_model() not in report.text:
        raise SystemExit("报告未通过")
    print("报告已验证，风险数量", len(run["issues"]))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="真实 DeepSeek 测试，可能发生四次付费推理。")
    parser.add_argument("--confirm-billable", action="store_true", required=True)
    parser.parse_args()
    with tempfile.TemporaryDirectory() as folder, TestClient(create_app(Path(folder) / "test.db")) as client:
        smoke(client)
