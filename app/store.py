import json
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
CREATE TABLE IF NOT EXISTS decisions (
    run_id TEXT NOT NULL REFERENCES runs(id), issue_id TEXT NOT NULL,
    action TEXT NOT NULL, note TEXT NOT NULL, replacement TEXT NOT NULL,
    proposal_id TEXT, updated TEXT NOT NULL, PRIMARY KEY(run_id,issue_id)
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
    number = db.execute("SELECT COALESCE(MAX(number),0)+1 FROM versions WHERE project_id=?", (pid,)).fetchone()[0]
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
