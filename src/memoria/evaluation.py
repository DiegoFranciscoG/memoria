"""Evaluación reproducible de la recuperación: recall@k y MRR por modo y por categoría."""

from __future__ import annotations

import json
from collections import defaultdict
from pathlib import Path
from typing import Any, cast

from memoria.embeddings import Embedder
from memoria.store import Kind, MemoryStore, Mode

MODES: tuple[Mode, ...] = ("palabras", "vectores", "hibrida")


def evaluate(
    dataset_path: str | Path, embedder: Embedder | None = None, k: int = 3
) -> dict[str, Any]:
    data = json.loads(Path(dataset_path).read_text(encoding="utf-8"))
    # Reloj fijo y sin deduplicar: todos los recuerdos pesan igual por recencia e importancia.
    store = MemoryStore(
        ":memory:", embedder=embedder, clock=lambda: 1_766_000_000.0, dedup_threshold=1.01
    )
    id_map: dict[str, str] = {}
    for m in data["recuerdos"]:
        res = store.add(m["contenido"], kind=cast(Kind, m["tipo"]), metadata={"eval_id": m["id"]})
        id_map[res.memory.id] = m["id"]

    report: dict[str, Any] = {"k": k, "consultas": len(data["consultas"]), "modos": {}}
    for mode in MODES:
        hits: dict[str, list[float]] = defaultdict(list)
        rr: dict[str, list[float]] = defaultdict(list)
        for q in data["consultas"]:
            results = store.search(q["consulta"], k=10, mode=mode, touch=False)
            ranked = [id_map[r.memory.id] for r in results]
            pos = ranked.index(q["correcto"]) + 1 if q["correcto"] in ranked else None
            for bucket in ("total", q["categoria"]):
                hits[bucket].append(1.0 if pos is not None and pos <= k else 0.0)
                rr[bucket].append(1.0 / pos if pos else 0.0)
        report["modos"][mode] = {
            b: {
                f"recall@{k}": round(sum(v) / len(v), 3),
                "mrr@10": round(sum(rr[b]) / len(rr[b]), 3),
                "n": len(v),
            }
            for b, v in hits.items()
        }
    store.close()
    return report


def format_report(report: dict[str, Any]) -> str:
    k = report["k"]
    buckets = ["total", "exacta", "morfologia", "error_tipeo", "parafrasis"]
    lines = [f"| Modo | {' | '.join(buckets)} |", "|---|" + "---|" * len(buckets)]
    for mode, data in report["modos"].items():
        cells = [
            f"{data[b][f'recall@{k}']:.2f} / {data[b]['mrr@10']:.2f}" if b in data else "-"
            for b in buckets
        ]
        lines.append(f"| {mode} | {' | '.join(cells)} |")
    lines.append(f"\nCelda = recall@{k} / MRR@10 sobre {report['consultas']} consultas.")
    return "\n".join(lines)
