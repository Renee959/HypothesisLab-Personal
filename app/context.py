"""Bounded hints. Historical notes and peer flags never become evidence."""

import json

from .retrieval import QUERIES
from .store import encode


def freeze(db, version, rid):
    rows = db.execute(
        """
        WITH RECURSIVE lineage(id, parent_id, number) AS (
            SELECT id, parent_id, number FROM versions WHERE id=? AND project_id=?
            UNION
            SELECT v.id,v.parent_id,v.number FROM versions v JOIN lineage l ON v.id=l.parent_id
            WHERE v.project_id=?
        )
        SELECT l.number, d.action, d.note, d.replacement
        FROM lineage l JOIN runs r ON r.version_id=l.id JOIN decisions d ON d.run_id=r.id
        WHERE d.action IN ('accept','edit','reject','resolve') AND (d.note<>'' OR d.replacement<>'')
        ORDER BY l.number DESC, d.updated DESC, d.issue_id, d.run_id LIMIT 3
    """,
        (version["parent_id"], version["project_id"], version["project_id"]),
    )
    notes = [
        dict(version=r["number"], decision=r["action"], note=(r["note"] or r["replacement"])[:200])
        for r in rows
    ]
    db.execute("INSERT INTO review_memory(run_id,notes) VALUES (?,?)", (rid, encode(notes)))


def handoff(db, rid, role):
    row = db.execute("SELECT notes FROM review_memory WHERE run_id=?", (rid,)).fetchone()
    memory = json.loads(row["notes"]) if row else []
    flags = []
    for step in db.execute(
        """SELECT dimension, findings FROM steps
            WHERE run_id=? AND status='completed' AND dimension<>? ORDER BY rowid""",
        (rid, role),
    ):
        for finding in json.loads(step["findings"]):
            if finding.get("evidence") and finding["judgment"] != "insufficient":
                flags.append(
                    dict(peer=step["dimension"], field=finding["field"], category=finding["category"])
                )
    flags.sort(key=lambda f: f["field"] not in QUERIES[role])
    return memory, flags[:3]
