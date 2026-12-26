"""Blind label sheets, independent comparison, arbitration, and offline rescoring."""

import argparse
import csv
import hashlib
import json
from pathlib import Path

from app.store import encode

from .paired import DIM, QUESTIONS, dataset, score


def items():
    return {(case["id"], key): (QUESTIONS[key], case["fields"][key]) for case in dataset() for key in DIM}


def export(path):
    with path.open("x", encoding="utf-8-sig", newline="") as out:
        writer = csv.writer(out, lineterminator="\n")
        writer.writerow(["id", "role", "question", "text", "label", "reason"])
        for pair, fields in items().items():
            writer.writerow([*pair, *fields, "", ""])


def load(path, partial=False):
    source, answers = items(), {}
    with path.open(encoding="utf-8-sig", newline="") as inp:
        for row in csv.DictReader(inp):
            pair = row["id"], row["role"]
            if pair in answers or source.get(pair) != (row["question"], row["text"]):
                raise ValueError(f"标注行重复或原文不一致 {pair}")
            if row["label"] not in ("0", "1") or not (row.get("reason") or "").strip():
                raise ValueError(f"请填写 0 或 1 以及理由。存在歧义时先暂缓计分 {pair}")
            answers[pair] = int(row["label"])
    if not partial and answers.keys() != source.keys():
        raise ValueError("标注未完成")
    return answers


def compare(first, second, decisions=None):
    if first.samefile(second):
        raise ValueError("请提供两位评审各自的标注表")
    a, b = load(first), load(second)
    different = {k for k in a if a[k] != b[k]}
    print("一致", len(a) - len(different), "/", len(a), "分歧", sorted(different))
    if different and not decisions:
        raise ValueError("需要裁决，请单独提交仅含分歧项及理由的表格")
    fixes = load(decisions, partial=True) if decisions else {}
    if fixes.keys() != different:
        raise ValueError("裁决须恰好覆盖全部分歧")
    a.update(fixes)
    return {r["id"]: {d: a[r["id"], d] for d in DIM} for r in dataset()}


def rescore(path, labels):
    report = json.loads(path.read_text("utf8"))
    if report["dataset_sha256"] != hashlib.sha256(encode(dataset()).encode()).hexdigest():
        raise ValueError("预测与当前数据集版本不匹配")
    rows = report["rows"]
    expected = {(i, mode) for i in labels for mode in ("one", "four")}
    if len(rows) != len(expected) or {(r["id"], r["mode"]) for r in rows} != expected:
        raise ValueError("预测记录缺失或重复")
    for row in rows:
        if set(row["pred"]) != set(DIM) or any(
            type(v) is not int or v not in (0, 1, 2) for v in row["pred"].values()
        ):
            raise ValueError("预测格式错误")
    scorer = score
    if report.get("protocol") == "field-evidence-v3":
        from .grounded import stats
        scorer = stats
    return {m: scorer([r for r in rows if r["mode"] == m], labels) for m in ("one", "four")}


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    group = p.add_mutually_exclusive_group(required=True)
    group.add_argument("--export", type=Path)
    group.add_argument("--pair", nargs=2, type=Path)
    p.add_argument("--resolve", type=Path)
    p.add_argument("--results", nargs="+", type=Path, default=[])
    args = p.parse_args()
    if args.export:
        export(args.export)
    else:
        labels = compare(*args.pair, args.resolve)
        for path in args.results:
            print(path.name, json.dumps(rescore(path, labels)))
