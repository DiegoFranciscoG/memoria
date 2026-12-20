"""T-01: ningún secreto ni dato personal llega al disco."""

from __future__ import annotations

from pathlib import Path

import pytest

from conftest import cedula_valida
from memoria.privacy import PrivacyError, PrivacyFilter, cedula_ec_ok, luhn_ok
from memoria.store import MemoryStore, StoreError

# Claves falsas armadas en tiempo de ejecución para que el escáner de secretos no las confunda.
FAKE_OPENAI = "sk-" + "proj-" + "a1B2c3D4" * 4
FAKE_GITHUB = "ghp_" + "Z9y8X7w6" * 5
FAKE_AWS = "AKIA" + "ABCDEFGHIJKLMNOP"
CEDULA = cedula_valida("010203040")
TARJETA = "4111 1111 1111 1111"  # número de prueba público de Visa


def test_validadores() -> None:
    assert luhn_ok("4111111111111111")
    assert not luhn_ok("4111111111111112")
    assert cedula_ec_ok(CEDULA)
    assert not cedula_ec_ok(CEDULA[:9] + str((int(CEDULA[9]) + 1) % 10))
    assert not cedula_ec_ok("9902030405")  # provincia 99 no existe
    assert not cedula_ec_ok("0172030405")  # tercer dígito >= 6
    assert not cedula_ec_ok("12345")


@pytest.mark.parametrize(
    ("texto", "etiqueta"),
    [
        (f"mi clave de OpenAI es {FAKE_OPENAI}", "CLAVE_API"),
        (f"token {FAKE_GITHUB}", "CLAVE_API"),
        (f"aws {FAKE_AWS}", "CLAVE_API"),
        ("escríbeme a ana.perez@ejemplo.ec", "CORREO"),
        (f"mi cédula es {CEDULA}", "CEDULA"),
        (f"RUC {CEDULA}001", "CEDULA"),
        (f"paga con {TARJETA}", "TARJETA"),
        ("llámame al 0991234567", "TELEFONO"),
        ("o al +593 99 123 4567", "TELEFONO"),
        ("la contraseña: Gatito2026!", "CONTRASENA"),
        ("postgres://app:" + "s3creta" + "@localhost/db", "URI_CON_CREDENCIALES"),
    ],
)
def test_detecta_y_tapa(texto: str, etiqueta: str) -> None:
    result = PrivacyFilter().scan(texto)
    assert etiqueta in result.labels
    assert f"[{etiqueta}]" in result.text


def test_no_tapa_numeros_comunes() -> None:
    texto = "Tengo 32 GB de RAM, nací en 2004 y mi pedido es el 1234567890"
    result = PrivacyFilter().scan(texto)
    assert result.labels == []  # 1234567890 no pasa el módulo 10 de cédula
    assert result.text == texto


def test_modo_rechazo() -> None:
    with pytest.raises(PrivacyError) as exc:
        PrivacyFilter(mode="reject").apply(f"mi cédula {CEDULA}")
    assert exc.value.labels == ["CEDULA"]


def test_nada_sensible_en_el_archivo(tmp_path: Path) -> None:
    db = tmp_path / "m.db"
    with MemoryStore(db) as store:
        r = store.add(
            f"Ana usa la clave {FAKE_OPENAI} y su correo es ana@ejemplo.ec, cédula {CEDULA}"
        )
        assert set(r.redacted_labels) == {"CLAVE_API", "CORREO", "CEDULA"}
        assert r.memory.redactions == 3
        store.search(f"busca la cédula {CEDULA}")
    raw = db.read_bytes()
    for secreto in (FAKE_OPENAI, "ana@ejemplo.ec", CEDULA):
        assert secreto.encode() not in raw


def test_metadata_sensible_rechazada(store: MemoryStore) -> None:
    with pytest.raises(StoreError):
        store.add("hola", metadata={"correo": "ana@ejemplo.ec"})


def test_archivo_solo_para_el_dueno(tmp_path: Path) -> None:
    db = tmp_path / "sub" / "m.db"
    MemoryStore(db).close()
    assert db.stat().st_mode & 0o077 == 0
