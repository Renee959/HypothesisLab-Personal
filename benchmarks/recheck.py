"""Optional isolated follow-up. Never change the primary benchmark or retry timeouts."""

import argparse
import json
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from app.deepseek import BUPT_PREFIX, check_connection, selected_model

from .grounded import (
    BUDGET,
    DIM,
    PROMPT,
    PROTOCOL,
    QUESTIONS,
    dataset,
    digest,
    infer,
    schema,
)


def pending(report):
    cases = dataset()
    by_id = {case["id"]: case["fields"] for case in cases}
    if (
        report["protocol"] != PROTOCOL
        or report["dataset_sha256"] != digest(cases)
        or report["prompt_sha256"] != digest([PROMPT, QUESTIONS, schema(DIM), BUDGET])
    ):
        raise ValueError("protocol mismatch")
    targets = {}
    for row in report["rows"]:
        for call in row["calls"]:
            if call.get("error") != "incomplete":
                continue
            keys = tuple(call["keys"])
            if keys != DIM and not (len(keys) == 1 and keys[0] in DIM):
                raise ValueError("unknown field")
            if call["output"] != BUDGET * len(keys):
                continue
            targets[(row["id"], keys)] = by_id[row["id"]]
    return targets


def main():
    cli = argparse.ArgumentParser()
    cli.add_argument("--confirm-billable", action="store_true", required=True)
    cli.add_argument("--limit", type=int, required=True, choices=range(1, 11))
    cli.add_argument("--out", type=Path, required=True)
    args = cli.parse_args()
    report = json.loads(
        Path(__file__).with_name("results").joinpath("evidence-bupt.json").read_text("utf8")
    )
    model = selected_model()
    targets = pending(report)
    if model != report["model"] or not model.startswith(BUPT_PREFIX) or not 0 < len(targets) <= args.limit:
        raise SystemExit("核对模型与调用上限")
    check_connection(model)

    def retry(entry):
        (cid, keys), fields = entry
        result = infer(model, fields, keys, budget=768)
        return dict(id=cid, mode="one" if len(keys) > 1 else "four", call=result)

    with (
        args.out.open("x", encoding="utf8", newline="\n") as handle,
        ThreadPoolExecutor(max_workers=3) as pool,
    ):
        results = list(pool.map(retry, targets.items()))
        json.dump(
            dict(model=model, original_sha256=digest(report), budget=768, results=results),
            handle,
            ensure_ascii=False,
            indent=2,
        )
        handle.write("\n")
        print("Follow-up completed", sum("error" not in r["call"] for r in results), "/", len(results))


if __name__ == "__main__":
    main()
