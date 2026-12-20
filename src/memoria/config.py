"""Configuración desde variables de entorno (nunca desde archivos versionados)."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path
from typing import cast

from memoria.embeddings import Embedder, HashingEmbedder, OllamaEmbedder
from memoria.privacy import Mode, PrivacyFilter


def default_db_path() -> str:
    base = os.environ.get("XDG_DATA_HOME") or str(Path.home() / ".local" / "share")
    return str(Path(base) / "memoria" / "memoria.db")


@dataclass(frozen=True)
class Settings:
    db_path: str
    namespace: str
    embedder: str
    ollama_url: str
    ollama_model: str
    allow_remote_embedder: bool
    privacy_mode: Mode
    half_life_days: float

    @classmethod
    def from_env(cls, env: dict[str, str] | None = None) -> Settings:
        e = os.environ if env is None else env
        privacy = e.get("MEMORIA_PRIVACY", "redact")
        if privacy not in ("redact", "reject"):
            raise ValueError("MEMORIA_PRIVACY debe ser 'redact' o 'reject'")
        embedder = e.get("MEMORIA_EMBEDDER", "hash")
        if embedder not in ("hash", "ollama"):
            raise ValueError("MEMORIA_EMBEDDER debe ser 'hash' u 'ollama'")
        return cls(
            db_path=e.get("MEMORIA_DB") or default_db_path(),
            namespace=e.get("MEMORIA_NAMESPACE", "default"),
            embedder=embedder,
            ollama_url=e.get("OLLAMA_URL", "http://localhost:11434"),
            ollama_model=e.get("OLLAMA_MODEL", "nomic-embed-text"),
            allow_remote_embedder=e.get("MEMORIA_ALLOW_REMOTE_EMBEDDER") == "1",
            privacy_mode=cast(Mode, privacy),
            half_life_days=float(e.get("MEMORIA_HALF_LIFE_DAYS", "30")),
        )

    def build_embedder(self) -> Embedder:
        if self.embedder == "ollama":
            return OllamaEmbedder(
                self.ollama_url, self.ollama_model, allow_remote=self.allow_remote_embedder
            )
        return HashingEmbedder()

    def build_privacy(self) -> PrivacyFilter:
        return PrivacyFilter(mode=self.privacy_mode)
