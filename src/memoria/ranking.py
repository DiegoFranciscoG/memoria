"""Fusión de rankings y pesos de puntuación. Funciones puras para poder probarlas solas."""

from __future__ import annotations

import math
from collections.abc import Sequence

RRF_K = 60


def rrf(rankings: Sequence[Sequence[str]], k: int = RRF_K) -> dict[str, float]:
    """Reciprocal Rank Fusion: suma 1/(k + posición) de cada lista donde aparece el id.

    No necesita calibrar escalas distintas (BM25 no está acotado, el coseno sí): solo usa
    posiciones. k=60 es el valor del artículo original (Cormack et al., 2009).
    """
    scores: dict[str, float] = {}
    for ranking in rankings:
        for position, item in enumerate(ranking, start=1):
            scores[item] = scores.get(item, 0.0) + 1.0 / (k + position)
    return scores


def recency_weight(age_days: float, half_life_days: float, floor: float = 0.35) -> float:
    """Decaimiento exponencial con piso: un recuerdo viejo pesa menos, pero nunca desaparece."""
    if half_life_days <= 0:
        return 1.0
    return floor + (1.0 - floor) * math.pow(0.5, max(age_days, 0.0) / half_life_days)


def importance_weight(importance: float) -> float:
    """Importancia 0 → 0,7; importancia 1 → 1,0. Modula el orden sin tapar la relevancia."""
    return 0.7 + 0.3 * min(max(importance, 0.0), 1.0)


def estimate_tokens(text: str) -> int:
    """Estimación rápida (≈4 caracteres por token en español). No reemplaza al tokenizador real."""
    return max(1, math.ceil(len(text) / 4))
