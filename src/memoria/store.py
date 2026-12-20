"""Almacén de recuerdos sobre un único archivo SQLite.

Flujo de escritura: filtro de privacidad → vector → ¿duplicado? → ¿reemplaza una clave? →
INSERT (los triggers mantienen el índice FTS5).
Flujo de lectura: BM25 (FTS5) + coseno → RRF → peso de importancia y recencia → corte.
"""

from __future__ import annotations

import json
import os
import re
import sqlite3
import time
import uuid
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal

from memoria.embeddings import Embedder, HashingEmbedder, cosine, pack, unpack
from memoria.privacy import PrivacyFilter
from memoria.ranking import estimate_tokens, importance_weight, recency_weight, rrf
from memoria.text import STOPWORDS, strip_accents

Kind = Literal["episodica", "semantica", "procedimental"]
KINDS: tuple[Kind, ...] = ("episodica", "semantica", "procedimental")
Mode = Literal["hibrida", "palabras", "vectores"]

SCHEMA_VERSION = 1
DAY = 86_400.0

SCHEMA = """
CREATE TABLE IF NOT EXISTS meta (
    key   TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS memories (
    id               TEXT PRIMARY KEY,
    namespace        TEXT NOT NULL,
    kind             TEXT NOT NULL CHECK (kind IN ('episodica', 'semantica', 'procedimental')),
    key              TEXT,
    content          TEXT NOT NULL CHECK (length(content) BETWEEN 1 AND 8000),
    importance       REAL NOT NULL DEFAULT 0.5 CHECK (importance BETWEEN 0 AND 1),
    created_at       REAL NOT NULL,
    updated_at       REAL NOT NULL,
    last_accessed_at REAL,
    access_count     INTEGER NOT NULL DEFAULT 0,
    expires_at       REAL,
    superseded_by    TEXT REFERENCES memories (id) ON DELETE SET NULL DEFERRABLE INITIALLY DEFERRED,
    embedding        BLOB NOT NULL,
    redactions       INTEGER NOT NULL DEFAULT 0,
    metadata         TEXT NOT NULL DEFAULT '{}'
);
CREATE INDEX IF NOT EXISTS ix_memories_active ON memories (namespace, superseded_by, expires_at);
CREATE UNIQUE INDEX IF NOT EXISTS ux_memories_key
    ON memories (namespace, key) WHERE key IS NOT NULL AND superseded_by IS NULL;
CREATE VIRTUAL TABLE IF NOT EXISTS memories_fts USING fts5 (
    content, content = 'memories', content_rowid = 'rowid',
    tokenize = 'unicode61 remove_diacritics 2'
);
CREATE TRIGGER IF NOT EXISTS memories_ai AFTER INSERT ON memories BEGIN
    INSERT INTO memories_fts (rowid, content) VALUES (new.rowid, new.content);
END;
CREATE TRIGGER IF NOT EXISTS memories_ad AFTER DELETE ON memories BEGIN
    INSERT INTO memories_fts (memories_fts, rowid, content) VALUES ('delete', old.rowid, old.content);
END;
CREATE TRIGGER IF NOT EXISTS memories_au AFTER UPDATE OF content ON memories BEGIN
    INSERT INTO memories_fts (memories_fts, rowid, content) VALUES ('delete', old.rowid, old.content);
    INSERT INTO memories_fts (rowid, content) VALUES (new.rowid, new.content);
END;
"""

# Plantillas con texto fijo (sin datos del usuario); los valores van siempre como parámetros.
_SQL_KEYWORD = (
    "SELECT m.id, bm25(memories_fts) AS s FROM memories_fts"
    " JOIN memories m ON m.rowid = memories_fts.rowid"
    " WHERE memories_fts MATCH ? AND{active} ORDER BY s LIMIT ?"
)
_SQL_VECTORS = "SELECT m.id, m.embedding FROM memories m WHERE{active}"

_NAMESPACE = re.compile(r"^[A-Za-z0-9_.:-]{1,64}$")
_KEY = re.compile(r"^[A-Za-z0-9_.:-]{1,128}$")


class StoreError(ValueError):
    pass


@dataclass(frozen=True)
class Memory:
    id: str
    namespace: str
    kind: Kind
    content: str
    importance: float
    created_at: float
    updated_at: float
    key: str | None = None
    expires_at: float | None = None
    superseded_by: str | None = None
    access_count: int = 0
    last_accessed_at: float | None = None
    redactions: int = 0
    metadata: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "namespace": self.namespace,
            "tipo": self.kind,
            "clave": self.key,
            "contenido": self.content,
            "importancia": self.importance,
            "creado": self.created_at,
            "actualizado": self.updated_at,
            "expira": self.expires_at,
            "reemplazado_por": self.superseded_by,
            "accesos": self.access_count,
            "datos_tapados": self.redactions,
            "metadata": self.metadata,
        }


@dataclass(frozen=True)
class AddResult:
    memory: Memory
    status: Literal["creado", "fusionado", "reemplazo"]
    replaced_id: str | None = None
    redacted_labels: tuple[str, ...] = ()


@dataclass(frozen=True)
class SearchResult:
    memory: Memory
    score: float
    explain: dict[str, float | int | None]

    def to_dict(self) -> dict[str, Any]:
        return {
            **self.memory.to_dict(),
            "puntaje": round(self.score, 6),
            "explicacion": self.explain,
        }


def _row_to_memory(row: sqlite3.Row) -> Memory:
    return Memory(
        id=row["id"],
        namespace=row["namespace"],
        kind=row["kind"],
        content=row["content"],
        importance=row["importance"],
        created_at=row["created_at"],
        updated_at=row["updated_at"],
        key=row["key"],
        expires_at=row["expires_at"],
        superseded_by=row["superseded_by"],
        access_count=row["access_count"],
        last_accessed_at=row["last_accessed_at"],
        redactions=row["redactions"],
        metadata=json.loads(row["metadata"]),
    )


def fts_query(text: str) -> str | None:
    """Convierte texto libre en una consulta FTS5 segura: términos entre comillas unidos por OR.

    Nunca se pasa texto del usuario como sintaxis FTS5 (evita errores e inyección de operadores).
    """
    terms = re.findall(r"\w+", strip_accents(text))
    terms = [t for t in dict.fromkeys(terms) if len(t) > 1 and t not in STOPWORDS]
    if not terms:
        return None
    return " OR ".join(f'"{t}"' for t in terms[:32])


class MemoryStore:
    """Memoria de uno o varios agentes en un archivo SQLite, aislada por ``namespace``."""

    def __init__(
        self,
        path: str | os.PathLike[str] = ":memory:",
        *,
        embedder: Embedder | None = None,
        privacy: PrivacyFilter | None = None,
        clock: Callable[[], float] = time.time,
        half_life_days: float = 30.0,
        dedup_threshold: float = 0.92,
        min_similarity: float = 0.15,
    ) -> None:
        self.path = str(path)
        self.embedder: Embedder = embedder or HashingEmbedder()
        self.privacy = privacy or PrivacyFilter()
        self.clock = clock
        self.half_life_days = half_life_days
        self.dedup_threshold = dedup_threshold
        self.min_similarity = min_similarity
        if self.path != ":memory:":
            Path(self.path).parent.mkdir(parents=True, exist_ok=True)
            if not Path(self.path).exists():
                # Archivo solo legible por su dueño: los recuerdos son datos personales.
                Path(self.path).touch(mode=0o600)
        self.conn = sqlite3.connect(self.path, isolation_level=None)
        self.conn.row_factory = sqlite3.Row
        self.conn.execute("PRAGMA foreign_keys = ON")
        self.conn.execute("PRAGMA secure_delete = ON")  # lo borrado se sobrescribe con ceros
        self.conn.execute("PRAGMA journal_mode = DELETE")  # sin archivo -wal con copias
        try:
            self.conn.executescript(SCHEMA)
            self._check_meta()
        except BaseException:
            self.conn.close()
            raise

    # ------------------------------------------------------------------ infraestructura
    def close(self) -> None:
        self.conn.close()

    def __enter__(self) -> MemoryStore:
        return self

    def __exit__(self, *_: object) -> None:
        self.close()

    @contextmanager
    def _tx(self) -> Iterator[sqlite3.Connection]:
        self.conn.execute("BEGIN IMMEDIATE")
        try:
            yield self.conn
        except BaseException:
            self.conn.execute("ROLLBACK")
            raise
        self.conn.execute("COMMIT")

    def _check_meta(self) -> None:
        rows = dict(self.conn.execute("SELECT key, value FROM meta").fetchall())
        if not rows:
            with self._tx() as c:
                c.execute("INSERT INTO meta VALUES ('schema', ?)", (str(SCHEMA_VERSION),))
                c.execute("INSERT INTO meta VALUES ('embedder', ?)", (self.embedder.name,))
            return
        if rows.get("embedder") != self.embedder.name:
            raise StoreError(
                f"La base usa vectores '{rows.get('embedder')}' y la configuración pide "
                f"'{self.embedder.name}'. Ejecuta `memoria reindexar` para cambiar."
            )

    @staticmethod
    def _check_namespace(namespace: str) -> None:
        if not _NAMESPACE.match(namespace):
            raise StoreError("namespace inválido: usa letras, números y _.:- (máx. 64)")

    # ------------------------------------------------------------------ escritura
    def add(
        self,
        content: str,
        *,
        namespace: str = "default",
        kind: Kind = "episodica",
        importance: float = 0.5,
        key: str | None = None,
        ttl_days: float | None = None,
        metadata: dict[str, Any] | None = None,
    ) -> AddResult:
        self._check_namespace(namespace)
        if kind not in KINDS:
            raise StoreError(f"tipo inválido: {kind}")
        if not 0.0 <= importance <= 1.0:
            raise StoreError("importancia debe estar entre 0 y 1")
        if key is not None and not _KEY.match(key):
            raise StoreError("clave inválida: usa letras, números y _.:- (máx. 128)")
        if ttl_days is not None and ttl_days <= 0:
            raise StoreError("ttl_days debe ser positivo")
        text = content.strip()
        if not text:
            raise StoreError("el contenido está vacío")
        if len(text) > 8000:
            raise StoreError("el contenido supera 8000 caracteres; guarda un resumen")

        filtered = self.privacy.apply(text)
        clean = filtered.text
        meta_json = json.dumps(metadata or {}, ensure_ascii=False)
        if self.privacy.scan(meta_json).labels:
            raise StoreError("metadata contiene datos sensibles; no se guarda")
        vector = self.embedder.embed(clean)
        now = self.clock()
        expires_at = now + ttl_days * DAY if ttl_days else None

        with self._tx() as c:
            previous = None
            if key is not None:
                previous = c.execute(
                    "SELECT * FROM memories WHERE namespace = ? AND key = ? AND superseded_by IS NULL",
                    (namespace, key),
                ).fetchone()
                if previous is not None and previous["content"] == clean:
                    return self._merge(c, previous, importance, now, filtered.labels)
            else:
                duplicate = self._find_duplicate(c, namespace, kind, clean, vector)
                if duplicate is not None:
                    return self._merge(c, duplicate, importance, now, filtered.labels)

            new_id = uuid.uuid4().hex
            if previous is not None:
                # La clave pasa al nuevo registro; el anterior queda como historial. La marca
                # temporal libera el índice único y la FK diferida se verifica al confirmar.
                c.execute(
                    "UPDATE memories SET superseded_by = ? WHERE id = ?",
                    ("__pendiente__", previous["id"]),
                )
            c.execute(
                "INSERT INTO memories (id, namespace, kind, key, content, importance, created_at,"
                " updated_at, expires_at, embedding, redactions, metadata)"
                " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    new_id,
                    namespace,
                    kind,
                    key,
                    clean,
                    importance,
                    now,
                    now,
                    expires_at,
                    pack(vector),
                    filtered.count,
                    meta_json,
                ),
            )
            if previous is not None:
                c.execute(
                    "UPDATE memories SET superseded_by = ? WHERE id = ?", (new_id, previous["id"])
                )
            row = c.execute("SELECT * FROM memories WHERE id = ?", (new_id,)).fetchone()
        return AddResult(
            _row_to_memory(row),
            "reemplazo" if previous is not None else "creado",
            previous["id"] if previous is not None else None,
            tuple(filtered.labels),
        )

    def _find_duplicate(
        self, c: sqlite3.Connection, namespace: str, kind: str, text: str, vector: dict[int, float]
    ) -> sqlite3.Row | None:
        """Busca un casi-duplicado solo entre los 20 candidatos que comparten palabras (FTS5).

        Dos textos casi iguales comparten palabras, así que no hace falta comparar contra toda
        la base: el costo de guardar no crece con la cantidad de recuerdos.
        """
        q = fts_query(text)
        if not q:
            return None
        best, best_sim = None, self.dedup_threshold
        for row in c.execute(
            "SELECT m.* FROM memories_fts JOIN memories m ON m.rowid = memories_fts.rowid"
            " WHERE memories_fts MATCH ? AND m.namespace = ? AND m.kind = ? AND m.key IS NULL"
            " AND m.superseded_by IS NULL AND (m.expires_at IS NULL OR m.expires_at > ?)"
            " ORDER BY bm25(memories_fts) LIMIT 20",
            (q, namespace, kind, self.clock()),
        ):
            sim = cosine(vector, unpack(row["embedding"]))
            if sim >= best_sim:
                best, best_sim = row, sim
        return best

    def _merge(
        self,
        c: sqlite3.Connection,
        row: sqlite3.Row,
        importance: float,
        now: float,
        labels: list[str],
    ) -> AddResult:
        c.execute(
            "UPDATE memories SET updated_at = ?, importance = max(importance, ?) WHERE id = ?",
            (now, importance, row["id"]),
        )
        fresh = c.execute("SELECT * FROM memories WHERE id = ?", (row["id"],)).fetchone()
        return AddResult(_row_to_memory(fresh), "fusionado", None, tuple(labels))

    # ------------------------------------------------------------------ lectura
    def get(self, memory_id: str) -> Memory | None:
        row = self.conn.execute("SELECT * FROM memories WHERE id = ?", (memory_id,)).fetchone()
        return _row_to_memory(row) if row else None

    def list_memories(
        self, *, namespace: str = "default", kind: Kind | None = None, limit: int = 50
    ) -> list[Memory]:
        self._check_namespace(namespace)
        sql = (
            "SELECT * FROM memories WHERE namespace = ? AND superseded_by IS NULL"
            " AND (expires_at IS NULL OR expires_at > ?)"
        )
        params: list[Any] = [namespace, self.clock()]
        if kind is not None:
            sql += " AND kind = ?"
            params.append(kind)
        sql += " ORDER BY updated_at DESC LIMIT ?"
        params.append(max(1, min(limit, 1000)))
        return [_row_to_memory(r) for r in self.conn.execute(sql, params)]

    def history(self, key: str, *, namespace: str = "default") -> list[Memory]:
        """Todas las versiones de una clave, de la más nueva a la más vieja."""
        self._check_namespace(namespace)
        rows = self.conn.execute(
            "SELECT * FROM memories WHERE namespace = ? AND key = ? ORDER BY created_at DESC, rowid DESC",
            (namespace, key),
        )
        return [_row_to_memory(r) for r in rows]

    def search(
        self,
        query: str,
        *,
        namespace: str = "default",
        k: int = 5,
        kind: Kind | None = None,
        mode: Mode = "hibrida",
        touch: bool = True,
        pool: int = 50,
    ) -> list[SearchResult]:
        self._check_namespace(namespace)
        k = max(1, min(k, 100))
        now = self.clock()
        # La consulta también pasa por el filtro: no se busca (ni se registra) una cédula.
        clean_query = self.privacy.scan(query).text
        # Filtros fijos y parametrizados: el tipo es opcional con (? IS NULL OR m.kind = ?).
        active = (
            " m.namespace = ? AND m.superseded_by IS NULL"
            " AND (m.expires_at IS NULL OR m.expires_at > ?) AND (? IS NULL OR m.kind = ?)"
        )
        base_params: list[Any] = [namespace, now, kind, kind]

        keyword_ids: list[str] = []
        bm25_by_id: dict[str, float] = {}
        q = fts_query(clean_query)
        if mode in ("hibrida", "palabras") and q:
            rows = self.conn.execute(
                _SQL_KEYWORD.format(active=active), [q, *base_params, pool]
            ).fetchall()
            keyword_ids = [r["id"] for r in rows]
            bm25_by_id = {r["id"]: -r["s"] for r in rows}

        vector_ids: list[str] = []
        sim_by_id: dict[str, float] = {}
        if mode in ("hibrida", "vectores"):
            qvec = self.embedder.embed(clean_query)
            scored = []
            for row in self.conn.execute(_SQL_VECTORS.format(active=active), base_params):
                sim = cosine(qvec, unpack(row["embedding"]))
                if sim >= self.min_similarity:
                    scored.append((sim, row["id"]))
            scored.sort(reverse=True)
            vector_ids = [i for _, i in scored[:pool]]
            sim_by_id = {i: s for s, i in scored[:pool]}

        fused = rrf([keyword_ids, vector_ids])
        if not fused:
            return []
        placeholders = ",".join("?" * len(fused))
        rows_by_id = {
            r["id"]: r
            for r in self.conn.execute(
                f"SELECT * FROM memories WHERE id IN ({placeholders})",  # noqa: S608 - solo "?"
                list(fused),
            )
        }
        results = []
        for mid, base in fused.items():
            row = rows_by_id[mid]
            age = (now - row["updated_at"]) / DAY
            rec = recency_weight(age, self.half_life_days) if row["kind"] == "episodica" else 1.0
            imp = importance_weight(row["importance"])
            score = base * imp * rec
            explain: dict[str, float | int | None] = {
                "rrf": round(base, 6),
                "rango_palabras": keyword_ids.index(mid) + 1 if mid in bm25_by_id else None,
                "rango_vectores": vector_ids.index(mid) + 1 if mid in sim_by_id else None,
                "bm25": round(bm25_by_id[mid], 4) if mid in bm25_by_id else None,
                "coseno": round(sim_by_id[mid], 4) if mid in sim_by_id else None,
                "peso_importancia": round(imp, 4),
                "peso_recencia": round(rec, 4),
            }
            results.append(SearchResult(_row_to_memory(row), score, explain))
        results.sort(key=lambda r: (-r.score, r.memory.id))
        results = results[:k]
        if touch and results:
            with self._tx() as c:
                c.executemany(
                    "UPDATE memories SET access_count = access_count + 1, last_accessed_at = ? WHERE id = ?",
                    [(now, r.memory.id) for r in results],
                )
        return results

    def context(
        self, query: str, *, namespace: str = "default", max_tokens: int = 400, k: int = 20
    ) -> str:
        """Bloque de texto listo para el prompt del agente, sin pasarse del presupuesto de tokens."""
        lines: list[str] = []
        used = estimate_tokens("Recuerdos relevantes:")
        for result in self.search(query, namespace=namespace, k=k):
            m = result.memory
            day = time.strftime("%Y-%m-%d", time.gmtime(m.updated_at))
            line = f"- ({m.kind}, {day}) {m.content}"
            cost = estimate_tokens(line)
            if used + cost > max_tokens:
                continue
            lines.append(line)
            used += cost
        if not lines:
            return ""
        return "Recuerdos relevantes:\n" + "\n".join(lines)

    # ------------------------------------------------------------------ olvido
    def forget(self, memory_id: str, *, namespace: str = "default") -> int:
        """Borra un recuerdo y su historial de versiones. Devuelve cuántas filas borró."""
        self._check_namespace(namespace)
        row = self.conn.execute(
            "SELECT key FROM memories WHERE id = ? AND namespace = ?", (memory_id, namespace)
        ).fetchone()
        if row is None:
            return 0
        with self._tx() as c:
            if row["key"] is not None:
                cur = c.execute(
                    "DELETE FROM memories WHERE namespace = ? AND key = ?", (namespace, row["key"])
                )
            else:
                cur = c.execute("DELETE FROM memories WHERE id = ?", (memory_id,))
            deleted = cur.rowcount
        self._purge_traces()
        return deleted

    def forget_matching(
        self, query: str, *, namespace: str = "default", min_score: float = 0.0
    ) -> int:
        """Olvida todo lo que coincida por palabras con la consulta (p. ej. 'olvida lo de mi ex')."""
        q = fts_query(query)
        if not q:
            return 0
        self._check_namespace(namespace)
        ids = [
            r["id"]
            for r in self.conn.execute(
                "SELECT m.id FROM memories_fts JOIN memories m ON m.rowid = memories_fts.rowid"
                " WHERE memories_fts MATCH ? AND m.namespace = ? AND -bm25(memories_fts) >= ?",
                (q, namespace, min_score),
            )
        ]
        return sum(self.forget(i, namespace=namespace) for i in ids)

    def forget_namespace(self, namespace: str) -> int:
        self._check_namespace(namespace)
        with self._tx() as c:
            deleted = c.execute("DELETE FROM memories WHERE namespace = ?", (namespace,)).rowcount
        self._purge_traces()
        return deleted

    def compact(
        self, *, namespace: str = "default", max_episodic: int | None = None
    ) -> dict[str, int]:
        """Borra lo vencido y, si se pide, deja solo los ``max_episodic`` episodios con más peso."""
        self._check_namespace(namespace)
        now = self.clock()
        with self._tx() as c:
            expired = c.execute(
                "DELETE FROM memories WHERE namespace = ? AND expires_at IS NOT NULL AND expires_at <= ?",
                (namespace, now),
            ).rowcount
            trimmed = 0
            if max_episodic is not None:
                rows = c.execute(
                    "SELECT id, importance, updated_at FROM memories"
                    " WHERE namespace = ? AND kind = 'episodica' AND superseded_by IS NULL",
                    (namespace,),
                ).fetchall()
                ranked = sorted(
                    rows,
                    key=lambda r: (
                        importance_weight(r["importance"])
                        * recency_weight((now - r["updated_at"]) / DAY, self.half_life_days)
                    ),
                    reverse=True,
                )
                for r in ranked[max(max_episodic, 0) :]:
                    trimmed += c.execute("DELETE FROM memories WHERE id = ?", (r["id"],)).rowcount
        self._purge_traces()
        return {"vencidos": expired, "recortados": trimmed}

    def _purge_traces(self) -> None:
        """Reescribe el índice FTS y el archivo para que el texto borrado no quede en disco."""
        self.conn.execute("INSERT INTO memories_fts (memories_fts) VALUES ('optimize')")
        if self.path != ":memory:":
            self.conn.execute("VACUUM")

    # ------------------------------------------------------------------ mantenimiento
    def stats(self, *, namespace: str | None = None) -> dict[str, Any]:
        where, params = ("WHERE namespace = ?", [namespace]) if namespace else ("", [])
        rows = self.conn.execute(
            f"SELECT kind, count(*) AS n, sum(superseded_by IS NULL) AS activos, sum(redactions) AS tapados"  # noqa: S608
            f" FROM memories {where} GROUP BY kind",
            params,
        ).fetchall()
        namespaces = [
            r[0] for r in self.conn.execute("SELECT DISTINCT namespace FROM memories ORDER BY 1")
        ]
        return {
            "embedder": self.embedder.name,
            "namespaces": namespaces,
            "por_tipo": {r["kind"]: {"total": r["n"], "activos": r["activos"]} for r in rows},
            "datos_tapados": sum(r["tapados"] or 0 for r in rows),
        }

    def reindex(self, embedder: Embedder) -> int:
        """Recalcula todos los vectores con otro embedder (p. ej. de hash a Ollama)."""
        rows = self.conn.execute("SELECT id, content FROM memories").fetchall()
        vectors = [(pack(embedder.embed(r["content"])), r["id"]) for r in rows]
        with self._tx() as c:
            c.executemany("UPDATE memories SET embedding = ? WHERE id = ?", vectors)
            c.execute("UPDATE meta SET value = ? WHERE key = 'embedder'", (embedder.name,))
        self.embedder = embedder
        return len(rows)

    @classmethod
    def open_for_reindex(cls, path: str, new_embedder: Embedder) -> int:
        """Abre una base sin validar el embedder guardado y la reindexa."""
        conn = sqlite3.connect(path)
        row = conn.execute("SELECT value FROM meta WHERE key = 'embedder'").fetchone()
        conn.close()

        class _Same:
            name = row[0] if row else new_embedder.name

            def embed(self, text: str) -> dict[int, float]:
                return new_embedder.embed(text)

        store = cls(path, embedder=_Same())
        try:
            return store.reindex(new_embedder)
        finally:
            store.close()
