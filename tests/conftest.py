from __future__ import annotations

from collections.abc import Iterator

import pytest

from memoria.store import MemoryStore


class Clock:
    """Reloj controlable para probar recencia y vencimientos sin esperar."""

    def __init__(self, start: float = 1_766_000_000.0) -> None:
        self.now = start

    def __call__(self) -> float:
        return self.now

    def advance(self, days: float) -> None:
        self.now += days * 86_400


@pytest.fixture
def clock() -> Clock:
    return Clock()


@pytest.fixture
def store(clock: Clock) -> Iterator[MemoryStore]:
    s = MemoryStore(":memory:", clock=clock)
    yield s
    s.close()


def cedula_valida(primeros9: str) -> str:
    """Completa 9 dígitos con el verificador módulo 10 (cédulas sintéticas para pruebas)."""
    total = 0
    for i, ch in enumerate(primeros9):
        n = int(ch) * (2 if i % 2 == 0 else 1)
        total += n - 9 if n > 9 else n
    return primeros9 + str((10 - total % 10) % 10)
