"""Warm the per-project vector index locally. Search retries incomplete indexing."""
import logging

from .vector_rag import RagUnavailable


def prepare(store, rag, pid):
    if not rag.dsn:
        return
    with store.connect() as db:
        chunks = [dict(row) for row in db.execute(
            "SELECT c.*, d.name FROM chunks c JOIN documents d ON c.document_id=d.id WHERE d.project_id=?",
            (pid,))]
    try:
        rag.search(pid, chunks, {})
        with store.connect() as db:
            active = {r["id"] for r in db.execute(
                "SELECT c.id FROM chunks c JOIN documents d ON c.document_id=d.id WHERE d.project_id=?", (pid,))}
        rag.remove(pid, [c["id"] for c in chunks if c["id"] not in active])
    except RagUnavailable:
        logging.warning("Local vector indexing deferred until search.")
