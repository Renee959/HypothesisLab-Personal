"""Opt-in acceptance test for a disposable Compose deployment on localhost."""
import argparse
from pathlib import Path
import time
import uuid

import httpx

from scenario_data import SAMPLE_PLAN


def verify(client):
    health = client.get("/health").raise_for_status().json()
    if health.get("storage") != "postgres" or health.get("queue") != "celery":
        raise SystemExit("需要 PostgreSQL 和 Celery 模式")
    project = client.post("/api/projects", json={"title":"临时联调 "+uuid.uuid4().hex[:8]}).raise_for_status().json()
    vid = client.post("/api/projects/"+project["id"]+"/versions",
                      json={"content":dict(SAMPLE_PLAN, metrics="仅报告最佳准确率。")}).raise_for_status().json()["id"]
    base = "/api/versions/"+vid
    rid = client.post(base+"/runs",json={"request_id":uuid.uuid4().hex,"model":"规则预审"}).raise_for_status().json()["id"]
    run = "/api/runs/"+rid
    for _ in range(60):
        state = client.get(run).raise_for_status().json()
        if state["status"] == "completed":
            break
        time.sleep(1)
    else:
        raise SystemExit("任务在 60 秒内未完成，请检查 worker 和 Redis")
    if len(state["steps"]) != 4 or '"done":true' not in client.get(run+"/events").raise_for_status().text:
        raise SystemExit("四视角或 SSE 终态异常")
    raw = Path(__file__).resolve().parents[1].joinpath("app/static/example.csv").read_bytes()
    client.put(base+"/experiments?name=example.csv",content=raw).raise_for_status()
    result = client.get(base+"/experiments").raise_for_status().json()[0]
    if abs(result["summary"]["delta"] - 32/12) > 1e-9:
        raise SystemExit("统计结果不一致")
    if result["id"][:8] not in client.get(run+"/report").raise_for_status().text:
        raise SystemExit("报告缺少分析记录")
    print("完成队列、SSE 与实验结果报告检查。")


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--create-test-project", action="store_true", required=True)
    p.add_argument("--port", type=int, default=8000)
    args = p.parse_args()
    with httpx.Client(base_url=f"http://127.0.0.1:{args.port}",trust_env=False,timeout=45) as session:
        verify(session)
