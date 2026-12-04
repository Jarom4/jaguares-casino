"""Pruebas unitarias: política de contraseñas, Argon2id, cifrado, IP de confianza."""

import pytest
from starlette.requests import Request

from app.core import crypto
from app.modules.auth import passwords
from app.modules.security.netinfo import client_ip


@pytest.mark.parametrize(
    ("pw", "esperado"),
    [
        ("x" * 14, "too_short"),
        ("x" * 129, "too_long"),
        ("passwordpassword", "repetitive"),
        ("Contrasena123456789", "common"),
        ("ccccccccccccccccc", "repetitive"),
        ("abababababababababab", "repetitive"),
        ("0123456789012345", "repetitive"),
        ("una frase larga con palabras distintas", None),
        ("Árbol-Ñandú-€uro-cielo-mañana", None),
    ],
)
def test_politica(pw: str, esperado: str | None) -> None:
    assert passwords.check_policy(pw) == esperado


def test_no_puede_basarse_en_correo_o_alias() -> None:
    assert passwords.check_policy("maria.lopez-2026-xx", email="maria.lopez@example.com") == "contains_identity"
    assert passwords.check_policy("elpoderosogato-1234567", alias="elpoderosogato") == "contains_identity"


async def test_argon2id_hash_y_verificacion() -> None:
    h = await passwords.hash_password("una frase larga con palabras distintas")
    assert h.startswith("$argon2id$v=19$m=19456,t=2,p=1$")
    assert await passwords.verify_password(h, "una frase larga con palabras distintas")
    assert not await passwords.verify_password(h, "otra frase larga con palabras distintas")
    assert not await passwords.verify_password("no-es-un-hash", "x")


def test_cifrado_autenticado_ligado_al_contexto() -> None:
    blob = crypto.encrypt(b"secreto", aad=b"usuario-1")
    assert crypto.decrypt(blob, aad=b"usuario-1") == b"secreto"
    with pytest.raises(Exception):  # noqa: B017, PT011 - cualquier fallo de autenticación
        crypto.decrypt(blob, aad=b"usuario-2")
    tampered = bytearray(blob)
    tampered[-1] ^= 1
    with pytest.raises(Exception):  # noqa: B017, PT011
        crypto.decrypt(bytes(tampered), aad=b"usuario-1")


def test_tokens_aleatorios_y_hash() -> None:
    a, b = crypto.new_token(), crypto.new_token()
    assert a != b and len(a) >= 43
    assert crypto.token_hash(a) != crypto.token_hash(b) and len(crypto.token_hash(a)) == 32


def _req(peer: str, xff: str | None) -> Request:
    headers = [(b"x-forwarded-for", xff.encode())] if xff else []
    return Request({"type": "http", "headers": headers, "client": (peer, 1234), "method": "GET", "path": "/"})


def test_ip_cliente_solo_confia_en_el_proxy() -> None:
    # Par de confianza (red privada de Docker): se usa la IP anunciada por Caddy.
    assert client_ip(_req("172.20.0.5", "203.0.113.9")) == "203.0.113.9"
    # Un cliente directo y no confiable NO puede falsificar su IP con la cabecera.
    assert client_ip(_req("8.8.8.8", "203.0.113.9")) == "8.8.8.8"
    # Basura en la cabecera: se ignora.
    assert client_ip(_req("172.20.0.5", "no-es-ip")) == "172.20.0.5"
