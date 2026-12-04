"""Protección local de contraseñas: rechazo de las previsibles sin revelar información sensible."""

import httpx
import pytest

from tests.conftest import STRONG_PW, unique_alias, unique_email

# (contraseña, motivos aceptables). Ninguna de estas debe aceptarse.
PROHIBIDAS = [
    ("password1234567", {"common"}),
    ("Contrasena123456789", {"common"}),
    ("contraseñasegura2026", {"predictable", "common"}),
    ("C0ntr@s3ñ@S3gur@!!", {"predictable", "common"}),  # sustituciones tipo leet
    ("mipasswordmipassword", {"predictable", "repetitive", "common"}),
    ("iloveyouiloveyou99", {"predictable", "repetitive", "common"}),
    ("qwertyuiopasdfghjkl", {"predictable", "repetitive", "common"}),
    ("1q2w3e4r5t6y7u8i9o0p", {"predictable", "repetitive", "common"}),
    ("casinovogel20262026", {"contains_identity", "predictable", "repetitive", "common"}),
    ("holamundoholamundo", {"predictable", "repetitive", "common"}),
    ("abcdefghijklmnop", {"repetitive"}),
    ("0123456789012345", {"repetitive"}),
    ("1111222233334444", {"predictable", "repetitive"}),
    ("tequieromucho1234", {"predictable", "common"}),
    ("aaaaaaaaaaaaaaaaaa", {"repetitive"}),
]

ACEPTABLES = [
    STRONG_PW,
    "mi gato come pescado los jueves por la tarde",
    "una frase larga con palabras distintas",
    "Árbol-Ñandú-€uro-cielo-mañana",
    "correcta-caballo-bateria-grapa-7",
    "otra frase larga y muy distinta 2026!",
]


@pytest.mark.parametrize(("password", "motivos"), PROHIBIDAS)
async def test_contrasenas_prohibidas_se_rechazan_sin_revelar_nada(
    client: httpx.AsyncClient, password: str, motivos: set[str]
) -> None:
    r = await client.post(
        "/api/v1/auth/register",
        json={"email": unique_email(), "alias": unique_alias(), "password": password, "age_confirmed": True},
    )
    assert r.status_code == 422, password
    err = r.json()["error"]
    assert err["code"] == "weak_password" and err["reason"] in motivos, (password, err)
    cuerpo = r.text
    assert password not in cuerpo  # nunca se devuelve la contraseña
    # No se revela qué palabra ni qué entrada de la lista coincidió.
    for pista in ("casino", "qwerty", "iloveyou", "hola", "tequiero", "mipassword"):
        assert pista not in cuerpo.lower(), pista


@pytest.mark.parametrize("password", ACEPTABLES)
async def test_frases_largas_y_distintas_se_aceptan(client: httpx.AsyncClient, password: str) -> None:
    r = await client.post(
        "/api/v1/auth/register",
        json={"email": unique_email(), "alias": unique_alias(), "password": password, "age_confirmed": True},
    )
    assert r.status_code == 202, (password, r.text)


async def test_basada_en_correo_o_alias_se_rechaza(client: httpx.AsyncClient) -> None:
    email = "valentina.ruiz@example.com"
    for pw in ("valentinaruiz-2026-xx", "alias_secreto_2026_zz"):
        r = await client.post(
            "/api/v1/auth/register",
            json={"email": email, "alias": "alias_secreto", "password": pw, "age_confirmed": True},
        )
        assert r.status_code == 422 and r.json()["error"]["reason"] == "contains_identity", pw
        assert "valentina" not in r.text.lower() and "alias_secreto" not in r.text.lower()


async def test_el_mismo_control_aplica_al_restablecer_y_al_cambiar(client: httpx.AsyncClient) -> None:
    from tests.conftest import player

    p = await player(client)
    r = await client.post(
        "/api/v1/me/password",
        json={"current_password": STRONG_PW, "new_password": "contrasenasegura2026"},
        headers=p["csrf"],
    )
    assert r.status_code == 422 and r.json()["error"]["code"] == "weak_password"
