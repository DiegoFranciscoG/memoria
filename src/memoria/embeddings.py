"""Representación vectorial de los recuerdos.

Dos implementaciones con la misma interfaz:

* ``HashingEmbedder`` (por defecto): sin modelos ni descargas. Cada texto se convierte en un
  vector disperso con raíces de palabras y trigramas de caracteres, ubicados en 2^18 posiciones
  con un hash estable (BLAKE2b). Tolera plurales, conjugaciones y errores de tipeo; no entiende
  sinónimos.
* ``OllamaEmbedder`` (opcional): pide el vector a un Ollama que corre en la misma máquina, por
  ejemplo con ``nomic-embed-text``. Entiende paráfrasis, sigue siendo local y gratis.

Los vectores se guardan como pares (posición, peso) en float32, así los densos y los dispersos
comparten formato y la similitud del coseno es la misma función.
"""

from __future__ import annotations

import hashlib
import ipaddress
import json
import math
import struct
import urllib.parse
import urllib.request
from collections import Counter
from typing import Protocol

from memoria.text import stem, words

Vector = dict[int, float]


class Embedder(Protocol):
    name: str

    def embed(self, text: str) -> Vector: ...


def normalize(vec: Vector) -> Vector:
    norm = math.sqrt(sum(v * v for v in vec.values()))
    if norm == 0:
        return {}
    return {k: v / norm for k, v in vec.items()}


def cosine(a: Vector, b: Vector) -> float:
    """Coseno entre vectores ya normalizados (se recorre el más corto)."""
    if len(a) > len(b):
        a, b = b, a
    return sum(v * b.get(k, 0.0) for k, v in a.items())


def pack(vec: Vector) -> bytes:
    items = sorted(vec.items())
    return struct.pack(
        f"<I{len(items)}I{len(items)}f", len(items), *(k for k, _ in items), *(v for _, v in items)
    )


def unpack(blob: bytes) -> Vector:
    (n,) = struct.unpack_from("<I", blob)
    keys = struct.unpack_from(f"<{n}I", blob, 4)
    vals = struct.unpack_from(f"<{n}f", blob, 4 + 4 * n)
    return dict(zip(keys, vals, strict=True))


class HashingEmbedder:
    """Vector disperso de raíces (peso 1) y trigramas de caracteres (peso 0,5) con tf sublineal."""

    def __init__(self, dims_bits: int = 18) -> None:
        self.dims = 1 << dims_bits
        self.name = f"hash-v1-{dims_bits}"

    def _slot(self, feature: str) -> tuple[int, float]:
        digest = hashlib.blake2b(feature.encode(), digest_size=8).digest()
        value = int.from_bytes(digest, "little")
        sign = 1.0 if value >> 63 == 0 else -1.0
        return value % self.dims, sign

    def features(self, text: str) -> Counter[str]:
        feats: Counter[str] = Counter()
        for w in words(text):
            feats["w:" + stem(w)] += 2
            padded = f" {w} "
            for i in range(len(padded) - 2):
                feats["c:" + padded[i : i + 3]] += 1
        return feats

    def embed(self, text: str) -> Vector:
        vec: Vector = {}
        for feat, count in self.features(text).items():
            weight = (1.0 if feat.startswith("w:") else 0.5) * (1.0 + math.log(count))
            idx, sign = self._slot(feat)
            vec[idx] = vec.get(idx, 0.0) + sign * weight
        return normalize(vec)


class EmbedderError(RuntimeError):
    pass


def _is_loopback(url: str) -> bool:
    host = urllib.parse.urlparse(url).hostname or ""
    if host == "localhost":
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


class OllamaEmbedder:
    """Cliente mínimo de la API ``/api/embed`` de Ollama, solo en esta máquina por defecto."""

    def __init__(
        self,
        url: str = "http://localhost:11434",
        model: str = "nomic-embed-text",
        timeout: float = 30.0,
        allow_remote: bool = False,
    ) -> None:
        scheme = urllib.parse.urlparse(url).scheme
        if scheme not in {"http", "https"}:
            raise EmbedderError("OLLAMA_URL debe empezar con http:// o https://")
        if not allow_remote and not _is_loopback(url):
            raise EmbedderError(
                "OLLAMA_URL no apunta a esta máquina; MEMORIA no envía recuerdos fuera sin "
                "MEMORIA_ALLOW_REMOTE_EMBEDDER=1"
            )
        self.url = url.rstrip("/")
        self.model = model
        self.timeout = timeout
        self.name = f"ollama-{model}"

    def embed(self, text: str) -> Vector:
        body = json.dumps({"model": self.model, "input": text}).encode()
        req = urllib.request.Request(  # noqa: S310 - esquema validado en __init__
            self.url + "/api/embed", data=body, headers={"Content-Type": "application/json"}
        )
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as resp:  # noqa: S310
                data = json.load(resp)
        except OSError as exc:
            raise EmbedderError(f"No pude hablar con Ollama en {self.url}: {exc}") from exc
        try:
            values = data["embeddings"][0]
        except (KeyError, IndexError, TypeError) as exc:
            raise EmbedderError("Respuesta de Ollama sin 'embeddings'") from exc
        return normalize({i: float(v) for i, v in enumerate(values) if v})
