"""CLI de punta a punta y T-10: la evaluación reproduce los números del README."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from memoria.cli import main
from memoria.evaluation import evaluate, format_report

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture
def env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    db = tmp_path / "cli.db"
    monkeypatch.setenv("MEMORIA_DB", str(db))
    monkeypatch.setenv("MEMORIA_NAMESPACE", "pruebas")
    for var in ("MEMORIA_EMBEDDER", "MEMORIA_PRIVACY"):
        monkeypatch.delenv(var, raising=False)
    return db


def _json(capsys: pytest.CaptureFixture[str], *argv: str) -> object:
    assert main(["--json", *argv]) == 0
    return json.loads(capsys.readouterr().out)


def test_flujo_cli(env: Path, capsys: pytest.CaptureFixture[str]) -> None:
    saved = _json(
        capsys, "guardar", "Vive en Loja", "--tipo", "semantica", "--clave", "usuario.ciudad"
    )
    assert saved["estado"] == "creado"  # type: ignore[index]
    _json(capsys, "guardar", "Vive en Cuenca", "--tipo", "semantica", "--clave", "usuario.ciudad")
    assert main(["guardar", "Mi correo es ana@ejemplo.ec", "--ttl-dias", "1"]) == 0
    assert "tapado: CORREO" in capsys.readouterr().out

    found = _json(capsys, "buscar", "dónde vive")
    assert found[0]["contenido"] == "Vive en Cuenca"  # type: ignore[index]
    assert main(["buscar", "dónde vive"]) == 0
    assert "vectores #" in capsys.readouterr().out
    assert main(["buscar", "pizza hawaiana"]) == 0
    assert "Sin resultados." in capsys.readouterr().out

    hist = _json(capsys, "historial", "usuario.ciudad")
    assert [h["contenido"] for h in hist] == ["Vive en Cuenca", "Vive en Loja"]  # type: ignore[union-attr]
    assert main(["historial", "usuario.ciudad"]) == 0
    assert main(["listar"]) == 0
    assert "Vive en Cuenca" in capsys.readouterr().out
    ctx = _json(capsys, "contexto", "ciudad donde vive", "--max-tokens", "80")
    assert "Cuenca" in ctx["contexto"]  # type: ignore[index]
    assert main(["contexto", "pizza"]) == 0
    assert "Sin recuerdos" in capsys.readouterr().out
    assert _json(capsys, "compactar", "--max-episodios", "5") == {"vencidos": 0, "recortados": 0}
    assert main(["compactar"]) == 0
    capsys.readouterr()
    st = _json(capsys, "estado")
    assert st["namespaces"] == ["pruebas"]  # type: ignore[index]
    assert main(["estado"]) == 0
    capsys.readouterr()
    assert _json(capsys, "olvidar", "--que", "correo") == {"borrados": 1}
    assert _json(capsys, "olvidar", "--id", hist[0]["id"]) == {"borrados": 2}  # type: ignore[index]
    assert main(["listar"]) == 0
    assert "Vacío." in capsys.readouterr().out
    assert _json(capsys, "olvidar", "--todo") == {"borrados": 0}


def test_cli_errores(
    env: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    assert main(["guardar", "x", "--importancia", "3"]) == 2
    assert "importancia" in capsys.readouterr().err
    monkeypatch.setenv("MEMORIA_PRIVACY", "reject")
    assert main(["guardar", "mi correo es ana@ejemplo.ec"]) == 2
    assert "CORREO" in capsys.readouterr().err
    monkeypatch.setenv("MEMORIA_PRIVACY", "nada")
    assert main(["estado"]) == 2


def test_cli_reindexar(env: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["guardar", "Usa Linux Mint"]) == 0
    capsys.readouterr()
    assert _json(capsys, "reindexar") == {"reindexados": 1}


def test_T10_evaluacion(capsys: pytest.CaptureFixture[str]) -> None:
    report = evaluate(ROOT / "eval" / "conjunto.json")
    modes = report["modos"]
    assert modes["hibrida"]["total"]["recall@3"] >= modes["palabras"]["total"]["recall@3"] + 0.3
    assert modes["hibrida"]["exacta"]["recall@3"] == 1.0
    assert modes["hibrida"]["morfologia"]["recall@3"] == 1.0
    assert "| hibrida |" in format_report(report)
    assert main(["evaluar", "--conjunto", str(ROOT / "eval" / "conjunto.json")]) == 0
    assert "recall@3" in capsys.readouterr().out
