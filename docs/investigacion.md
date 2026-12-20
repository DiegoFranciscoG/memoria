# Investigación y fuentes

Fuentes consultadas el 2026-12-20 antes de cerrar el diseño. Cada fila dice qué regla o dato del
proyecto sale de ahí.

| # | Fuente (oficial / confiable) | URL | Consultada | Qué se tomó de aquí |
|---|---|---|---|---|
| 1 | Cormack, Clarke y Büttcher, *Reciprocal Rank Fusion outperforms Condorcet and Individual Rank Learning Methods*, SIGIR 2009 (revisado por pares) | https://www.doi.org/10.1145/1571941.1572114 | 2026-12-20 | Fusión de rankings `1 / (k + posición)` con k = 60 (`ranking.py`). |
| 2 | SQLite, documentación oficial de FTS5 | https://sqlite.org/fts5.html | 2026-12-20 | `bm25()` devuelve valores más bajos para mejores coincidencias (se invierte el signo); `unicode61 remove_diacritics 2` quita tildes de todo el alfabeto latino; tablas de contenido externo sincronizadas con triggers y el comando `'delete'`; `'optimize'` reescribe el índice en un solo árbol. |
| 3 | SQLite, documentación oficial de PRAGMA | https://sqlite.org/pragma.html | 2026-12-20 | `secure_delete` sobrescribe con ceros lo borrado, pero no limpia las tablas internas de FTS5: por eso, al olvidar, además se corre `'optimize'` y `VACUUM`. `journal_mode=DELETE` borra el diario al final de cada transacción (WAL dejaría un archivo aparte). |
| 4 | Model Context Protocol, especificación 2026-07-28: versionado y compatibilidad | https://modelcontextprotocol.io/specification/latest/basic/lifecycle | 2026-12-20 | Sin apretón de manos en la era moderna; error `-32022` con `data.supported` y `data.requested` si la versión no se soporta; un servidor puede atender ambas eras. |
| 5 | MCP 2026-07-28: transporte stdio | https://modelcontextprotocol.io/specification/2026-07-28/basic/transports/stdio.md | 2026-12-20 | Un mensaje JSON-RPC por línea, sin saltos internos; nada que no sea MCP en stdout; los clientes de las dos eras sondean con `server/discover` y vuelven a `initialize` ante cualquier otro error. |
| 6 | MCP 2026-07-28: `server/discover` | https://modelcontextprotocol.io/specification/2026-07-28/server/discover | 2026-12-20 | Forma de `DiscoverResult` (`supportedVersions`, `capabilities`, `_meta` con `serverInfo`, `instructions`). |
| 7 | MCP 2026-07-28: protocolo base | https://modelcontextprotocol.io/specification/2026-07-28/basic/index | 2026-12-20 | Campos obligatorios por solicitud (`io.modelcontextprotocol/protocolVersion` y `clientCapabilities`, si faltan: `-32602`); todo resultado moderno lleva `resultType: "complete"`; protocolo sin estado. |
| 8 | MCP 2025-11-25: ciclo de vida | https://modelcontextprotocol.io/specification/2025-11-25/basic/lifecycle | 2026-12-20 | Apretón de manos `initialize` para clientes anteriores y negociación de versión. |
| 9 | Ollama, documentación oficial de `/api/embed` | https://docs.ollama.com/api/embed | 2026-12-20 | `POST /api/embed` con `model` e `input`; responde `embeddings` (lista de vectores normalizados). |
| 10 | Weinberger et al., *Feature Hashing for Large Scale Multitask Learning*, ICML 2009 | https://arxiv.org/abs/0902.2206 | 2026-12-20 | Truco del hashing con signo para vectores dispersos de tamaño fijo (`HashingEmbedder`). |
| 11 | OWASP Top 10 for LLM Applications 2025, LLM02 Sensitive Information Disclosure | https://genai.owasp.org/llmrisk/llm02/ | 2026-12-20 | Enmascarar y validar datos sensibles **antes** de guardarlos o reutilizarlos (`privacy.py`). |
| 12 | Ley Orgánica de Protección de Datos Personales (Ecuador), R.O. Suplemento 459 del 26 de mayo de 2021 | https://www.gob.ec/regulaciones/ley-organica-proteccion-datos-personales | 2026-12-20 | Minimización y derecho de supresión: tapar datos personales al guardar y borrar de verdad al olvidar. |
| 13 | Stripe, guía del algoritmo de Luhn | https://stripe.com/en-nl/resources/more/how-to-use-the-luhn-algorithm-a-guide-in-applications-for-businesses | 2026-12-20 | Casi todas las tarjetas de pago incluyen el dígito de Luhn: se usa para no confundir cualquier número largo con una tarjeta. |

## Supuestos (no verificados en una fuente oficial)

- **SUPUESTO — validación de la cédula ecuatoriana:** provincia 01-24 o 30, tercer dígito menor que 6
  y dígito verificador módulo 10 (coeficientes 2,1,2,1…). El Registro Civil no publica el algoritmo en
  una página oficial que haya podido consultar; la regla coincide con la de bibliotecas de validación
  de uso amplio (por ejemplo `python-stdnum`, módulo `stdnum.ec.ci`). Si cambia, solo se ajusta
  `cedula_ec_ok` en `privacy.py`.
- **SUPUESTO — formatos de claves de API:** los prefijos (`sk-`, `ghp_`, `github_pat_`, `AKIA`, `AIza`,
  `xox?-`, `glpat-`) son los conocidos públicamente y los que detectan escáneres como gitleaks; los
  proveedores pueden agregar formatos nuevos.
- **SUPUESTO — tokens ≈ caracteres / 4:** estimación práctica para español; el número real depende
  del tokenizador de cada modelo.
- **Datos de evaluación:** `eval/conjunto.json` es sintético y ficticio, escrito para este proyecto.
  No contiene datos de personas reales.
