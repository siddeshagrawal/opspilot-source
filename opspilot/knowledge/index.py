import json
import logging
import math
from pathlib import Path
import sqlite3
import threading
from time import perf_counter

import chromadb
from chromadb.config import Settings as ChromaSettings

from opspilot.knowledge.embeddings import tokens
from opspilot.knowledge.ingestion import fingerprint, load_corpus
from opspilot.schemas import RetrievedEvidence

INDEX_LOCK = threading.RLock()
logger = logging.getLogger("opspilot.knowledge")


class IndexNotReady(ValueError):
    pass


def reciprocal_rank_fusion(rankings, k=60):
    scores = {}
    for ranking in rankings:
        for rank, chunk_id in enumerate(dict.fromkeys(ranking), 1):
            scores[chunk_id] = scores.get(chunk_id, 0.0) + 1 / (k + rank)
    return sorted(scores, key=lambda key: (-scores[key], key)), scores


class KnowledgeIndex:
    def __init__(self, root, embeddings):
        self.embeddings = embeddings
        # Provider/model/dimension and schema are strict persistent namespaces, never mixed.
        self.path = Path(root) / fingerprint({"identity": embeddings.identity, "schema": 1})[:20]
        self.path.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(str(self.path / "keyword.db"), check_same_thread=False, timeout=30)
        self.db.row_factory = sqlite3.Row
        self.db.executescript("""
        PRAGMA journal_mode=WAL;
        CREATE TABLE IF NOT EXISTS manifest (key TEXT PRIMARY KEY, value TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS chunks(id TEXT PRIMARY KEY, payload TEXT NOT NULL);
        CREATE VIRTUAL TABLE IF NOT EXISTS search USING fts5(id UNINDEXED, text, tokenize='unicode61');
        """)
        self.client = chromadb.PersistentClient(path=str(self.path / "chroma"),
            settings=ChromaSettings(anonymized_telemetry=False))
        self.collection = self.client.get_or_create_collection("opspilot", embedding_function=None,
            metadata={"hnsw:space": "cosine", "embedding_identity": embeddings.identity})
        if self.collection.metadata.get("embedding_identity") != embeddings.identity:
            raise IndexNotReady("Embedding identity mismatch")

    def _manifest(self):
        return dict(self.db.execute("SELECT key,value FROM manifest").fetchall())

    def _chunks(self):
        return {row["id"]: json.loads(row["payload"]) for row in self.db.execute("SELECT * FROM chunks")}

    def _validate(self):
        manifest = self._manifest()
        if manifest.get("ready") != "true":
            raise IndexNotReady("Knowledge index missing or incomplete; run ingestion/rebuild")
        chunks = self._chunks()
        found = self.collection.get(include=["metadatas", "documents"])
        if set(found["ids"]) != set(chunks):
            raise IndexNotReady("Vector/keyword index mismatch; run ingestion/rebuild")
        for i, chunk_id in enumerate(found["ids"]):
            if found["metadatas"][i].get("content_hash") != chunks[chunk_id]["content_hash"] or found["documents"][i] != chunks[chunk_id]["text"]:
                raise IndexNotReady("Vector content mismatch; rebuild required")
        fts = {r[0]: r[1] for r in self.db.execute("SELECT id,text FROM search")}
        if len(fts) != self.db.execute("SELECT count(*) FROM search").fetchone()[0] or fts != {k: self.search_text(v) for k, v in chunks.items()}:
            raise IndexNotReady("FTS content mismatch; run ingestion/rebuild")
        if manifest.get("fingerprint") != fingerprint(chunks):
            raise IndexNotReady("Manifest mismatch; run ingestion/rebuild")
        return chunks

    @staticmethod
    def search_text(chunk):
        return " ".join(str(chunk[key]) for key in ("document_id", "title", "section_id", "section", "text"))

    def status(self):
        with INDEX_LOCK:
            try:
                chunks = self._validate()
                return {"ready": True, "documents": len({c['document_id'] for c in chunks.values()}),
                    "chunks": len(chunks), "embedding_provider": self.embeddings.identity,
                    "fingerprint": self._manifest()["fingerprint"]}
            except IndexNotReady as exc:
                return {"ready": False, "reason": str(exc), "embedding_provider": self.embeddings.identity}

    def verify_snapshot(self, state):
        with INDEX_LOCK:
            chunks = self._validate()
            if state.get("index_identity") != self.embeddings.identity or state.get("index_fingerprint") != self._manifest()["fingerprint"]:
                raise IndexNotReady("Knowledge index changed; start a fresh workflow")
            for evidence in state.get("evidence", []):
                stored = chunks.get(evidence["evidence_id"])
                if not stored or any(evidence.get(key) != value for key, value in stored.items() if key != "content_hash"):
                    raise IndexNotReady("Evidence snapshot provenance mismatch")

    def ingest(self, corpus, rebuild=False):
        started = perf_counter()
        parsed = load_corpus(corpus)  # Parse all before touching the currently searchable index.
        desired = {c["evidence_id"]: c for c in parsed}
        with INDEX_LOCK:
            with self.db:
                self.db.execute("INSERT OR REPLACE INTO manifest VALUES('ready','false')")
            try:
                self.db.execute("BEGIN IMMEDIATE")
                old = self.collection.get(include=["metadatas", "documents"])
                reusable = {chunk_id for i, chunk_id in enumerate(old["ids"]) if chunk_id in desired and
                    old["metadatas"][i].get("content_hash") == desired[chunk_id]["content_hash"] and
                    old["documents"][i] == desired[chunk_id]["text"]} if not rebuild else set()
                changed = [c for key, c in desired.items() if key not in reusable]
                # Batch provider requests; no unchanged content is sent again.
                for offset in range(0, len(changed), 32):
                    batch = changed[offset:offset+32]
                    vectors = self.embeddings.embed_documents([self.search_text(c) for c in batch])
                    self._validate_vectors(vectors, len(batch))
                    self.collection.upsert(ids=[c["evidence_id"] for c in batch], embeddings=vectors,
                        documents=[c["text"] for c in batch], metadatas=[{k: v for k, v in c.items() if k != "text"} for c in batch])
                obsolete = sorted(set(old["ids"]) - set(desired))
                if obsolete:
                    self.collection.delete(ids=obsolete)
                self.db.execute("DELETE FROM chunks")
                self.db.execute("DELETE FROM search")
                self.db.executemany("INSERT INTO chunks VALUES(?,?)", [(key, json.dumps(c)) for key, c in desired.items()])
                self.db.executemany("INSERT INTO search VALUES(?,?)", [(key, self.search_text(c)) for key, c in desired.items()])
                self.db.execute("INSERT OR REPLACE INTO manifest VALUES('fingerprint',?)", (fingerprint(desired),))
                self.db.execute("INSERT OR REPLACE INTO manifest VALUES('ready','true')")
                self.db.commit()
                self._validate()
            except BaseException:
                self.db.rollback()
                with self.db:
                    self.db.execute("INSERT OR REPLACE INTO manifest VALUES('ready','false')")
                raise
            result = dict(self.status(), embedded_chunks=len(changed), removed_chunks=len(obsolete),
                          duration_ms=round((perf_counter()-started)*1000, 2))
            logger.info(json.dumps({"event": "ingestion", **result}))
            return result

    def _validate_vectors(self, vectors, count):
        if len(vectors) != count or any(len(v) != self.embeddings.dimensions or not all(math.isfinite(x) for x in v) for v in vectors):
            raise ValueError("Invalid embedding count, dimension or numeric values")

    def retrieve(self, query, mode="hybrid", top_k=5, context_chars=14000, filters=None):
        if mode not in {"semantic", "keyword", "hybrid"}:
            raise ValueError("Unknown retrieval mode")
        top_k = min(max(top_k, 1), 12)
        query = query[:1200]
        words = list(dict.fromkeys(tokens(query)))[:48]
        if not words:
            return []
        filters = filters or {}
        if set(filters) - {"document_id", "document_type", "version", "section_id"}:
            raise ValueError("Unsupported metadata filter")
        with INDEX_LOCK:
            # SQLite reservation prevents cross-process ingestion from interleaving a read.
            self.db.execute("BEGIN IMMEDIATE")
            try:
                chunks = self._validate()
                allowed = {key for key, c in chunks.items() if all(c.get(k) == v for k, v in filters.items())}
                if not allowed:
                    return []
                rankings, scores = [], {}
                candidate_limit = min(len(allowed), max(20, top_k * 4))
                if mode in {"keyword", "hybrid"}:
                    # User syntax is never interpreted: tokenize then quote literal terms and OR them.
                    expression = " OR ".join('"' + word + '"' for word in words)
                    rows = self.db.execute("SELECT id,bm25(search) AS score FROM search WHERE search MATCH ? ORDER BY score,id", (expression,)).fetchall()
                    keyword = [r["id"] for r in rows if r["id"] in allowed][:candidate_limit]
                    rankings.append(keyword)
                    scores.update({r["id"]: -float(r["score"]) for r in rows})
                if mode in {"semantic", "hybrid"}:
                    vector = self.embeddings.embed_query(query)
                    self._validate_vectors([vector], 1)
                    where = None
                    if filters:
                        terms = [{k: {"$eq": v}} for k, v in filters.items()]
                        where = terms[0] if len(terms) == 1 else {"$and": terms}
                    result = self.collection.query(query_embeddings=[vector], n_results=candidate_limit,
                        where=where, include=["distances"])
                    # Distance is only a retrieval score, never evidence sufficiency/confidence.
                    semantic = sorted(zip(result["ids"][0], result["distances"][0]), key=lambda x: (x[1], x[0]))
                    rankings.append([key for key, _ in semantic])
                    if mode == "semantic":
                        scores.update({key: 1-float(distance) for key, distance in semantic})
                if mode == "hybrid":
                    ordered, scores = reciprocal_rank_fusion(rankings)
                else:
                    ordered = rankings[0]
                evidence, used = [], 0
                for chunk_id in ordered:
                    chunk = chunks[chunk_id]
                    if used + len(chunk["text"]) > min(context_chars, 24000):
                        continue
                    evidence.append(RetrievedEvidence(**{k: v for k, v in chunk.items() if k != "content_hash"},
                        rank=len(evidence)+1, score=scores[chunk_id], method=mode))
                    used += len(chunk["text"])
                    if len(evidence) >= top_k:
                        break
                return evidence
            finally:
                self.db.rollback()

    def close(self):
        self.db.close()
        # Chroma PersistentClient has no public close API; process owns its client lifecycle.
