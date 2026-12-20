# Modelo de datos

Un solo archivo SQLite. Fuentes de cada regla en [investigacion.md](investigacion.md) (columna #).

```mermaid
erDiagram
  MEMORIES ||--o| MEMORIES : "superseded_by (historial de una clave)"
  MEMORIES ||--|| MEMORIES_FTS : "índice BM25 mantenido por triggers"
  META {
    text key PK "schema | embedder"
    text value
  }
  MEMORIES {
    text id PK "uuid4 en hex"
    text namespace "agente dueño del recuerdo"
    text kind "episodica, semantica o procedimental"
    text key "opcional; única entre activos"
    text content "texto ya filtrado"
    real importance "0 a 1"
    real created_at "epoch UTC"
    real updated_at "epoch UTC"
    real last_accessed_at
    int access_count
    real expires_at "ttl opcional"
    text superseded_by FK "versión que la reemplazó"
    blob embedding "pares posición y peso float32"
    int redactions "datos tapados al guardar"
    text metadata "JSON sin datos sensibles"
  }
  MEMORIES_FTS {
    text content "tokenizer unicode61 remove_diacritics 2"
  }
```

## Tablas y reglas

| Tabla | Campo | Tipo | Restricción | Regla / fuente (#) |
|---|---|---|---|---|
| `meta` | `key`, `value` | TEXT | PK en `key` | Guarda la versión del esquema y el embedder; abrir con otro embedder exige `memoria reindexar`. |
| `memories` | `id` | TEXT | PK | `uuid4().hex`; no expone orden ni cantidad. |
| `memories` | `namespace` | TEXT | NOT NULL; `^[A-Za-z0-9_.:-]{1,64}$` | Aislamiento por agente; en MCP lo fija la configuración, no el modelo. |
| `memories` | `kind` | TEXT | CHECK en (`episodica`, `semantica`, `procedimental`) | Solo `episodica` decae con el tiempo. |
| `memories` | `key` | TEXT | Índice único parcial `(namespace, key)` donde `superseded_by IS NULL` | Un dato con clave tiene una sola versión vigente; las anteriores quedan como historial. |
| `memories` | `content` | TEXT | NOT NULL; 1 a 8000 caracteres | Se guarda **después** del filtro de privacidad (#11, #12). |
| `memories` | `importance` | REAL | CHECK 0 a 1 | Peso `0,7 + 0,3 × importancia`. |
| `memories` | `created_at`, `updated_at` | REAL | NOT NULL | Recencia `0,35 + 0,65 × 0,5^(días / vida media)`. |
| `memories` | `expires_at` | REAL | NULL o futuro | Lo vencido no se devuelve; `compactar` lo borra. |
| `memories` | `superseded_by` | TEXT | FK a `memories.id`, diferida, `ON DELETE SET NULL` | La FK diferida permite liberar el índice único y apuntar a la versión nueva en la misma transacción. |
| `memories` | `embedding` | BLOB | NOT NULL | Vector disperso (#10) u Ollama (#9), normalizado L2. |
| `memories` | `redactions` | INTEGER | ≥ 0 | Cuántos datos tapó el filtro, para auditar sin guardar el dato. |
| `memories` | `metadata` | TEXT | JSON; se rechaza si contiene datos sensibles | Minimización (#12). |
| `memories_fts` | `content` | FTS5 | Contenido externo sincronizado por triggers `ai`, `ad`, `au` | BM25 y comando `'delete'` (#2). |

## Índices

- `ix_memories_active (namespace, superseded_by, expires_at)`: filtra recuerdos vigentes del agente.
- `ux_memories_key`: unicidad de la versión vigente de cada clave.

## Datos de ejemplo

No hay migraciones aparte: el esquema se crea con `CREATE ... IF NOT EXISTS` al abrir la base y su
versión queda en `meta.schema`. Los datos de ejemplo son los 30 recuerdos ficticios de
`eval/conjunto.json` y los que crea `examples/demo_agente.py`.
