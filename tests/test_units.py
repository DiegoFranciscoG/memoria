"""Funciones puras: vectores, ranking, texto, configuración y cliente de Ollama."""

from __future__ import annotations

import json
import threading
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, HTTPServer
from typing import Any

import pytest

from memoria.config import Settings, default_db_path
from memoria.embeddings import EmbedderError, HashingEmbedder, OllamaEmbedder, cosine, pack, unpack
from memoria.ranking import estimate_tokens, importance_weight, recency_weight, rrf
from memoria.store import MemoryStore
from memoria.text import stem, strip_accents, words


def test_pack_unpack_ida_y_vuelta() -> None:
    vec = HashingEmbedder().embed("Prefiere respuestas cortas en Python")
    back = unpack(pack(vec))
    assert back.keys() == vec.keys()
    assert cosine(vec, back) == pytest.approx(1.0, abs=1e-5)
    assert unpack(pack({})) == {}


def test_hashing_es_estable_y_normalizado() -> None:
    e = HashingEmbedder()
    a, b = e.embed("Canela es una perra"), e.embed("Canela es una perra")
    assert a == b
    assert cosine(a, a) == pytest.approx(1.0)
    assert e.embed("de la y") == {}
    assert cosine(e.embed("perros"), e.embed("perro")) > cosine(e.embed("perros"), e.embed("gatos"))


def test_texto() -> None:
    assert strip_accents("Árbol, AÑO y pingüino") == "arbol, año y pinguino"
    assert stem("planificaciones") == stem("planificación".replace("ó", "o"))
    assert stem("sol") == "sol"
    assert words("La casa de Ana") == ["casa", "ana"]


def test_rrf_y_pesos() -> None:
    scores = rrf([["a", "b"], ["b", "c"]])
    assert scores["b"] > scores["a"] > scores["c"]
    assert recency_weight(0, 30) == pytest.approx(1.0)
    assert recency_weight(30, 30) == pytest.approx(0.35 + 0.65 * 0.5)
    assert recency_weight(10_000, 30) == pytest.approx(0.35)
    assert recency_weight(5, 0) == 1.0
    assert importance_weight(0) == pytest.approx(0.7)
    assert importance_weight(1.5) == pytest.approx(1.0)
    assert estimate_tokens("") == 1
    assert estimate_tokens("x" * 40) == 10


def test_settings_desde_entorno(tmp_path: Any) -> None:
    s = Settings.from_env({"MEMORIA_DB": str(tmp_path / "x.db"), "MEMORIA_NAMESPACE": "bot"})
    assert s.namespace == "bot" and s.embedder == "hash" and s.privacy_mode == "redact"
    assert isinstance(s.build_embedder(), HashingEmbedder)
    assert s.build_privacy().mode == "redact"
    with pytest.raises(ValueError, match="MEMORIA_PRIVACY"):
        Settings.from_env({"MEMORIA_PRIVACY": "off"})
    with pytest.raises(ValueError, match="MEMORIA_EMBEDDER"):
        Settings.from_env({"MEMORIA_EMBEDDER": "openai"})
    assert default_db_path().endswith("memoria.db")
    remote = Settings.from_env(
        {"MEMORIA_EMBEDDER": "ollama", "OLLAMA_URL": "http://10.0.0.5:11434"}
    )
    with pytest.raises(EmbedderError, match="no apunta a esta máquina"):
        remote.build_embedder()


def test_ollama_rechaza_esquemas_raros() -> None:
    with pytest.raises(EmbedderError):
        OllamaEmbedder("file:///etc/passwd")
    assert OllamaEmbedder("http://example.org", allow_remote=True).name == "ollama-nomic-embed-text"


class _FakeOllama(BaseHTTPRequestHandler):
    calls: list[dict[str, Any]] = []  # noqa: RUF012

    def do_POST(self) -> None:
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        self.calls.append(body)
        text = body["input"].lower()
        # Vector "semántico" de juguete: dimensión 0 = mascotas, 1 = comida, 2 = otro.
        vec = [
            1.0 if any(w in text for w in ("perra", "mascota")) else 0.0,
            1.0 if any(w in text for w in ("café", "bebida")) else 0.0,
            0.1,
        ]
        payload = {"embeddings": [vec]} if "roto" not in text else {"nada": 1}
        data = json.dumps(payload).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, *_: Any) -> None:
        pass


@pytest.fixture
def fake_ollama() -> Iterator[str]:
    server = HTTPServer(("127.0.0.1", 0), _FakeOllama)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    yield f"http://127.0.0.1:{server.server_port}"
    server.shutdown()
    server.server_close()


def test_ollama_parafrasis_con_servidor_simulado(fake_ollama: str) -> None:
    emb = OllamaEmbedder(fake_ollama, model="modelo-prueba")
    with MemoryStore(embedder=emb) as store:
        store.add("Tiene una perra llamada Canela", kind="semantica")
        store.add("Toma café sin azúcar", kind="semantica")
        top = store.search("¿qué mascota tiene?", mode="vectores")[0]
        assert "Canela" in top.memory.content
    assert _FakeOllama.calls[0]["model"] == "modelo-prueba"
    with pytest.raises(EmbedderError, match="embeddings"):
        emb.embed("vector roto")


def test_ollama_apagado() -> None:
    with pytest.raises(EmbedderError, match="No pude hablar"):
        OllamaEmbedder("http://127.0.0.1:9", timeout=1).embed("hola")
