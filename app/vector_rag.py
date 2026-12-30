"""Project-scoped BGE-M3 retrieval with a persistent PostgreSQL vector cache."""

import math
import os
from itertools import islice

import httpx

from .domain import DIMENSIONS
from .local_models import ollama_url
from .retrieval import QUERIES, keyword_ranks, tokens, expanded_query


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


def rerank(query, by_id, candidates, lexical, limit):
    """Reciprocal rank fusion, query-document feature reranking, duplicate suppression."""
    semantic = dict(candidates)
    fused = {}
    for weight, ranking in [(1.,semantic),(.8,lexical)]:
        for position,cid in enumerate(ranking,1):
            if cid in by_id:
                fused[cid] = fused.get(cid,0.) + weight/(20+position)
    wanted=set(tokens(expanded_query(query)))
    ranked=[]
    for cid,rrf in fused.items():
        row=by_id[cid]
        content=set(tokens(row["text"]))
        coverage=len(content & wanted)/max(1,len(wanted))
        title=len(set(tokens(row["name"]+" "+row.get("locator",""))) & wanted)/max(1,len(wanted))
        similarity=semantic.get(cid)
        dense=max(0.,float(similarity or 0))
        score=.45*rrf*21/1.8 + .30*dense + .15*coverage + .10*title
        ranked.append(dict(row, similarity=round(float(similarity),4) if similarity is not None else None,
                           rrf=round(rrf,6),rerank=round(score,6),coverage=round(coverage,4)))
    seen=set()
    output=[]
    for hit in sorted(ranked,key=lambda h:(-h["rerank"],h["id"])):
        signature=" ".join(hit["text"].split())
        if signature not in seen:
            seen.add(signature)
            output.append(hit)
            if len(output)>=limit:
                break
    return output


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
                    results[name] = rerank(query, by_id, candidates,
                                           keyword_ranks(query, chunks, limit * 3), limit)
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
