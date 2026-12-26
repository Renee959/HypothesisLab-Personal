import json
import os
import sqlite3
import uuid
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS projects (
    id TEXT PRIMARY KEY, title TEXT NOT NULL, created TEXT NOT NULL,
    description TEXT NOT NULL DEFAULT '', objective TEXT NOT NULL DEFAULT ''
);
CREATE TABLE IF NOT EXISTS versions (
    id TEXT PRIMARY KEY, project_id TEXT NOT NULL REFERENCES projects(id),
    parent_id TEXT REFERENCES versions(id), source_run TEXT, fingerprint TEXT,
    number INTEGER NOT NULL, content TEXT NOT NULL, changes TEXT NOT NULL,
    created TEXT NOT NULL, UNIQUE(project_id,number), UNIQUE(source_run,fingerprint)
);
CREATE TABLE IF NOT EXISTS documents (
    id TEXT PRIMARY KEY, project_id TEXT NOT NULL REFERENCES projects(id),
    name TEXT NOT NULL, kind TEXT NOT NULL, url TEXT NOT NULL,
    digest TEXT NOT NULL, created TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS knowledge_installations (
    project_id TEXT PRIMARY KEY REFERENCES projects(id)
);
CREATE TABLE IF NOT EXISTS chunks (
    id TEXT PRIMARY KEY, document_id TEXT NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
    locator TEXT NOT NULL, text TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS runs (
    id TEXT PRIMARY KEY, version_id TEXT NOT NULL REFERENCES versions(id),
    request_id TEXT NOT NULL, model TEXT NOT NULL, created TEXT NOT NULL,
    UNIQUE(version_id,request_id)
);
CREATE TABLE IF NOT EXISTS steps (
    run_id TEXT NOT NULL REFERENCES runs(id), dimension TEXT NOT NULL,
    status TEXT NOT NULL, context TEXT NOT NULL, findings TEXT NOT NULL DEFAULT '[]',
    attempts INTEGER NOT NULL DEFAULT 0, claim TEXT, lease INTEGER, error TEXT,
    PRIMARY KEY(run_id,dimension)
);
CREATE TABLE IF NOT EXISTS run_settings (
    run_id TEXT PRIMARY KEY REFERENCES runs(id), strategy TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS review_memory (
    run_id TEXT PRIMARY KEY REFERENCES runs(id), notes TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS evidence_ratings (
    run_id TEXT NOT NULL REFERENCES runs(id), issue_id TEXT NOT NULL, proposal_id TEXT NOT NULL,
    verdict TEXT NOT NULL, updated TEXT NOT NULL, PRIMARY KEY(run_id,issue_id,proposal_id)
);
CREATE TABLE IF NOT EXISTS agent_events (
    run_id TEXT NOT NULL REFERENCES runs(id), dimension TEXT NOT NULL,
    attempt INTEGER NOT NULL, seq INTEGER NOT NULL, payload TEXT NOT NULL,
    PRIMARY KEY(run_id, dimension, attempt, seq)
);
CREATE TABLE IF NOT EXISTS decisions (
    run_id TEXT NOT NULL REFERENCES runs(id), issue_id TEXT NOT NULL,
    action TEXT NOT NULL, note TEXT NOT NULL, replacement TEXT NOT NULL,
    proposal_id TEXT, updated TEXT NOT NULL, PRIMARY KEY(run_id,issue_id)
);
CREATE TABLE IF NOT EXISTS experiments (
    id TEXT PRIMARY KEY, version_id TEXT NOT NULL REFERENCES versions(id),
    digest TEXT NOT NULL, params TEXT NOT NULL, name TEXT NOT NULL, content TEXT NOT NULL,
    summary TEXT NOT NULL, created TEXT NOT NULL, UNIQUE(version_id,digest,params)
);
CREATE TABLE IF NOT EXISTS feedback (
    id TEXT PRIMARY KEY, version_id TEXT NOT NULL REFERENCES versions(id),
    issue_id TEXT, data TEXT NOT NULL, created TEXT NOT NULL
);
"""


def key():
    return uuid.uuid4().hex


def utc():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def encode(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def decode(row, *columns):
    if row is None:
        return None
    data = dict(row)
    for col in columns:
        data[col] = json.loads(data[col])
    return data


class Store:
    backend = "sqlite"

    def close(self):
        pass

    def __init__(self, path: Path):
        self.path = path

    @contextmanager
    def connect(self, write=False):
        con = sqlite3.connect(self.path, timeout=10)
        con.row_factory = sqlite3.Row
        try:
            con.execute("PRAGMA foreign_keys=ON")
            if write:
                con.execute("BEGIN IMMEDIATE")
            yield con
            con.commit()
        except BaseException:
            con.rollback()
            raise
        finally:
            con.close()

    def initialize(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.connect() as db:
            db.execute("PRAGMA journal_mode=WAL")
            db.executescript(SCHEMA)
        with self.connect(write=True) as db:
            columns = {row["name"] for row in db.execute("PRAGMA table_info(projects)")}
            if "description" not in columns:
                db.execute("ALTER TABLE projects ADD COLUMN description TEXT NOT NULL DEFAULT ''")
            if "objective" not in columns:
                db.execute("ALTER TABLE projects ADD COLUMN objective TEXT NOT NULL DEFAULT ''")


def add_project(db, title, description="", objective=""):
    pid = key()
    db.execute("INSERT INTO projects (id,title,created,description,objective) VALUES (?,?,?,?,?)",
               (pid, title, utc(), description, objective))
    return pid


def add_version(db, pid, parent_id, content, changes=None, run_id=None, fingerprint=None):
    vid = key()
    number = db.execute("SELECT COALESCE(MAX(number),0)+1 AS next_number FROM versions WHERE project_id=?", (pid,)).fetchone()["next_number"]
    db.execute("INSERT INTO versions VALUES (?,?,?,?,?,?,?,?,?)",
               (vid, pid, parent_id, run_id, fingerprint, number, encode(content), encode(changes or []), utc()))
    return get_version(db, vid)


def get_version(db, vid):
    return decode(db.execute("SELECT * FROM versions WHERE id=?", (vid,)).fetchone(), "content", "changes")


def add_document(db, pid, name, kind, url, digest, chunks):
    did = key()
    db.execute("INSERT INTO documents VALUES (?,?,?,?,?,?,?)", (did, pid, name, kind, url, digest, utc()))
    db.executemany("INSERT INTO chunks VALUES (?,?,?,?)", [(key(), did, loc, text) for loc, text in chunks])
    return did


class PostgresSession:
    """Translate positional placeholders only for the fixed, internal SQL templates."""
    def __init__(self, conn):
        self.conn = conn

    def execute(self, sql, args=()):
        return self.conn.execute(sql.replace("?", "%s"), args or None)

    def executemany(self, sql, rows):
        with self.conn.cursor() as cur:
            cur.executemany(sql.replace("?", "%s"), rows)


class PostgresStore:
    backend = "postgres"

    def __init__(self, dsn):
        from psycopg.rows import dict_row
        from psycopg_pool import ConnectionPool

        self.pool = ConnectionPool(dsn, min_size=1, max_size=6, timeout=12, open=False,
                                   kwargs={"row_factory": dict_row, "connect_timeout": 5})

    @contextmanager
    def connect(self, write=False):
        with self.pool.connection() as con, con.transaction():
            if write:
                # One personal workspace. Keep write sections short, never run inference here.
                con.execute("SELECT pg_advisory_xact_lock(722154033)")
            yield PostgresSession(con)

    def initialize(self):
        self.pool.open(wait=True, timeout=15)
        with self.connect(write=True) as db:
            for statement in SCHEMA.split(";"):
                if not statement.strip():
                    continue
                # Stable insert ordering matching SQLite's implicit rowid.
                ddl = statement.rstrip().removesuffix(")") + ", rowid BIGSERIAL UNIQUE)"
                db.execute(ddl)

    def close(self):
        self.pool.close()


def configured_store(path=None):
    dsn = os.getenv("HYPOTHESISLAB_DATABASE_DSN")
    if dsn and path is None:
        return PostgresStore(dsn)
    return Store(Path(path or os.getenv("HYPOTHESISLAB_DB", "data/hypothesislab.sqlite3")))
