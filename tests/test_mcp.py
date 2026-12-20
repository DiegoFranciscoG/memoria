"""T-09: el servidor MCP habla JSON-RPC por stdio y respeta su namespace."""

from __future__ import annotations

import io
import json
import os
import subprocess
import sys
from pathlib import Path
from typing import Any

from memoria.mcp_server import SUPPORTED_VERSIONS, McpServer
from memoria.store import MemoryStore


def _rpc(
    server: McpServer, method: str, params: dict[str, Any] | None = None, msg_id: int = 1
) -> Any:
    resp = server.handle({"jsonrpc": "2.0", "id": msg_id, "method": method, "params": params or {}})
    assert resp is not None
    return resp


def _call(server: McpServer, name: str, args: dict[str, Any]) -> dict[str, Any]:
    result: dict[str, Any] = _rpc(server, "tools/call", {"name": name, "arguments": args})["result"]
    return result


def test_ciclo_completo_en_proceso() -> None:
    store = MemoryStore()
    server = McpServer(store, namespace="bot")
    init = _rpc(server, "initialize", {"protocolVersion": "2025-06-18", "capabilities": {}})
    assert init["result"]["protocolVersion"] == "2025-06-18"
    assert init["result"]["capabilities"]["tools"] == {"listChanged": False}
    assert (
        _rpc(server, "initialize", {"protocolVersion": "1999-01-01"})["result"]["protocolVersion"]
        == "2025-11-25"
    )
    assert server.handle({"jsonrpc": "2.0", "method": "notifications/initialized"}) is None
    assert _rpc(server, "ping")["result"] == {}
    names = [t["name"] for t in _rpc(server, "tools/list")["result"]["tools"]]
    assert names == ["memoria_guardar", "memoria_buscar", "memoria_contexto", "memoria_olvidar"]

    saved = _call(
        server,
        "memoria_guardar",
        {"contenido": "Escríbeme a ana@ejemplo.ec, prefiero Python", "tipo": "procedimental"},
    )
    assert not saved["isError"]
    data = json.loads(saved["content"][0]["text"])
    assert data["datos_tapados"] == ["CORREO"]
    assert "ana@ejemplo.ec" not in data["contenido_guardado"]

    found = json.loads(
        _call(server, "memoria_buscar", {"consulta": "Python"})["content"][0]["text"]
    )
    assert found[0]["id"] == data["id"] and "explicacion" in found[0]
    ctx = _call(server, "memoria_contexto", {"consulta": "lenguaje Python", "max_tokens": 100})
    assert "Recuerdos relevantes" in ctx["content"][0]["text"]
    assert store.list_memories(namespace="bot") and not store.list_memories(namespace="default")

    gone = json.loads(_call(server, "memoria_olvidar", {"id": data["id"]})["content"][0]["text"])
    assert gone == {"borrados": 1}
    empty = _call(server, "memoria_contexto", {"consulta": "Python"})
    assert empty["content"][0]["text"] == "Sin recuerdos relevantes."
    store.close()


MODERN_META = {
    "io.modelcontextprotocol/protocolVersion": "2026-07-28",
    "io.modelcontextprotocol/clientCapabilities": {},
    "io.modelcontextprotocol/clientInfo": {"name": "test", "version": "0"},
}


def test_era_moderna_sin_sesion() -> None:
    store = MemoryStore()
    server = McpServer(store, namespace="bot")
    disc = _rpc(server, "server/discover", {"_meta": MODERN_META})["result"]
    assert disc["resultType"] == "complete"
    assert disc["supportedVersions"][:2] == ["2026-07-28", "2025-11-25"]
    assert disc["_meta"]["io.modelcontextprotocol/serverInfo"]["name"] == "memoria"
    # Sin initialize previo: cada solicitud trae su propia versión.
    saved = _rpc(
        server,
        "tools/call",
        {
            "name": "memoria_guardar",
            "arguments": {"contenido": "Usa Linux Mint"},
            "_meta": MODERN_META,
        },
    )["result"]
    assert saved["resultType"] == "complete" and not saved["isError"]
    tools = _rpc(server, "tools/list", {"_meta": MODERN_META})["result"]
    assert len(tools["tools"]) == 4 and tools["resultType"] == "complete"

    bad = _rpc(
        server,
        "tools/list",
        {"_meta": {**MODERN_META, "io.modelcontextprotocol/protocolVersion": "1900-01-01"}},
    )
    assert bad["error"]["code"] == -32022
    assert bad["error"]["data"] == {
        "supported": list(SUPPORTED_VERSIONS),
        "requested": "1900-01-01",
    }
    sin_caps = {k: v for k, v in MODERN_META.items() if not k.endswith("clientCapabilities")}
    assert _rpc(server, "tools/list", {"_meta": sin_caps})["error"]["code"] == -32602
    # Un cliente de las dos eras que sondea con discover sin _meta recibe un error y sigue.
    assert _rpc(server, "server/discover")["error"]["code"] == -32602
    store.close()


def test_errores_de_herramienta_y_protocolo() -> None:
    store = MemoryStore()
    server = McpServer(store)
    assert _call(server, "memoria_guardar", {"contenido": "x", "namespace": "otro"})["isError"]
    assert _call(server, "memoria_guardar", {})["isError"]
    assert _call(server, "memoria_guardar", {"contenido": "x", "tipo": "rara"})["isError"]
    assert _call(server, "memoria_buscar", {"consulta": "x", "tipo": "rara"})["isError"]
    assert _call(server, "no_existe", {})["isError"]
    assert _call(server, "memoria_guardar", {"contenido": "x", "importancia": 5})["isError"]
    assert _rpc(server, "metodo/raro")["error"]["code"] == -32601
    assert server.handle({"jsonrpc": "1.0", "id": 3, "method": "ping"})["error"]["code"] == -32600  # type: ignore[index]
    assert (
        server.handle({"jsonrpc": "2.0", "id": 4, "method": "ping", "params": [1]})["error"]["code"]
        == -32602
    )  # type: ignore[index]
    assert server.handle({"jsonrpc": "2.0", "method": "raro"}) is None

    out = io.StringIO()
    server.serve(io.StringIO('no es json\n\n[1]\n{"jsonrpc":"2.0","id":9,"method":"ping"}\n'), out)
    lines = [json.loads(x) for x in out.getvalue().splitlines()]
    assert [x.get("error", {}).get("code") for x in lines] == [-32700, -32600, None]
    assert lines[2] == {"jsonrpc": "2.0", "id": 9, "result": {}}
    store.close()


def test_proceso_real_por_stdio(tmp_path: Path) -> None:
    env = {**os.environ, "MEMORIA_DB": str(tmp_path / "m.db"), "MEMORIA_NAMESPACE": "asistente"}
    msgs = [
        {
            "jsonrpc": "2.0",
            "id": 1,
            "method": "initialize",
            "params": {
                "protocolVersion": "2025-11-25",
                "capabilities": {},
                "clientInfo": {"name": "test", "version": "0"},
            },
        },
        {"jsonrpc": "2.0", "method": "notifications/initialized"},
        {
            "jsonrpc": "2.0",
            "id": 2,
            "method": "tools/call",
            "params": {
                "name": "memoria_guardar",
                "arguments": {
                    "contenido": "Vive en Loja",
                    "clave": "usuario.ciudad",
                    "tipo": "semantica",
                },
            },
        },
        {
            "jsonrpc": "2.0",
            "id": 3,
            "method": "tools/call",
            "params": {"name": "memoria_buscar", "arguments": {"consulta": "dónde vive"}},
        },
    ]
    proc = subprocess.run(
        [sys.executable, "-m", "memoria", "mcp"],
        input="\n".join(json.dumps(m) for m in msgs) + "\n",
        capture_output=True,
        text=True,
        env=env,
        timeout=30,
        check=True,
    )
    responses = [json.loads(line) for line in proc.stdout.splitlines()]
    assert [r["id"] for r in responses] == [1, 2, 3]
    assert responses[0]["result"]["serverInfo"]["name"] == "memoria"
    assert "Loja" in responses[2]["result"]["content"][0]["text"]
