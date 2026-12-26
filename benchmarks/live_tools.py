"""One synthetic data review with a real local planner, MCP and reviewer."""

import argparse
import time
from pathlib import Path

from app.review import LocalReviewer, perform_review
from app.store import encode
from app.usage import summarize, track
from benchmarks.review import BASE


def run(model, out=None):
    start = time.monotonic()
    events = []

    def emit(event, **fields):
        row = dict(
            event=event,
            dimension="data",
            attempt=1,
            elapsed_ms=int((time.monotonic() - start) * 1000),
            **fields,
        )
        events.append(row)
        print(encode(row), flush=True)

    plan = dict(BASE, split="先对全量数据标准化，再划分训练和测试数据。")
    with track(emit):
        findings = perform_review(LocalReviewer(), plan, "data", [], model, "mcp", emit)
    tools = sum(e.get("transport") == "mcp" for e in events)
    summary = dict(model=model, usage=summarize(events), findings=len(findings), mcp_calls=tools)
    print(encode(summary))
    if out:
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(encode({"summary": summary, "events": events}) + "\n", encoding="utf8")
    if any(e["event"] in ("transport_error", "plan_error") for e in events):
        raise SystemExit("工具流程已降级，检查上方事件")
    if not tools:
        print("本次没有执行工具，请用 test_runtime.py 单独验证三种工具。")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--model", choices=["qwen2.5:1.5b", "qwen2.5:3b", "qwen2.5:7b"], default="qwen2.5:1.5b"
    )
    parser.add_argument("--out", type=Path)
    args = parser.parse_args()
    run(args.model, args.out)
