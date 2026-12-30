"""Bounded hints. Historical notes and peer flags never become evidence."""

import json
from datetime import datetime, timezone, timedelta

from .retrieval import QUERIES
from .store import encode


def freeze(db, version, rid, contexts=None):
    """Select a bounded snapshot from the parent branch. Never turn notes into evidence."""
    from .review import run_view
    rows=db.execute("""
        WITH RECURSIVE lineage(id,parent_id,number,content) AS (
            SELECT id,parent_id,number,content FROM versions WHERE id=? AND project_id=?
            UNION
            SELECT v.id,v.parent_id,v.number,v.content FROM versions v JOIN lineage l ON v.id=l.parent_id
            WHERE v.project_id=?
        )
        SELECT * FROM lineage ORDER BY number DESC LIMIT 20
    """,(version["parent_id"],version["project_id"],version["project_id"])).fetchall()
    cutoff=(datetime.now(timezone.utc)-timedelta(days=90)).isoformat(timespec="seconds")
    notes,seen,changed=[],set(),set()
    for ancestor in rows:
        content=json.loads(ancestor["content"])
        changed.update(k for k,v in content.items() if version["content"].get(k)!=v)
        for run in db.execute("SELECT id FROM runs WHERE version_id=? ORDER BY created DESC,id LIMIT 10",
                              (ancestor["id"],)).fetchall():
            # Current human ratings and original frozen quoted sources are authoritative.
            view=run_view(db,run["id"])
            issues={i["id"]:i for i in view["issues"]}
            decisions=db.execute("SELECT * FROM decisions WHERE run_id=? ORDER BY updated DESC,issue_id",
                                 (run["id"],)).fetchall()
            for d in decisions:
                issue=issues.get(d["issue_id"])
                key=(issue["field"],issue["category"],issue["title"]) if issue else (d["issue_id"],)
                if key in seen:
                    continue
                seen.add(key)
                if d["updated"]<cutoff or d["action"] not in ("accept","edit","reject","resolve"):
                    continue
                text=d["note"] or d["replacement"]
                if not text:
                    continue
                note=dict(version=ancestor["number"],decision=d["action"],note=text[:200])
                if not issue:
                    # Old notes without a linked proposal apply only to an identical plan.
                    if d["proposal_id"] or changed:
                        continue
                else:
                    p=next((x for x in issue["proposals"] if x["id"]==d["proposal_id"]),None)
                    if not p or p.get("rating") in ("unrelated","contradicts"):
                        continue
                    role=p["dimension"]
                    if changed.intersection((*QUERIES[role],p["field"],"question","task_type")):
                        continue
                    if any(ref["source_id"].startswith("plan:") and ref["source_id"][5:] in changed
                           for ref in p["evidence"]):
                        continue
                    active={"doc:"+x["id"]:x["text"] for x in (contexts or {}).get(role,[])}
                    if any(ref["source_id"].startswith("doc:") and
                           ref["quote"] not in active.get(ref["source_id"],"") for ref in p["evidence"]):
                        continue
                    note.update(role=role,field=p["field"],category=p["category"])
                notes.append(note)
                if len(notes)>=12:
                    break
            if len(notes)>=12:
                break
        if len(notes)>=12:
            break
    db.execute("INSERT INTO review_memory(run_id,notes) VALUES (?,?)",(rid,encode(notes)))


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
    return [x for x in memory if x.get("role",role)==role][:3], flags[:3]
