"""Filtro de privacidad: se aplica ANTES de guardar o indexar cualquier texto.

Detecta secretos y datos personales con reglas deterministas (expresiones regulares más
validación de dígito verificador cuando existe) y los reemplaza por una etiqueta, o rechaza
el texto completo. Las reglas son conservadoras: prefieren tapar de más antes que guardar
una clave o una cédula en el disco de un agente.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Literal

Mode = Literal["redact", "reject"]


class PrivacyError(ValueError):
    """El texto contiene datos sensibles y la política es rechazar."""

    def __init__(self, labels: list[str]) -> None:
        self.labels = labels
        super().__init__("El texto contiene datos sensibles: " + ", ".join(sorted(set(labels))))


def luhn_ok(digits: str) -> bool:
    """Valida el dígito verificador de una tarjeta (algoritmo de Luhn)."""
    total = 0
    for i, ch in enumerate(reversed(digits)):
        n = int(ch)
        if i % 2 == 1:
            n *= 2
            if n > 9:
                n -= 9
        total += n
    return total % 10 == 0


def cedula_ec_ok(digits: str) -> bool:
    """Valida una cédula ecuatoriana: provincia 01-24 o 30, tercer dígito < 6, módulo 10."""
    if len(digits) != 10 or not digits.isdigit():
        return False
    provincia = int(digits[:2])
    if not (1 <= provincia <= 24 or provincia == 30):
        return False
    if int(digits[2]) >= 6:
        return False
    total = 0
    for i, ch in enumerate(digits[:9]):
        n = int(ch) * (2 if i % 2 == 0 else 1)
        total += n - 9 if n > 9 else n
    verificador = (10 - total % 10) % 10
    return verificador == int(digits[9])


@dataclass(frozen=True)
class Rule:
    label: str
    pattern: re.Pattern[str]
    validator: Callable[[str], bool] | None = None
    group: int = 0


def _only_digits(text: str) -> str:
    return re.sub(r"\D", "", text)


def _card(match_text: str) -> bool:
    digits = _only_digits(match_text)
    return 13 <= len(digits) <= 19 and luhn_ok(digits)


def _cedula_o_ruc(match_text: str) -> bool:
    digits = _only_digits(match_text)
    if len(digits) == 13:
        return digits.endswith("001") and cedula_ec_ok(digits[:10])
    return cedula_ec_ok(digits)


# El orden importa: las reglas más específicas van primero para que la etiqueta sea útil.
DEFAULT_RULES: tuple[Rule, ...] = (
    Rule(
        "CLAVE_PRIVADA",
        re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----[\s\S]*?-----END [A-Z ]*PRIVATE KEY-----"),
    ),
    Rule("JWT", re.compile(r"\beyJ[\w-]{8,}\.eyJ[\w-]{8,}\.[\w-]{8,}")),
    Rule(
        "CLAVE_API",
        re.compile(
            r"\b(?:sk-(?:proj-|ant-)?[A-Za-z0-9_-]{20,}"
            r"|gh[pousr]_[A-Za-z0-9]{30,}|github_pat_[A-Za-z0-9_]{30,}"
            r"|AKIA[0-9A-Z]{16}|AIza[0-9A-Za-z_-]{35}|xox[abprs]-[A-Za-z0-9-]{10,}"
            r"|glpat-[A-Za-z0-9_-]{20,})"
        ),
    ),
    Rule(
        "CONTRASENA",
        re.compile(
            r"(?i)\b(?:password|passwd|pwd|contrase(?:ñ|n)a|clave|token|secret|secreto)"
            r"\s*(?:es|is|=|:)\s*[\"']?([^\s\"']{4,})"
        ),
        group=1,
    ),
    Rule(
        "URI_CON_CREDENCIALES",
        re.compile(r"\b[a-z][a-z0-9+.-]*://[^\s:/@]+:([^\s@/]{3,})@"),
        group=1,
    ),
    Rule("CORREO", re.compile(r"\b[\w.+-]+@[\w-]+(?:\.[\w-]+)+\b")),
    Rule("TARJETA", re.compile(r"\b\d(?:[ -]?\d){12,18}\b"), _card),
    Rule("CEDULA", re.compile(r"\b\d{10}(?:001)?\b"), _cedula_o_ruc),
    Rule(
        "TELEFONO",
        re.compile(
            r"(?:\+593[ -]?|\b0)9\d(?:[ -]?\d){7}\b|(?:\+593[ -]?|\b0)[2-7][ -]?\d{3}[ -]?\d{4}\b"
        ),
    ),
    Rule("IBAN", re.compile(r"\b[A-Z]{2}\d{2}(?: ?[A-Z0-9]{4}){3,7}\b")),
)


@dataclass
class FilterResult:
    text: str
    labels: list[str] = field(default_factory=list)

    @property
    def count(self) -> int:
        return len(self.labels)


@dataclass
class PrivacyFilter:
    mode: Mode = "redact"
    rules: tuple[Rule, ...] = DEFAULT_RULES

    def scan(self, text: str) -> FilterResult:
        """Devuelve el texto con cada hallazgo reemplazado por [ETIQUETA] y la lista de etiquetas."""
        labels: list[str] = []
        out = text
        for rule in self.rules:

            def _sub(m: re.Match[str], rule: Rule = rule) -> str:
                whole = m.group(0)
                if rule.validator is not None and not rule.validator(whole):
                    return whole
                labels.append(rule.label)
                if rule.group:
                    start, end = m.span(rule.group)
                    base = m.start(0)
                    return whole[: start - base] + f"[{rule.label}]" + whole[end - base :]
                return f"[{rule.label}]"

            out = rule.pattern.sub(_sub, out)
        return FilterResult(out, labels)

    def apply(self, text: str) -> FilterResult:
        """Aplica la política: en 'reject' lanza PrivacyError si encontró algo."""
        result = self.scan(text)
        if result.labels and self.mode == "reject":
            raise PrivacyError(result.labels)
        return result
