"""Demo: un "agente" que recuerda entre sesiones. Ejecuta: uv run python examples/demo_agente.py

Simula tres conversaciones separadas por días con un reloj falso, para ver deduplicación,
reemplazo por clave, filtro de privacidad, recencia y el bloque de contexto final.
Usa una base temporal; no toca tu memoria real.
"""

from __future__ import annotations

import tempfile
from pathlib import Path

from memoria import MemoryStore

DAY = 86_400.0


class Reloj:
    def __init__(self) -> None:
        self.t = 1_766_000_000.0

    def __call__(self) -> float:
        return self.t


def main() -> None:
    reloj = Reloj()
    with tempfile.TemporaryDirectory() as tmp:
        db = Path(tmp) / "demo.db"
        with MemoryStore(db, clock=reloj) as mem:
            print("== Sesión 1 ==")
            r = mem.add("La usuaria vive en Loja", kind="semantica", key="usuario.ciudad")
            print(r.status, "→", r.memory.content)
            r = mem.add(
                "Prefiere respuestas cortas con ejemplos en Python",
                kind="procedimental",
                importance=0.9,
            )
            print(r.status, "→", r.memory.content)
            r = mem.add("Mi correo es ana@ejemplo.ec y quiero ayuda con un examen de estadística")
            print(r.status, "→", r.memory.content, "| tapado:", r.redacted_labels)

            reloj.t += 40 * DAY
            print("\n== Sesión 2 (40 días después) ==")
            r = mem.add("La usuaria vive en Cuenca", kind="semantica", key="usuario.ciudad")
            print(r.status, "→", r.memory.content, "(reemplaza a", r.replaced_id, ")")
            r = mem.add("Prefiere respuestas cortas, con ejemplos en Python.", kind="procedimental")
            print(r.status, "→ no se duplica:", r.memory.content)
            mem.add("Pidió ideas para la feria de ciencias con un sensor de humedad y Arduino")

        print("\n== Sesión 3: el agente se reinicia y abre el mismo archivo ==")
        with MemoryStore(db, clock=reloj) as mem:
            for res in mem.search("proyecto con arduno para la feria", k=2):
                e = res.explain
                print(f"[{res.score:.4f}] {res.memory.content}")
                print(
                    f"    palabras #{e['rango_palabras']} · vectores #{e['rango_vectores']} · recencia x{e['peso_recencia']}"
                )
            print()
            print(mem.context("qué respuestas prefiere y dónde vive", max_tokens=80))
            print(
                "\nHistorial de usuario.ciudad:", [m.content for m in mem.history("usuario.ciudad")]
            )


if __name__ == "__main__":
    main()
