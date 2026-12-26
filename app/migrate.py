"""Copy a stopped SQLite workspace to an empty PostgreSQL workspace, atomically."""
import argparse
import os
import sqlite3
from pathlib import Path

from .store import PostgresStore

TABLES = ("projects", "versions", "documents", "knowledge_installations", "chunks",
          "runs", "steps", "decisions", "feedback", "experiments", "run_settings", "agent_events", "review_memory", "evidence_ratings")


def migrate(source, target):
    with sqlite3.connect(source.resolve().as_uri() + "?mode=ro", uri=True) as old:
        old.execute("BEGIN")
        if old.execute("PRAGMA foreign_key_check").fetchone():
            raise ValueError("源数据库存在无效引用")
        if old.execute("SELECT 1 FROM steps WHERE status IN ('queued','running')").fetchone():
            raise ValueError("请先完成审查并停止原服务")
        tables = {r[0] for r in old.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        if not set(TABLES[:9]).issubset(tables):
            raise ValueError("缺少必要数据表，无法导入")
        counts = {}
        with target.connect(write=True) as new:
            for table in TABLES:
                if new.execute(f"SELECT 1 FROM {table} LIMIT 1").fetchone():
                    raise ValueError("目标库已有业务记录，停止迁移")
            for table in TABLES:
                if table not in tables:
                    continue
                cols = [r["column_name"] for r in new.execute(
                    "SELECT column_name FROM information_schema.columns WHERE table_schema=current_schema() "
                    "AND table_name=? AND column_name<>'rowid' ORDER BY ordinal_position", (table,))]
                names = ",".join(cols)
                rows = old.execute(f"SELECT {names} FROM {table} ORDER BY rowid")
                total = 0
                while batch := rows.fetchmany(250):
                    new.executemany(f"INSERT INTO {table} ({names}) VALUES ({','.join('?' for _ in cols)})", batch)
                    total += len(batch)
                if new.execute(f"SELECT count(*) AS n FROM {table}").fetchone()["n"] != total:
                    raise ValueError("目标库行数不一致，已回滚")
                counts[table] = total
        return counts


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("source", type=Path)
    args = parser.parse_args()
    db = PostgresStore(os.environ["HYPOTHESISLAB_DATABASE_DSN"])
    try:
        db.initialize()
        print(migrate(args.source, db))
    finally:
        db.close()
