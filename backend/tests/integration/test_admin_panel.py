"""Fase 2: panel de administración (ficha de usuario, suspensión, control de juegos, reportes y monitoreo)."""

import httpx

from app.modules.game_engine.bootstrap import publish_builtin_games
from tests.arcade_helpers import hdr
from tests.conftest import STRONG_PW, admin_with_mfa, create_admin, player
from tests.wallet_helpers import user_id_of

ADM = "/api/v1/admin"


async def test_un_jugador_no_entra_al_panel(client: httpx.AsyncClient) -> None:
    p = await player(client)
    uid = await user_id_of(p["email"])
    for path in ("/games", "/reports", "/monitor", "/sports", f"/users/{uid}"):
        assert (await client.get(ADM + path)).status_code == 403, path
    r = await client.post(f"{ADM}/users/{uid}/suspend", json={"reason": "prueba"}, headers=p["csrf"])
    assert r.status_code == 403


async def test_suspender_corta_las_sesiones_y_reactivar_devuelve_el_acceso(make_client) -> None:  # type: ignore[no-untyped-def]
    async with make_client() as pc, make_client() as ac:
        p = await player(pc)
        uid = await user_id_of(p["email"])
        a = await admin_with_mfa(ac)
        r = await ac.get(f"{ADM}/users/{uid}")
        assert r.status_code == 200, r.text
        d = r.json()
        assert (d["status"], d["email"], d["active_sessions"]) == ("active", p["email"], 1)
        assert d["wallet"] is not None and "available" in d["wallet"]
        r = await ac.post(f"{ADM}/users/{uid}/suspend", json={"reason": "conducta"}, headers=a["csrf"])
        assert r.status_code == 200, r.text
        assert r.json() == {"status": "suspended", "sessions_revoked": 1}
        assert (await pc.get("/api/v1/me")).status_code == 401  # la sesión del jugador ya no vale
        r = await pc.post("/api/v1/auth/login", json={"email": p["email"], "password": STRONG_PW})
        assert r.status_code == 401  # y no puede volver a entrar
        assert (
            await ac.post(f"{ADM}/users/{uid}/suspend", json={"reason": "otra"}, headers=a["csrf"])
        ).status_code == 409
        r = await ac.post(f"{ADM}/users/{uid}/reactivate", json={"reason": "revisado"}, headers=a["csrf"])
        assert r.status_code == 200 and r.json() == {"status": "active"}
        r = await pc.post("/api/v1/auth/login", json={"email": p["email"], "password": STRONG_PW})
        assert r.status_code == 200
        events = [e["action"] for e in (await ac.get(f"{ADM}/users/{uid}")).json()["events"]]
        assert "admin.user_suspended" in events and "admin.user_reactivated" in events
        mon = (await ac.get(f"{ADM}/monitor")).json()
        assert {"admin.user_suspended", "admin.user_reactivated"} <= {e["action"] for e in mon["admin_events"]}


async def test_no_se_suspende_a_si_mismo_ni_a_otro_administrador(client: httpx.AsyncClient) -> None:
    other_email, _ = await create_admin()
    a = await admin_with_mfa(client)
    me = await user_id_of(a["email"])
    other = await user_id_of(other_email)
    r = await client.post(f"{ADM}/users/{me}/suspend", json={"reason": "prueba"}, headers=a["csrf"])
    assert r.status_code == 409 and r.json()["error"]["code"] == "cannot_target_self"
    r = await client.post(f"{ADM}/users/{other}/suspend", json={"reason": "prueba"}, headers=a["csrf"])
    assert r.status_code == 409 and r.json()["error"]["code"] == "cannot_target_admin"
    assert (
        await client.post(f"{ADM}/users/{other}/suspend", json={"reason": "x"}, headers=a["csrf"])
    ).status_code == 422
    assert (await client.post(f"{ADM}/users/{other}/suspend", json={"reason": "prueba"})).status_code == 403  # sin CSRF


async def test_pausar_un_juego_lo_quita_del_catalogo_y_rechaza_apuestas(make_client) -> None:  # type: ignore[no-untyped-def]
    await publish_builtin_games()
    async with make_client() as pc, make_client() as ac:
        p = await player(pc)
        a = await admin_with_mfa(ac)
        items = {g["game_id"]: g for g in (await ac.get(f"{ADM}/games")).json()["items"]}
        assert set(items) == {
            "dados",
            "blackjack",
            "ruleta",
            "baccarat",
            "casino_holdem",
            "crash",
            "futbol_1x2",
            "futbol_boleto",
        }
        assert items["futbol_1x2"]["kind"] == items["futbol_boleto"]["kind"] == "sports" and all(
            g["enabled"] for g in items.values()
        )
        r = await ac.post(
            f"{ADM}/games/dados/enabled", json={"enabled": False, "reason": "mantenimiento"}, headers=a["csrf"]
        )
        assert r.status_code == 200, r.text
        assert "dados" not in {g["game_id"] for g in (await pc.get("/api/v1/games")).json()}
        bet = {"variant_id": "suma_2d6", "bet": 100, "params": {"mode": "exact", "value": 7}}
        r = await pc.post("/api/v1/games/dados/rounds", json=bet, headers=hdr(p))
        assert r.status_code == 404
        r = await ac.post(f"{ADM}/games/dados/enabled", json={"enabled": True}, headers=a["csrf"])
        assert r.status_code == 200
        assert "dados" in {g["game_id"] for g in (await pc.get("/api/v1/games")).json()}
        for retired in ("slots", "plinko", "mines", "poker"):
            r = await ac.post(f"{ADM}/games/{retired}/enabled", json={"enabled": True}, headers=a["csrf"])
            assert r.status_code == 404, retired  # un juego retirado no se reactiva desde el panel


async def test_reportes_y_monitoreo(client: httpx.AsyncClient) -> None:
    await admin_with_mfa(client)
    r = await client.get(f"{ADM}/reports", params={"days": 7})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["days"] == 7 and {"daily", "by_game", "users", "top_players"} <= set(body)
    assert body["users"]["total"] >= 1
    assert (await client.get(f"{ADM}/reports", params={"days": 0})).status_code == 422
    m = (await client.get(f"{ADM}/monitor")).json()
    assert m["database"]["ok"] and m["redis"]["ok"] and m["database"]["revision"] == "0019_compras_mercado_pago"
    assert m["counts"]["admins"] >= 1
    s = (await client.get(f"{ADM}/sports")).json()
    assert {lg["sport_key"] for lg in s["leagues"]} >= {"soccer_epl", "soccer_mexico_ligamx", "soccer_spain_la_liga"}
