"""T-02 a T-08: búsqueda, aislamiento, deduplicación, versiones, vencimiento, olvido, presupuesto."""

from __future__ import annotations

from pathlib import Path

import pytest

from conftest import Clock
from memoria.embeddings import HashingEmbedder
from memoria.store import MemoryStore, StoreError, fts_query


def test_T02_hibrida_tolera_plurales_y_tipeo(store: MemoryStore) -> None:
    store.add("Prefiere gráficos de barras antes que gráficos de pastel", kind="procedimental")
    store.add("Viaja a Cuenca una vez al mes para visitar a su hermana", kind="semantica")
    store.add("Juega vóley los sábados", kind="semantica")
    # "grafica de barra" no comparte ninguna palabra exacta con el recuerdo
    assert store.search("grafica de barra", mode="palabras") == []
    top = store.search("grafica de barra")[0]
    assert "barras" in top.memory.content
    assert top.explain["rango_vectores"] == 1
    assert "hermana" in store.search("viaje a Cuenca")[0].memory.content
    assert "vóley" in store.search("volei los sabdos")[0].memory.content  # error de tipeo


def test_T02b_palabras_rescatan_terminos_raros_en_textos_largos(store: MemoryStore) -> None:
    """En un texto largo el vector se diluye; BM25 sigue encontrando el término exacto."""
    relleno = " ".join(
        f"punto{i} sobre calificaciones horarios tutorías presupuesto laboratorio docentes"
        for i in range(25)
    )
    store.add(f"Acta de reunión: {relleno} y migrar el servidor a Kubernetes.")
    store.add("Le gusta el vóley")
    assert store.search("kubernetes", mode="vectores") == []
    hit = store.search("kubernetes")  # híbrida
    assert len(hit) == 1 and "Kubernetes" in hit[0].memory.content
    assert hit[0].explain["rango_palabras"] == 1 and hit[0].explain["rango_vectores"] is None


def test_sin_resultados_irrelevantes(store: MemoryStore) -> None:
    store.add("Juega vóley los sábados")
    assert store.search("receta de pizza hawaiana") == []
    assert store.search("   ") == []


def test_T03_namespaces_aislados(store: MemoryStore) -> None:
    store.add("El usuario se llama Ana", namespace="agente-a")
    store.add("El usuario se llama Luis", namespace="agente-b")
    res = store.search("cómo se llama el usuario", namespace="agente-a")
    assert [r.memory.content for r in res] == ["El usuario se llama Ana"]
    assert store.forget_namespace("agente-a") == 1
    assert len(store.list_memories(namespace="agente-b")) == 1
    with pytest.raises(StoreError):
        store.add("x", namespace="../otro")


def test_T04_deduplica_casi_iguales(store: MemoryStore, clock: Clock) -> None:
    a = store.add("Ana prefiere respuestas cortas con ejemplos en Python", importance=0.4)
    clock.advance(1)
    b = store.add("Ana prefiere respuestas cortas, con ejemplos en Python.", importance=0.9)
    assert b.status == "fusionado"
    assert b.memory.id == a.memory.id
    assert b.memory.importance == 0.9
    assert b.memory.updated_at > a.memory.updated_at
    c = store.add("Ana prefiere respuestas largas con ejemplos en Java")
    assert c.status == "creado"


def test_T05_clave_reemplaza_y_guarda_historial(store: MemoryStore, clock: Clock) -> None:
    v1 = store.add("Vive en Loja", kind="semantica", key="usuario.ciudad")
    clock.advance(10)
    v2 = store.add("Vive en Cuenca", kind="semantica", key="usuario.ciudad")
    assert v2.status == "reemplazo" and v2.replaced_id == v1.memory.id
    same = store.add("Vive en Cuenca", kind="semantica", key="usuario.ciudad")
    assert same.status == "fusionado"
    results = store.search("dónde vive")
    assert [r.memory.content for r in results] == ["Vive en Cuenca"]
    history = store.history("usuario.ciudad")
    assert [m.content for m in history] == ["Vive en Cuenca", "Vive en Loja"]
    assert history[1].superseded_by == v2.memory.id
    assert store.forget(v2.memory.id) == 2  # olvidar un dato borra también sus versiones


def test_T06_ttl_vence_y_se_purga(store: MemoryStore, clock: Clock) -> None:
    store.add("Reunión con representantes el viernes a las 10", ttl_days=3)
    assert store.search("reunión representantes")
    clock.advance(4)
    assert store.search("reunión representantes") == []
    assert store.list_memories() == []
    assert store.compact() == {"vencidos": 1, "recortados": 0}


def test_T07_olvidar_borra_del_disco(tmp_path: Path) -> None:
    db = tmp_path / "m.db"
    with MemoryStore(db) as store:
        keep = store.add("Toma café sin azúcar")
        gone = store.add("Le gusta el grupo musical Zorrovolador")
        assert store.forget(gone.memory.id) == 1
        assert store.get(gone.memory.id) is None
        assert store.search("Zorrovolador") == []
        assert store.get(keep.memory.id) is not None
    assert b"Zorrovolador" not in db.read_bytes()
    assert b"zorrovolador" not in db.read_bytes()


def test_olvidar_por_coincidencia(store: MemoryStore) -> None:
    store.add("Su exnovio se llama Pedro")
    store.add("Su exnovio vive en Quito")
    store.add("Le gusta el vóley")
    assert store.forget_matching("exnovio") == 2
    assert [m.content for m in store.list_memories()] == ["Le gusta el vóley"]
    assert store.forget_matching("de la") == 0
    assert store.forget("no-existe") == 0


def test_T08_contexto_respeta_presupuesto(store: MemoryStore) -> None:
    for i in range(30):
        store.add(f"Nota número {i} sobre el proyecto de feria de ciencias con Arduino y sensores")
    block = store.context("feria de ciencias Arduino", max_tokens=120)
    assert block.startswith("Recuerdos relevantes:")
    assert len(block) / 4 <= 120 + 1
    assert block.count("\n- ") >= 3
    assert store.context("receta de pizza") == ""


def test_recencia_e_importancia_ordenan(store: MemoryStore, clock: Clock) -> None:
    store.add("Pidió ayuda con el examen de estadística de segundo")
    clock.advance(120)
    store.add("Pidió ayuda con el examen de estadística de tercero")
    res = store.search("examen de estadística", touch=False)
    assert "tercero" in res[0].memory.content  # el episodio reciente pesa más
    assert res[1].explain["peso_recencia"] < 0.5  # type: ignore[operator]
    # los hechos (semántica) no decaen
    store.add("Es profesora de estadística", kind="semantica")
    fact = store.search("profesora estadística", kind="semantica")[0]
    assert fact.explain["peso_recencia"] == 1.0


def test_busqueda_cuenta_accesos(store: MemoryStore) -> None:
    r = store.add("Usa Linux Mint")
    store.search("Linux")
    store.search("Linux")
    m = store.get(r.memory.id)
    assert m is not None and m.access_count == 2 and m.last_accessed_at is not None


def test_compactar_recorta_episodios(store: MemoryStore, clock: Clock) -> None:
    for i, imp in enumerate([0.1, 0.9, 0.5, 0.2]):
        store.add(f"Episodio distinto {i} " + "abcdefghij"[i] * 5, importance=imp)
        clock.advance(1)
    store.add("Hecho importante", kind="semantica")
    out = store.compact(max_episodic=2)
    assert out["recortados"] == 2
    kept = {m.importance for m in store.list_memories(kind="episodica")}
    assert kept == {0.9, 0.5}
    assert len(store.list_memories(kind="semantica")) == 1


@pytest.mark.parametrize(
    ("kwargs", "msg"),
    [
        ({"content": ""}, "vacío"),
        ({"content": "x" * 8001}, "8000"),
        ({"content": "hola", "importance": 2}, "importancia"),
        ({"content": "hola", "kind": "otra"}, "tipo"),
        ({"content": "hola", "key": "con espacios"}, "clave"),
        ({"content": "hola", "ttl_days": 0}, "ttl"),
    ],
)
def test_validaciones(store: MemoryStore, kwargs: dict[str, object], msg: str) -> None:
    with pytest.raises(StoreError, match=msg):
        store.add(**kwargs)  # type: ignore[arg-type]


def test_fts_query_es_segura() -> None:
    assert fts_query('NEAR(a b) OR "x" AND * -- ;') == '"near" OR "or"'  # "and" es palabra vacía
    assert fts_query("de la y") is None


def test_cambiar_embedder_exige_reindexar(tmp_path: Path) -> None:
    db = str(tmp_path / "m.db")
    with MemoryStore(db) as s:
        s.add("Usa Linux Mint")
    with pytest.raises(StoreError, match="reindexar"):
        MemoryStore(db, embedder=HashingEmbedder(dims_bits=16))
    assert MemoryStore.open_for_reindex(db, HashingEmbedder(dims_bits=16)) == 1
    with MemoryStore(db, embedder=HashingEmbedder(dims_bits=16)) as s:
        assert s.search("linux")[0].memory.content == "Usa Linux Mint"
        st = s.stats()
        assert st["embedder"] == "hash-v1-16"
        assert st["por_tipo"]["episodica"]["activos"] == 1
