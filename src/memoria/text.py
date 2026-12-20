"""Normalización de texto en español compartida por el índice de vectores."""

from __future__ import annotations

import re
import unicodedata

_WORD = re.compile(r"[a-z0-9ñ]+")

# Palabras vacías frecuentes: no aportan significado y solo meten ruido al vector.
STOPWORDS = frozenset(
    """a al algo como con de del el ella ellas ellos en era es esa ese eso esta este esto fue ha
    hay la las le les lo los mas me mi mis muy no nos o para pero por que se sea ser si sin sobre
    su sus te tu tus un una uno unos unas y ya yo que cual cuales quien donde cuando cuanto
    tiene tienen tengo hace son estan esta estoy otra otro otros otras the of and to is in""".split()  # noqa: SIM905
)

# Sufijos en orden de longitud: un "stemming" liviano y predecible, no lingüística completa.
_SUFFIXES = (
    "amientos",
    "imientos",
    "amiento",
    "imiento",
    "aciones",
    "uciones",
    "adoras",
    "adores",
    "ancias",
    "encias",
    "mente",
    "acion",
    "ucion",
    "adora",
    "ador",
    "ancia",
    "encia",
    "ables",
    "ibles",
    "istas",
    "able",
    "ible",
    "ista",
    "osos",
    "osas",
    "ando",
    "iendo",
    "aron",
    "ieron",
    "aban",
    "ados",
    "idos",
    "adas",
    "idas",
    "oso",
    "osa",
    "ado",
    "ido",
    "ada",
    "ida",
    "ar",
    "er",
    "ir",
    "es",
    "as",
    "os",
    "a",
    "o",
    "e",
    "s",
)


def strip_accents(text: str) -> str:
    """Quita tildes pero conserva la ñ (en español cambia el significado: año/ano)."""
    text = text.lower().replace("ñ", "\x00")
    decomposed = unicodedata.normalize("NFKD", text)
    plain = "".join(ch for ch in decomposed if not unicodedata.combining(ch))
    return plain.replace("\x00", "ñ")


def stem(word: str) -> str:
    if len(word) <= 4:
        return word
    for suffix in _SUFFIXES:
        if word.endswith(suffix) and len(word) - len(suffix) >= 3:
            return word[: -len(suffix)]
    return word


def words(text: str) -> list[str]:
    """Palabras normalizadas, sin tildes ni palabras vacías."""
    return [w for w in _WORD.findall(strip_accents(text)) if w not in STOPWORDS]
