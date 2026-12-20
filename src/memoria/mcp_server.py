"""Servidor MCP (Model Context Protocol) por stdio, sin dependencias.

Mensajes JSON-RPC 2.0, uno por línea. Implementa lo necesario para que cualquier cliente MCP
(asistentes de escritorio, editores de código) use MEMORIA como herramienta, en las dos eras del
protocolo:

* **Moderna (2026-07-28):** sin sesión. Cada solicitud trae su versión y capacidades en
  ``params._meta``; ``server/discover`` anuncia versiones y capacidades.
* **Anterior (2025-11-25 y previas):** apretón de manos con ``initialize``.

Herramientas: ``tools/list`` y ``tools/call``; además ``ping``.

Decisión de seguridad: el namespace lo fija quien lanza el servidor (MEMORIA_NAMESPACE), no
el modelo. Un agente no puede pedir ni borrar recuerdos de otro agente.
"""

from __future__ import annotations

import json
import sys
from collections.abc import Callable
from typing import IO, Any, cast

from memoria import __version__
from memoria.privacy import PrivacyError
from memoria.store import KINDS, Kind, MemoryStore, StoreError

MODERN_VERSIONS = ("2026-07-28",)
LEGACY_VERSIONS = ("2025-11-25", "2025-06-18", "2025-03-26", "2024-11-05")
SUPPORTED_VERSIONS = MODERN_VERSIONS + LEGACY_VERSIONS
META_VERSION = "io.modelcontextprotocol/protocolVersion"
META_CAPABILITIES = "io.modelcontextprotocol/clientCapabilities"
META_SERVER_INFO = "io.modelcontextprotocol/serverInfo"
UNSUPPORTED_VERSION = -32022
INSTRUCTIONS = "Memoria local del agente. Guarda solo lo que valga la pena recordar."

TOOLS: list[dict[str, Any]] = [
    {
        "name": "memoria_guardar",
        "description": (
            "Guarda un recuerdo duradero sobre el usuario o la tarea. Úsalo para hechos estables "
            "(semantica), preferencias o instrucciones (procedimental) y sucesos (episodica). "
            "Con 'clave' el recuerdo reemplaza la versión anterior de ese dato. Los secretos y "
            "datos personales se tapan automáticamente."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "contenido": {"type": "string", "minLength": 1, "maxLength": 8000},
                "tipo": {"type": "string", "enum": list(KINDS), "default": "episodica"},
                "importancia": {"type": "number", "minimum": 0, "maximum": 1, "default": 0.5},
                "clave": {"type": "string", "pattern": "^[A-Za-z0-9_.:-]{1,128}$"},
                "ttl_dias": {"type": "number", "exclusiveMinimum": 0},
            },
            "required": ["contenido"],
            "additionalProperties": False,
        },
    },
    {
        "name": "memoria_buscar",
        "description": "Busca recuerdos relevantes (palabras + significado) y explica el puntaje.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "consulta": {"type": "string", "minLength": 1},
                "k": {"type": "integer", "minimum": 1, "maximum": 20, "default": 5},
                "tipo": {"type": "string", "enum": list(KINDS)},
            },
            "required": ["consulta"],
            "additionalProperties": False,
        },
    },
    {
        "name": "memoria_contexto",
        "description": "Devuelve un bloque de recuerdos para el prompt, dentro de un presupuesto de tokens.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "consulta": {"type": "string", "minLength": 1},
                "max_tokens": {"type": "integer", "minimum": 50, "maximum": 4000, "default": 400},
            },
            "required": ["consulta"],
            "additionalProperties": False,
        },
    },
    {
        "name": "memoria_olvidar",
        "description": "Borra de verdad un recuerdo por su id (y su historial si tiene clave).",
        "inputSchema": {
            "type": "object",
            "properties": {"id": {"type": "string", "pattern": "^[0-9a-f]{32}$"}},
            "required": ["id"],
            "additionalProperties": False,
        },
    },
]


class ToolError(Exception):
    pass


class McpServer:
    def __init__(self, store: MemoryStore, namespace: str = "default") -> None:
        self.store = store
        self.namespace = namespace
        self.tools: dict[str, Callable[[dict[str, Any]], Any]] = {
            "memoria_guardar": self._guardar,
            "memoria_buscar": self._buscar,
            "memoria_contexto": self._contexto,
            "memoria_olvidar": self._olvidar,
        }

    # -------------------------------------------------------------- herramientas
    @staticmethod
    def _check_args(name: str, args: dict[str, Any]) -> None:
        schema = next(t["inputSchema"] for t in TOOLS if t["name"] == name)
        allowed = set(schema["properties"])
        extra = set(args) - allowed
        if extra:
            raise ToolError(f"argumentos no permitidos: {', '.join(sorted(extra))}")
        missing = [r for r in schema["required"] if r not in args]
        if missing:
            raise ToolError(f"faltan argumentos: {', '.join(missing)}")

    def _guardar(self, a: dict[str, Any]) -> Any:
        tipo = a.get("tipo", "episodica")
        if tipo not in KINDS:
            raise ToolError("tipo inválido")
        r = self.store.add(
            str(a["contenido"]),
            namespace=self.namespace,
            kind=cast(Kind, tipo),
            importance=float(a.get("importancia", 0.5)),
            key=a.get("clave"),
            ttl_days=float(a["ttl_dias"]) if "ttl_dias" in a else None,
        )
        return {
            "id": r.memory.id,
            "estado": r.status,
            "datos_tapados": list(r.redacted_labels),
            "contenido_guardado": r.memory.content,
        }

    def _buscar(self, a: dict[str, Any]) -> Any:
        tipo = a.get("tipo")
        if tipo is not None and tipo not in KINDS:
            raise ToolError("tipo inválido")
        k = int(a.get("k", 5))
        results = self.store.search(
            str(a["consulta"]), namespace=self.namespace, k=max(1, min(k, 20)), kind=tipo
        )
        return [
            {
                "id": r.memory.id,
                "tipo": r.memory.kind,
                "contenido": r.memory.content,
                "puntaje": round(r.score, 5),
                "explicacion": r.explain,
            }
            for r in results
        ]

    def _contexto(self, a: dict[str, Any]) -> Any:
        tokens = max(50, min(int(a.get("max_tokens", 400)), 4000))
        return (
            self.store.context(str(a["consulta"]), namespace=self.namespace, max_tokens=tokens)
            or "Sin recuerdos relevantes."
        )

    def _olvidar(self, a: dict[str, Any]) -> Any:
        return {"borrados": self.store.forget(str(a["id"]), namespace=self.namespace)}

    # -------------------------------------------------------------- JSON-RPC
    def handle(self, message: dict[str, Any]) -> dict[str, Any] | None:
        msg_id = message.get("id")
        method = message.get("method")
        is_notification = "id" not in message
        if message.get("jsonrpc") != "2.0" or not isinstance(method, str):
            return None if is_notification else _error(msg_id, -32600, "Solicitud inválida")
        params = message.get("params") or {}
        if not isinstance(params, dict):
            return None if is_notification else _error(msg_id, -32602, "params debe ser un objeto")

        meta = params.get("_meta")
        modern = isinstance(meta, dict) and META_VERSION in meta
        if modern:
            assert isinstance(meta, dict)
            requested = meta[META_VERSION]
            if requested not in MODERN_VERSIONS:
                if is_notification:
                    return None
                return _error(
                    msg_id,
                    UNSUPPORTED_VERSION,
                    "Unsupported protocol version",
                    {"supported": list(SUPPORTED_VERSIONS), "requested": requested},
                )
            if not isinstance(meta.get(META_CAPABILITIES), dict):
                return (
                    None
                    if is_notification
                    else _error(msg_id, -32602, f"falta _meta.{META_CAPABILITIES}")
                )
        elif method == "server/discover":
            return (
                None if is_notification else _error(msg_id, -32602, f"falta _meta.{META_VERSION}")
            )

        if method == "initialize" and not modern:
            requested = params.get("protocolVersion")
            version = requested if requested in LEGACY_VERSIONS else LEGACY_VERSIONS[0]
            result: Any = {
                "protocolVersion": version,
                "capabilities": {"tools": {"listChanged": False}},
                "serverInfo": {"name": "memoria", "version": __version__},
                "instructions": INSTRUCTIONS,
            }
        elif method == "server/discover":
            result = {
                "supportedVersions": list(SUPPORTED_VERSIONS),
                "capabilities": {"tools": {}},
                "instructions": INSTRUCTIONS,
            }
        elif method == "ping":
            result = {}
        elif method == "tools/list":
            result = {"tools": TOOLS}
        elif method == "tools/call":
            result = self._call(params)
        elif method.startswith("notifications/"):
            return None
        else:
            return (
                None
                if is_notification
                else _error(msg_id, -32601, f"Método no encontrado: {method}")
            )
        if is_notification:
            return None
        if modern:
            # La era moderna exige resultType y recomienda identificarse en cada respuesta.
            result = {
                "resultType": "complete",
                **result,
                "_meta": {META_SERVER_INFO: {"name": "memoria", "version": __version__}},
            }
        return {"jsonrpc": "2.0", "id": msg_id, "result": result}

    def _call(self, params: dict[str, Any]) -> dict[str, Any]:
        name = params.get("name")
        args = params.get("arguments") or {}
        if name not in self.tools or not isinstance(args, dict):
            return _tool_result(f"Herramienta desconocida: {name}", is_error=True)
        try:
            self._check_args(str(name), args)
            data = self.tools[str(name)](args)
        except (ToolError, StoreError, PrivacyError, ValueError, TypeError) as exc:
            return _tool_result(str(exc), is_error=True)
        text = data if isinstance(data, str) else json.dumps(data, ensure_ascii=False, indent=2)
        return _tool_result(text)

    def serve(self, stdin: IO[str] = sys.stdin, stdout: IO[str] = sys.stdout) -> None:
        for line in stdin:
            line = line.strip()
            if not line:
                continue
            try:
                message = json.loads(line)
            except json.JSONDecodeError:
                response: dict[str, Any] | None = _error(None, -32700, "JSON inválido")
            else:
                response = (
                    self.handle(message)
                    if isinstance(message, dict)
                    else _error(None, -32600, "Solicitud inválida")
                )
            if response is not None:
                stdout.write(json.dumps(response, ensure_ascii=False) + "\n")
                stdout.flush()


def _error(msg_id: Any, code: int, message: str, data: Any = None) -> dict[str, Any]:
    error: dict[str, Any] = {"code": code, "message": message}
    if data is not None:
        error["data"] = data
    return {"jsonrpc": "2.0", "id": msg_id, "error": error}


def _tool_result(text: str, *, is_error: bool = False) -> dict[str, Any]:
    return {"content": [{"type": "text", "text": text}], "isError": is_error}
