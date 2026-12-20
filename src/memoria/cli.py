"""Línea de comandos: ``memoria guardar|buscar|contexto|listar|historial|olvidar|compactar|estado|evaluar|reindexar|mcp``."""

from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from memoria import __version__
from memoria.config import Settings
from memoria.embeddings import EmbedderError
from memoria.evaluation import evaluate, format_report
from memoria.privacy import PrivacyError
from memoria.store import KINDS, MemoryStore, StoreError


def _parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="memoria", description="Memoria local para agentes de IA.")
    p.add_argument("--version", action="version", version=f"memoria {__version__}")
    p.add_argument("--db", help="archivo SQLite (por defecto MEMORIA_DB o ~/.local/share/memoria)")
    p.add_argument(
        "--ns", "--namespace", dest="namespace", help="namespace del agente (MEMORIA_NAMESPACE)"
    )
    p.add_argument("--json", action="store_true", help="salida en JSON")
    sub = p.add_subparsers(dest="cmd", required=True)

    g = sub.add_parser("guardar", help="guarda un recuerdo")
    g.add_argument("contenido")
    g.add_argument("--tipo", choices=KINDS, default="episodica")
    g.add_argument("--importancia", type=float, default=0.5)
    g.add_argument("--clave", help="dato que se actualiza (p. ej. usuario.ciudad)")
    g.add_argument("--ttl-dias", type=float, help="se olvida solo después de N días")

    b = sub.add_parser("buscar", help="busca recuerdos y explica el puntaje")
    b.add_argument("consulta")
    b.add_argument("-k", type=int, default=5)
    b.add_argument("--tipo", choices=KINDS)
    b.add_argument("--modo", choices=("hibrida", "palabras", "vectores"), default="hibrida")

    c = sub.add_parser("contexto", help="bloque de recuerdos para el prompt")
    c.add_argument("consulta")
    c.add_argument("--max-tokens", type=int, default=400)

    li = sub.add_parser("listar", help="recuerdos activos, del más reciente al más viejo")
    li.add_argument("--tipo", choices=KINDS)
    li.add_argument("--limite", type=int, default=20)

    h = sub.add_parser("historial", help="versiones de una clave")
    h.add_argument("clave")

    o = sub.add_parser("olvidar", help="borra de verdad por id o por coincidencia")
    grp = o.add_mutually_exclusive_group(required=True)
    grp.add_argument("--id")
    grp.add_argument("--que", help="borra todo lo que coincida por palabras")
    grp.add_argument("--todo", action="store_true", help="borra el namespace completo")

    k = sub.add_parser("compactar", help="borra lo vencido y recorta episodios viejos")
    k.add_argument("--max-episodios", type=int)

    sub.add_parser("estado", help="resumen de la base")

    e = sub.add_parser("evaluar", help="mide recall@k y MRR en un conjunto de prueba")
    e.add_argument("--conjunto", default=str(Path("eval") / "conjunto.json"))
    e.add_argument("-k", type=int, default=3)

    sub.add_parser("reindexar", help="recalcula vectores con MEMORIA_EMBEDDER actual")
    sub.add_parser("mcp", help="servidor MCP por stdio")
    return p


def _out(data: Any, as_json: bool, text: str) -> None:
    print(json.dumps(data, ensure_ascii=False, indent=2) if as_json else text)


def main(argv: Sequence[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    try:
        settings = Settings.from_env()
        db = args.db or settings.db_path
        ns = args.namespace or settings.namespace
        if args.cmd == "evaluar":
            report = evaluate(args.conjunto, settings.build_embedder(), k=args.k)
            _out(report, args.json, format_report(report))
            return 0
        if args.cmd == "reindexar":
            n = MemoryStore.open_for_reindex(db, settings.build_embedder())
            _out({"reindexados": n}, args.json, f"{n} recuerdos reindexados.")
            return 0
        store = MemoryStore(
            db,
            embedder=settings.build_embedder(),
            privacy=settings.build_privacy(),
            half_life_days=settings.half_life_days,
        )
    except (StoreError, ValueError, EmbedderError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2

    try:
        return _run(args, store, ns)
    except (StoreError, PrivacyError, EmbedderError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    finally:
        store.close()


def _run(args: argparse.Namespace, store: MemoryStore, ns: str) -> int:
    if args.cmd == "guardar":
        r = store.add(
            args.contenido,
            namespace=ns,
            kind=args.tipo,
            importance=args.importancia,
            key=args.clave,
            ttl_days=args.ttl_dias,
        )
        extra = f" (tapado: {', '.join(r.redacted_labels)})" if r.redacted_labels else ""
        _out(
            {"estado": r.status, **r.memory.to_dict()},
            args.json,
            f"{r.status}: {r.memory.id}{extra}",
        )
    elif args.cmd == "buscar":
        results = store.search(
            args.consulta, namespace=ns, k=args.k, kind=args.tipo, mode=args.modo
        )
        lines = [
            f"{i}. [{r.score:.4f}] ({r.memory.kind}) {r.memory.content}\n"
            f"   palabras #{r.explain['rango_palabras'] or '-'} · vectores #{r.explain['rango_vectores'] or '-'}"
            f" · coseno {r.explain['coseno'] or '-'} · importancia x{r.explain['peso_importancia']}"
            f" · recencia x{r.explain['peso_recencia']} · id {r.memory.id}"
            for i, r in enumerate(results, 1)
        ]
        _out([r.to_dict() for r in results], args.json, "\n".join(lines) or "Sin resultados.")
    elif args.cmd == "contexto":
        block = store.context(args.consulta, namespace=ns, max_tokens=args.max_tokens)
        _out({"contexto": block}, args.json, block or "Sin recuerdos relevantes.")
    elif args.cmd == "listar":
        items = store.list_memories(namespace=ns, kind=args.tipo, limit=args.limite)
        _out(
            [m.to_dict() for m in items],
            args.json,
            "\n".join(f"{m.id}  ({m.kind}) {m.content}" for m in items) or "Vacío.",
        )
    elif args.cmd == "historial":
        items = store.history(args.clave, namespace=ns)
        _out(
            [m.to_dict() for m in items],
            args.json,
            "\n".join(
                f"{'*' if m.superseded_by is None else ' '} {m.id}  {m.content}" for m in items
            )
            or "Sin versiones.",
        )
    elif args.cmd == "olvidar":
        if args.id:
            n = store.forget(args.id, namespace=ns)
        elif args.que:
            n = store.forget_matching(args.que, namespace=ns)
        else:
            n = store.forget_namespace(ns)
        _out({"borrados": n}, args.json, f"{n} recuerdos borrados.")
    elif args.cmd == "compactar":
        counts = store.compact(namespace=ns, max_episodic=args.max_episodios)
        _out(
            counts,
            args.json,
            f"vencidos: {counts['vencidos']} · recortados: {counts['recortados']}",
        )
    elif args.cmd == "estado":
        st = store.stats()
        _out(st, args.json, json.dumps(st, ensure_ascii=False, indent=2))
    elif args.cmd == "mcp":
        from memoria.mcp_server import McpServer

        McpServer(store, namespace=ns).serve()
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
