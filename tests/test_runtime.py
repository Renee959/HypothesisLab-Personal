import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from app.agent import Action, investigate
from app.context import handoff
from app.domain import DIMENSIONS
from app.mcp_client import execute
from app.review import Worker, add_run, run_view
from app.rules import check_rules
from app.store import Store, add_project, add_version, utc
from app.usage import counted, summarize, track
from benchmarks.review import BASE
from configure_deepseek import configure

MODEL = "qwen2.5:1.5b"
PLAN = dict(BASE, split="先对全量数据标准化，再划分训练和测试数据。")
EMPTY = {d: [] for d in DIMENSIONS}


class RuntimeTests(unittest.TestCase):
    def test_mcp_stdio(self):
        result = execute(Action(tool="read_field", argument="split"), PLAN, "data", [])
        self.assertEqual(result, [{"source_id": "plan:split", "text": PLAN["split"]}])
        docs = [{"id": "d", "text": "训练模型之前对数据进行标准化"}]
        hits = execute(Action(tool="search_evidence", argument="标准化"), PLAN, "data", docs)
        self.assertEqual(hits[0]["source_id"], "doc:d")
        self.assertTrue(execute(Action(tool="check_design", argument=""), PLAN, "data", []))

    def test_transport_down(self):
        events = []
        with patch("app.mcp_client.execute", side_effect=RuntimeError("private")):
            result = investigate(
                PLAN,
                "data",
                [],
                MODEL,
                lambda name, **x: events.append(name),
                lambda *args: Action(tool="check_design", argument=""),
                mcp=True,
            )
        self.assertEqual(events, ["plan", "transport_error", "stop"])
        self.assertEqual(result, [])

    def test_context_isolation_retry_and_order(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = Store(Path(tmp) / "db.sqlite")
            store.initialize()
            with store.connect(True) as db:
                pid = add_project(db, "first")
                parent = add_version(db, pid, None, PLAN)
                other = add_project(db, "another")
                for version, text in [
                    (parent, "private-note"),
                    (add_version(db, other, None, PLAN), "foreign"),
                    (add_version(db, pid, None, PLAN), "sibling"),
                ]:
                    previous = add_run(db, version, "previous", MODEL, EMPTY)
                    db.execute("UPDATE steps SET status='completed' WHERE run_id=?", (previous,))
                    for i in range(4):
                        db.execute(
                            "INSERT INTO decisions VALUES (?,?,?,?,?,?,?)",
                            (previous, str(i), "reject", text * 40, "", None, utc()),
                        )
                child = add_version(db, pid, parent["id"], PLAN)
                rid = add_run(db, child, "current", MODEL, EMPTY, "tools", True)
                db.execute("SAVEPOINT check_expiry")
                db.execute("UPDATE decisions SET updated='2010-01-01T00:00:00+00:00'")
                newer=add_version(db,pid,child["id"],PLAN)
                expired=add_run(db,newer,"expired",MODEL,EMPTY,"tools",True)
                self.assertEqual(handoff(db,expired,"data")[0],[])
                db.execute("ROLLBACK TO check_expiry")
                db.execute("RELEASE check_expiry")
                db.execute("DELETE FROM decisions")
                notes, peers = handoff(db, rid, "data")
                self.assertEqual(len(notes), 3)
                self.assertTrue(all(n["note"] == ("private-note" * 40)[:200] for n in notes))
                self.assertEqual(peers, [])
                self.assertEqual(handoff(db, previous, "data"), ([], []))

            class Reviewer:
                def review(self, plan, role, candidates, model, *, observations):
                    counted(dict(prompt_eval_count=100, eval_count=10))
                    return check_rules(plan, role)

            worker = Worker(store, Reviewer())
            with patch("app.agent.choose", return_value=Action(tool="finish", argument="")):
                for _ in DIMENSIONS:
                    item = worker.claim()
                    self.assertIsNone(worker.claim())
                    worker.handle(item)
            with store.connect() as db:
                run = run_view(db, rid)
                self.assertEqual(run["status"], "completed")
                self.assertEqual(run["usage"]["input_tokens"], 400)
                self.assertNotIn("private-note", json.dumps(run))
                self.assertTrue(any(e.get("peers") for e in run["trace"]))

    def test_cloud_metering_and_cleanup(self):
        events = []

        def log(event, **fields):
            events.append(dict(event=event, dimension="data", attempt=1, elapsed_ms=40, **fields))

        with track(log):
            counted(
                {"usage": dict(prompt_tokens=100, completion_tokens=10, prompt_cache_hit_tokens=50)}, True
            )
            counted({"usage": {}}, True)
        counted({"usage": {}}, True)
        result = summarize(events)
        self.assertEqual(result["work_ms"], 40)
        self.assertEqual(result["estimated_cny"], [0.000091, 0.000182])
        self.assertEqual(result["unmetered_calls"], 1)
        self.assertEqual(result["metered_calls"], 1)

    def test_duplicate_config(self):
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / ".env"
            with self.assertRaises(ValueError):
                configure(target, "sk-example" * 2)
            self.assertFalse(target.exists())
