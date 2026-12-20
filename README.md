# MEMORIA

Memoria local para agentes de IA: recuerda lo que importa entre conversaciones, tapa secretos y datos
personales antes de guardarlos, explica por qué devolvió cada recuerdo y se conecta a cualquier cliente
MCP. Un solo archivo SQLite y cero dependencias.

[![CI](https://github.com/DiegoFranciscoG/memoria/actions/workflows/ci.yml/badge.svg)](https://github.com/DiegoFranciscoG/memoria/actions/workflows/ci.yml)
![Python](https://img.shields.io/badge/Python-3.12%20%7C%203.13-3776AB)
![SQLite](https://img.shields.io/badge/SQLite-FTS5-003B57)
![MCP](https://img.shields.io/badge/MCP-stdio-6E56CF)
![Dependencias](https://img.shields.io/badge/dependencias-0-brightgreen)
![Docker](https://img.shields.io/badge/Docker-compose-2496ED)
![Licencia](https://img.shields.io/badge/licencia-MIT-blue)

**Demo en vivo:** no aplica; es una biblioteca y un servidor local, se prueba con
`docker compose up --build` (ver [Ejecutar en local](#ejecutar-en-local)). **Usuario de prueba:** no hay
cuentas, claves ni conexión a internet.

![Búsqueda con desglose del puntaje, reemplazo de un dato por clave y correo tapado antes de guardar](docs/img/cli.png)

## Problema que resuelve

Un modelo de lenguaje olvida todo al cerrar la conversación. Las soluciones habituales guardan la
memoria en un servicio en la nube, cobran por uso y reciben, sin filtro, lo que el usuario escribió:
correos, claves de API, números de cédula. MEMORIA es la alternativa local: el agente guarda y busca
recuerdos en un archivo de tu máquina, nada sale de ella por defecto y los datos sensibles se tapan
**antes** de llegar al disco.

## Funcionalidades

- **Tres tipos de recuerdo:** episódico (lo que pasó), semántico (hechos) y procedimental
  (preferencias e instrucciones). Solo los episodios pierden peso con el tiempo.
- **Búsqueda híbrida explicable:** BM25 (SQLite FTS5) más similitud de vectores, fusionados con
  Reciprocal Rank Fusion y ajustados por importancia y recencia. Cada resultado trae su desglose.
- **Tolera cómo escribe la gente:** plurales, conjugaciones y errores de tipeo ("arduno",
  "estadistca") con vectores de raíces y trigramas, sin descargar modelos.
- **Paráfrasis opcional y local:** con `MEMORIA_EMBEDDER=ollama` usa un modelo de Ollama en tu misma
  máquina. Rechaza direcciones remotas salvo que lo autorices.
- **Filtro de privacidad:** claves de API (OpenAI, GitHub, AWS, Google, Slack, GitLab), JWT, claves
  privadas, contraseñas, URI con credenciales, correos, teléfonos de Ecuador, cédula y RUC con dígito
  verificador (módulo 10) y tarjetas con Luhn. Tapa o rechaza, según la política.
- **No duplica ni se contradice:** un recuerdo casi igual se fusiona; un dato con `clave`
  (`usuario.ciudad`) reemplaza su versión anterior y guarda el historial.
- **Olvido real:** borrar quita el texto del índice y reescribe el archivo (`secure_delete` +
  `VACUUM`); también hay vencimiento (`ttl`) y recorte de episodios viejos.
- **Presupuesto de tokens:** `contexto` arma un bloque para el prompt que no se pasa del límite.
- **Aislamiento por agente:** cada `namespace` ve solo lo suyo; en MCP lo fija quien lanza el
  servidor, no el modelo.
- **Servidor MCP por stdio** para cualquier cliente MCP (asistentes de escritorio, editores de
  código), compatible con la versión sin sesión 2026-07-28 y con las anteriores basadas en
  `initialize`. También CLI y biblioteca de Python.

## Arquitectura

```mermaid
flowchart LR
  A[Agente / cliente MCP / CLI] --> W[guardar]
  W --> P{Filtro de privacidad<br/>reglas + dígito verificador}
  P -- reject --> X[Error, nada se guarda]
  P -- texto limpio --> E[Vector<br/>hash n-gramas u Ollama local]
  E --> D{¿Duplicado o clave existente?}
  D -- casi igual --> F[Fusionar]
  D -- misma clave --> V[Nueva versión<br/>la anterior queda en historial]
  D -- nuevo --> I[(SQLite<br/>memories + FTS5)]
  F --> I
  V --> I
  A --> B[buscar / contexto]
  B --> K[BM25 FTS5]
  B --> C[Coseno]
  K --> R[RRF]
  C --> R
  R --> S[× importancia × recencia<br/>+ explicación]
  S --> A
```

Código por responsabilidad: `src/memoria/privacy.py` (filtro), `embeddings.py` y `text.py`
(vectores), `ranking.py` (RRF y pesos, funciones puras), `store.py` (SQLite, escritura, búsqueda y
olvido), `mcp_server.py`, `cli.py` y `evaluation.py`.

## Stack y por qué

| Capa | Tecnología | Motivo |
|---|---|---|
| Lenguaje | Python 3.12 / 3.13, tipado estricto (mypy) | El ecosistema de agentes vive en Python; los tipos atrapan errores antes de correr |
| Almacenamiento | SQLite (`sqlite3` de la biblioteca estándar) | Un archivo, transacciones ACID, viene con Python; ideal para la memoria de un usuario |
| Palabras | FTS5 con `unicode61 remove_diacritics` | BM25 nativo y tildes ignoradas, sin otro servicio |
| Vectores | Hashing de raíces y trigramas (BLAKE2b, 2^18 posiciones) | Funciona sin descargar nada y tolera tipeos; Ollama queda como opción para paráfrasis |
| Fusión | Reciprocal Rank Fusion (k = 60) | Combina BM25 y coseno sin calibrar escalas distintas |
| Integración | MCP por stdio (JSON-RPC 2.0), eras 2026-07-28 y 2025-11-25, implementado a mano | Cualquier cliente MCP lo usa; implementarlo deja claro el protocolo y evita dependencias |
| Contenedor | Docker multi-stage + Compose | `docker compose up --build` corre la demo y deja el servidor MCP listo, con usuario sin privilegios y healthcheck |
| Calidad | pytest, cobertura ≥ 85 %, ruff, mypy `--strict`, gitleaks | Las mismas puertas en local y en CI |

## Modelo de datos

```mermaid
erDiagram
  MEMORIES ||--o| MEMORIES : "superseded_by (historial)"
  MEMORIES ||--|| MEMORIES_FTS : "índice BM25 (triggers)"
  META {
    text key PK
    text value
  }
  MEMORIES {
    text id PK
    text namespace
    text kind "episodica, semantica o procedimental"
    text key "opcional, única entre activos"
    text content "ya filtrado"
    real importance "0 a 1"
    real created_at
    real updated_at
    real expires_at "ttl"
    text superseded_by FK
    blob embedding "pares posición y peso float32"
    int redactions
    int access_count
  }
```

`meta` guarda la versión del esquema y el embedder con que se calcularon los vectores; abrir la base
con otro embedder falla con un mensaje que pide `memoria reindexar`. Campos, restricciones y la fuente
de cada regla en [docs/modelo-datos.md](docs/modelo-datos.md), derivado de
[docs/investigacion.md](docs/investigacion.md).

## Ejecutar en local

### Con Docker

```bash
git clone https://github.com/DiegoFranciscoG/memoria && cd memoria
docker compose up --build
```

- `demo` corre la demo del agente con datos ficticios y la evaluación, y termina.
- `mcp` queda corriendo como servidor MCP (healthcheck `memoria estado`), con su base en el volumen
  `memoria-data`, sistema de archivos de solo lectura y usuario sin privilegios. Un cliente lo usa con
  `docker compose run --rm -i mcp`.

No hace falta `.env`: ninguna variable es obligatoria.

### Sin Docker

Requiere Python 3.12 o superior y [uv](https://docs.astral.sh/uv/) (o pip).

```bash
uv sync
uv run python examples/demo_agente.py      # tres "sesiones" con un reloj simulado
```

![Demo: correo tapado, dato reemplazado por clave, duplicado fusionado y bloque de contexto](docs/img/demo.png)

### CLI

```bash
uv run memoria guardar "Vive en Loja" --tipo semantica --clave usuario.ciudad
uv run memoria guardar "Vive en Cuenca" --tipo semantica --clave usuario.ciudad
uv run memoria guardar "Prefiere respuestas cortas en Python" --tipo procedimental --importancia 0.9
uv run memoria buscar "dónde vive"                # con desglose del puntaje
uv run memoria contexto "qué respuestas prefiere" --max-tokens 200
uv run memoria historial usuario.ciudad
uv run memoria olvidar --que "exnovio"            # borrado real
uv run memoria compactar --max-episodios 500
uv run memoria evaluar                            # tabla de Resultados
```

Todas las órdenes aceptan `--json`, `--db` y `--ns`.

### Como servidor MCP

En la configuración de servidores MCP del cliente:

```json
{
  "mcpServers": {
    "memoria": {
      "command": "uv",
      "args": ["--directory", "/ruta/a/memoria", "run", "memoria", "mcp"],
      "env": { "MEMORIA_NAMESPACE": "asistente-personal" }
    }
  }
}
```

El modelo ve cuatro herramientas: `memoria_guardar`, `memoria_buscar`, `memoria_contexto` y
`memoria_olvidar`. Un cliente moderno puede sondear primero con `server/discover`.

### Como biblioteca

```python
from memoria import MemoryStore

with MemoryStore("mi_agente.db") as mem:
    mem.add("Prefiere respuestas cortas", kind="procedimental", importance=0.9)
    mem.add("Vive en Cuenca", kind="semantica", key="usuario.ciudad")
    prompt_extra = mem.context("¿cómo le respondo?", max_tokens=300)
    for r in mem.search("dónde vive"):
        print(r.score, r.memory.content, r.explain)
```

## Variables de entorno

Ninguna es obligatoria. Plantilla en [.env.example](.env.example).

| Variable | Descripción | Por defecto |
|---|---|---|
| `MEMORIA_DB` | Archivo SQLite (se crea con permisos `600`) | `~/.local/share/memoria/memoria.db` |
| `MEMORIA_NAMESPACE` | Namespace del agente | `default` |
| `MEMORIA_EMBEDDER` | `hash` (sin modelos) u `ollama` | `hash` |
| `OLLAMA_URL`, `OLLAMA_MODEL` | Ollama local y modelo de vectores | `http://localhost:11434`, `nomic-embed-text` |
| `MEMORIA_ALLOW_REMOTE_EMBEDDER` | `1` para permitir un Ollama fuera de esta máquina | `0` |
| `MEMORIA_PRIVACY` | `redact` (tapa) o `reject` (rechaza el recuerdo) | `redact` |
| `MEMORIA_HALF_LIFE_DAYS` | Días para que un episodio pese la mitad | `30` |

## API

No es una API REST, así que no tiene Swagger: se usa como biblioteca, CLI o servidor MCP.


| Interfaz | Operaciones |
|---|---|
| Python (`MemoryStore`) | `add`, `search`, `context`, `list_memories`, `history`, `get`, `forget`, `forget_matching`, `forget_namespace`, `compact`, `stats`, `reindex` |
| CLI (`memoria`) | `guardar`, `buscar`, `contexto`, `listar`, `historial`, `olvidar`, `compactar`, `estado`, `evaluar`, `reindexar`, `mcp` |
| MCP (stdio) | `server/discover` (2026-07-28), `initialize` (2025-11-25 y anteriores), `ping`, `tools/list`, `tools/call` con `memoria_guardar`, `memoria_buscar`, `memoria_contexto`, `memoria_olvidar` |

Puntaje de búsqueda:
`RRF(rango BM25, rango coseno) × (0,7 + 0,3 × importancia) × recencia`, donde
`recencia = 0,35 + 0,65 × 0,5^(días / vida media)` solo para episodios (los hechos y preferencias
valen 1).

## Tests y cobertura

```bash
uv run pytest --cov      # 54 pruebas, cobertura 98 % (mínimo exigido 85 %)
uv run ruff check src tests examples && uv run mypy
```

| Prueba | Qué verifica | Dónde |
|---|---|---|
| T-01 | Ningún secreto, correo, cédula ni tarjeta aparece en los bytes del archivo SQLite | `tests/test_privacy.py` |
| T-02 | La búsqueda híbrida encuentra plurales y tipeos que BM25 no ve; nada para consultas sin relación | `tests/test_store.py` |
| T-02b | BM25 rescata términos raros en textos largos donde el vector se diluye | `tests/test_store.py` |
| T-03 | Un namespace no ve ni borra recuerdos de otro | `tests/test_store.py` |
| T-04 | Un casi-duplicado se fusiona y conserva la mayor importancia | `tests/test_store.py` |
| T-05 | Una clave reemplaza su versión anterior y conserva el historial | `tests/test_store.py` |
| T-06 | Lo vencido no se devuelve y `compactar` lo borra | `tests/test_store.py` |
| T-07 | `olvidar` quita el texto del índice y del archivo en disco | `tests/test_store.py` |
| T-08 | `contexto` no pasa el presupuesto de tokens | `tests/test_store.py` |
| T-09 | El servidor MCP responde por stdio en un proceso real, en las dos eras del protocolo, y respeta su namespace | `tests/test_mcp.py` |
| T-10 | La evaluación reproduce la tabla de Resultados | `tests/test_cli_eval.py` |

El cliente de Ollama se prueba contra un servidor HTTP simulado; el CI no descarga modelos.

### Resultados de la evaluación

Medidos con `memoria evaluar` sobre [eval/conjunto.json](eval/conjunto.json): 30 recuerdos y 27
consultas **sintéticas** (la usuaria "Ana" es ficticia), con un único recuerdo correcto por consulta.
Celda = recall@3 / MRR@10.

![Salida de memoria evaluar](docs/img/evaluacion.png)

| Modo | Total | Exacta (6) | Morfología (6) | Error de tipeo (6) | Paráfrasis (9) |
|---|---|---|---|---|---|
| Solo palabras (BM25) | 0,30 / 0,30 | 1,00 / 1,00 | 0,00 / 0,00 | 0,17 / 0,17 | 0,11 / 0,11 |
| Solo vectores | 0,70 / 0,68 | 1,00 / 1,00 | 1,00 / 0,89 | 0,67 / 0,67 | 0,33 / 0,33 |
| **Híbrida** | **0,70 / 0,68** | 1,00 / 1,00 | 1,00 / 0,89 | 0,67 / 0,67 | 0,33 / 0,33 |

Cómo leerlo, sin maquillaje:

- Pasar de solo palabras a híbrida sube el recall@3 de 0,30 a 0,70.
- En este conjunto híbrida y vectores empatan. La parte de palabras se gana su lugar en textos largos:
  un término raro ("Kubernetes") dentro de un acta larga diluye el vector y BM25 lo sigue encontrando
  (prueba `T-02b`).
- Las paráfrasis ("¿qué mascota tiene?" → "una perra llamada Canela") son el límite del modo sin
  modelos: 3 de 9. Para eso existe `MEMORIA_EMBEDDER=ollama`; no está medido aquí porque el CI no
  corre modelos. Se puede medir en local con `MEMORIA_EMBEDDER=ollama memoria evaluar`.
- Es un conjunto pequeño hecho para este proyecto: sirve para comparar modos, no como promedio general.

Rendimiento medido en un Intel Xeon de 2,3 GHz (4 núcleos), con el embedder por defecto:

| Recuerdos | Guardar (por recuerdo) | Buscar p50 | Tamaño del archivo |
|---|---|---|---|
| 1 000 | 2,3 ms | 10 ms | 1,2 MB |
| 5 000 | 5,4 ms | 50 ms | 5,7 MB |

La búsqueda por vectores recorre todos los recuerdos activos del namespace: crece en línea recta y
es cómoda hasta unas decenas de miles de recuerdos por agente. Ver [Roadmap](#roadmap).

## Despliegue

No se despliega en un servidor: la memoria vive en la máquina de quien usa el agente, que es justo la
idea. Se instala desde el repositorio (`uv sync` o `pip install .`) o con la imagen de Docker. El CI
construye la rueda y la prueba en un entorno limpio para comprobar que no arrastra dependencias.

## Seguridad aplicada

- Privacidad antes de persistir: el texto se filtra antes de calcular vectores, indexar o escribir,
  y la consulta de búsqueda también pasa por el filtro. La metadata con datos sensibles se rechaza.
- Archivo con permisos `600`, `journal_mode=DELETE` (sin archivo `-wal` con copias) y
  `secure_delete=ON`. Como `secure_delete` no limpia las tablas internas de FTS5, al olvidar también
  se rehace el índice (`optimize`) y se reescribe el archivo (`VACUUM`).
- SQL siempre parametrizado; el texto del usuario nunca llega como sintaxis FTS5 (cada término va
  entre comillas y unido con `OR`).
- Sin red por defecto. Ollama solo en `localhost` salvo permiso explícito; solo `http` y `https`.
- MCP: el namespace no es un argumento de las herramientas; los argumentos extra se rechazan; en la
  era moderna cada solicitud sin versión o capacidades se rechaza con `-32602` y una versión no
  soportada con `-32022`.
- Docker: imagen multi-stage con versión fija, usuario sin privilegios (uid 10001), healthcheck; en
  Compose, sistema de archivos de solo lectura, `cap_drop: ALL` y `no-new-privileges`.
- Escaneo de secretos con gitleaks en cada push; Dependabot para acciones y dependencias. Detalle en
  [SECURITY.md](SECURITY.md).

## Decisiones técnicas

- **Cero dependencias en ejecución:** el paquete instala solo código propio (el CI lo verifica en un
  entorno limpio). Menos superficie de ataque y nada que se rompa por una actualización ajena.
- **Hashing en vez de un modelo de vectores por defecto:** un modelo pesa cientos de MB y no ayuda con
  los tipeos; el hashing es instantáneo, determinista y fácil de probar. Las paráfrasis quedan para
  Ollama, opcional.
- **RRF en vez de sumar puntajes:** BM25 no tiene techo y el coseno va de -1 a 1; sumarlos obliga a
  calibrar pesos. RRF solo usa posiciones.
- **Deduplicar contra 20 candidatos de FTS5, no contra toda la base:** la primera versión comparaba
  con todos los recuerdos y cargar 10 000 no terminó en 10 minutos; dos textos casi iguales siempre
  comparten palabras.
- **Clave con historial en vez de sobrescribir:** el agente usa la versión vigente y la anterior
  queda para saber cuándo cambió un dato.
- **MCP implementado a mano:** el subconjunto que usa un servidor de herramientas es pequeño
  (JSON-RPC por líneas); hacerlo sin SDK mantiene el proyecto sin dependencias.

## Roadmap

- [ ] Índice aproximado de vectores (por ejemplo `sqlite-vec`) para más de 50 000 recuerdos por agente.
- [ ] Medir y publicar los resultados con `nomic-embed-text` en Ollama.
- [ ] Resumir episodios viejos en hechos con un modelo local antes de recortarlos.
- [ ] Cifrado del archivo en reposo con una clave del llavero del sistema.

## Fuentes de datos y licencias

- Datos de evaluación y de la demo: sintéticos y ficticios, escritos para este proyecto
  ([eval/conjunto.json](eval/conjunto.json)). Ninguna persona es real.
- Algoritmos y especificaciones: Reciprocal Rank Fusion (Cormack, Clarke y Büttcher, SIGIR 2009),
  feature hashing (Weinberger et al., ICML 2009), SQLite FTS5 y la especificación de Model Context
  Protocol. Enlaces y qué se tomó de cada una en [docs/investigacion.md](docs/investigacion.md).
- Código de este repositorio: MIT.

## Autor

**Diego Francisco Granda Zhingre** · [GitHub](https://github.com/DiegoFranciscoG) · [LinkedIn](https://www.linkedin.com/in/diego-francisco-g-61b793254/)
