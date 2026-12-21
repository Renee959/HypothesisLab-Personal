"""Project-scoped BGE-M3 retrieval with a persistent PostgreSQL vector cache."""

import math
import os
from itertools import islice

import httpx

from .domain import DIMENSIONS
from .local_models import ollama_url
from .retrieval import QUERIES, keyword_ranks


MODEL = "bge-m3"
DIMENSIONS_COUNT = 1024
SCHEMA = """
CREATE TABLE IF NOT EXISTS hypothesislab_embeddings (
    project_id text NOT NULL,
    chunk_id text NOT NULL,
    model text NOT NULL,
    embedding vector(1024) NOT NULL,
    PRIMARY KEY (project_id, chunk_id, model)
)
"""


class RagUnavailable(Exception):
    """An actionable error safe to show in the UI."""


def review_query(plan, dimension):
    fields = "。".join(plan[field][:700] for field in QUERIES[dimension] if plan[field])
    return f"{DIMENSIONS[dimension][1]}\n{fields}"


def vector_literal(values):
    if (not isinstance(values, list) or len(values) != DIMENSIONS_COUNT
            or not all(type(value) in {float, int} and math.isfinite(value) for value in values)
            or not any(values)):
        raise RagUnavailable("BGE-M3 返回了无效向量，预期为 1024 维非零向量")
    return "[" + ",".join(map(str, values)) + "]"


class VectorRAG:
    def __init__(self, dsn=None):
        self.dsn = dsn or os.getenv("HYPOTHESISLAB_VECTOR_DSN")
        self.model = MODEL

    def embed(self, texts):
        try:
            response = httpx.post(
                f"{ollama_url()}/api/embed",
                json={"model": self.model, "input": texts},
                timeout=httpx.Timeout(240, connect=4),
                trust_env=False,
            )
            if response.status_code == 404:
                raise RagUnavailable("本地 Ollama 缺少 BGE-M3，请运行 ollama pull bge-m3")
            response.raise_for_status()
            vectors = response.json()["embeddings"]
            if not isinstance(vectors, list) or len(vectors) != len(texts):
                raise ValueError("wrong embedding count")
            return [vector_literal(item) for item in vectors]
        except httpx.HTTPError:
            raise RagUnavailable("无法使用本地 Ollama 的 BGE-M3，请检查服务状态") from None
        except (ValueError, KeyError, TypeError, OverflowError):
            raise RagUnavailable("BGE-M3 返回了无效的向量结果") from None

    def search(self, project_id, chunks, queries, limit=4):
        if not chunks:
            return {name: [] for name in queries}
        if not self.dsn:
            raise RagUnavailable("尚未连接 PostgreSQL，请使用个人版 Compose 或设置 HYPOTHESISLAB_VECTOR_DSN")
        try:
            import psycopg
        except ImportError:
            raise RagUnavailable("缺少 PostgreSQL 驱动，请重新安装 requirements.txt") from None

        by_id = {chunk["id"]: chunk for chunk in chunks}
        ids = list(by_id)
        try:
            with psycopg.connect(self.dsn, connect_timeout=5, autocommit=True) as db:
                with db.transaction():
                    db.execute("SELECT pg_advisory_xact_lock(722154032)")
                    if not db.execute("SELECT to_regclass('hypothesislab_embeddings')").fetchone()[0]:
                        if not db.execute("SELECT 1 FROM pg_extension WHERE extname='vector'").fetchone():
                            db.execute("CREATE EXTENSION IF NOT EXISTS vector")
                        db.execute(SCHEMA)
                indexed = {row[0] for row in db.execute(
                    "SELECT chunk_id FROM hypothesislab_embeddings WHERE project_id=%s AND model=%s AND chunk_id=ANY(%s)",
                    (project_id, self.model, ids),
                )}
                missing = iter(chunk_id for chunk_id in ids if chunk_id not in indexed)
                while batch := list(islice(missing, 4)):
                    vectors = self.embed([f"{by_id[i]['name']}\n{by_id[i]['text']}" for i in batch])
                    with db.transaction(), db.cursor() as cursor:
                        cursor.executemany(
                            """INSERT INTO hypothesislab_embeddings VALUES (%s,%s,%s,%s::vector)
                               ON CONFLICT (project_id,chunk_id,model) DO NOTHING""",
                            [(project_id, chunk_id, self.model, vector) for chunk_id, vector in zip(batch, vectors)],
                        )
                if not queries:
                    return {}
                vectors = self.embed(list(queries.values()))
                results = {}
                for (name, query), vector in zip(queries.items(), vectors):
                    candidates = db.execute(
                        """SELECT chunk_id, 1 - (embedding <=> %s::vector) AS similarity
                           FROM hypothesislab_embeddings
                           WHERE project_id=%s AND model=%s AND chunk_id=ANY(%s)
                           ORDER BY similarity DESC, chunk_id LIMIT %s""",
                        (vector, project_id, self.model, ids, limit * 3),
                    ).fetchall()
                    ranked = {chunk_id: 1 / (20 + position)
                              for position, (chunk_id, _) in enumerate(candidates, 1)}
                    for position, chunk_id in enumerate(keyword_ranks(query, chunks, limit * 2), 1):
                        ranked[chunk_id] = ranked.get(chunk_id, 0) + 0.8 / (20 + position)
                    similarity = dict(candidates)
                    top = sorted(ranked, key=lambda chunk_id: (-ranked[chunk_id], chunk_id))[:limit]
                    results[name] = [
                        dict(by_id[chunk_id], similarity=round(float(similarity[chunk_id]), 4))
                        if chunk_id in similarity else dict(by_id[chunk_id], similarity=None)
                        for chunk_id in top
                    ]
                return results
        except psycopg.Error:
            raise RagUnavailable("无法读取 pgvector 索引，请检查 PostgreSQL 连接及 vector 扩展权限") from None

    def remove(self, project_id, chunk_ids):
        if not self.dsn or not chunk_ids:
            return
        try:
            import psycopg
            with psycopg.connect(self.dsn, connect_timeout=3) as db:
                if db.execute("SELECT to_regclass('hypothesislab_embeddings')").fetchone()[0]:
                    db.execute("DELETE FROM hypothesislab_embeddings WHERE project_id=%s AND chunk_id=ANY(%s)",
                               (project_id, chunk_ids))
        except ImportError:
            return
        except psycopg.Error:
            # SQLite's active chunk IDs are authoritative, so stale cache rows cannot be returned.
            return
