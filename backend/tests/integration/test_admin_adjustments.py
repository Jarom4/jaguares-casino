"""H8 + R1 · DOBLE APROBACIÓN. Se ejecuta con la base IGUAL que en producción (sin atajos de pruebas). La web solicita,
rechaza y cancela; APROBAR exige las firmas del solicitante y de otra persona en la tesorería."""

import asyncio
import uuid
from collections.abc import AsyncIterator
from typing import Any

import httpx
import pytest
import pytest_asyncio
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from app.db.session import get_sessionmaker
from app.modules.integrity.signatures import payload_hash
from app.modules.wallet import ledger, service
from app.modules.wallet.ledger import LedgerRequest, Posting, execute
from app.modules.wallet.verify import verify_ledger
from tests.conftest import admin_with_mfa, create_admin, login, player
from tests.treasury_helpers import new_key, sign
from tests.wallet_helpers import (
    balances,
    count,
    make_user,
    owner_engine,
    production_guards,
    unlinked_settlements_allowed,
    user_id_of,
)

A = "/api/v1/admin"
REASON = "Corrección acordada con el jugador por un error de prueba"


@pytest_asyncio.fixture(autouse=True)
async def strict_approval() -> AsyncIterator[None]:
    async with production_guards():
        yield


@pytest_asyncio.fixture
async def two_admins(make_client) -> AsyncIterator[tuple[dict[str, Any], dict[str, Any]]]:  # type: ignore[no-untyped-def]
    """Dos administradores distintos, cada uno con su sesión, segundo factor y token CSRF."""
    async with make_client() as c1, make_client() as c2:
        out = []
        for c in (c1, c2):
            a = await admin_with_mfa(c)
            a["client"] = c
            a["uid"] = await user_id_of(a["email"])
            a["key"], a["key_id"] = await new_key(a["uid"])
            out.append(a)
        yield out[0], out[1]


async def victim() -> uuid.UUID:
    return await make_user()  # jugador con billetera (sin saldo inicial)


def headers(a: dict[str, Any], key: str | None = None) -> dict[str, str]:
    return {**a["csrf"], **({"Idempotency-Key": key or f"req-{uuid.uuid4().hex[:20]}"})}


async def create(
    a: dict[str, Any], target: uuid.UUID, amount: int | None = 500, key: str | None = None, **extra: Any
) -> httpx.Response:
    body = {"kind": "adjust", "target_user": str(target), "amount": amount, "reason": REASON, **extra}
    return await a["client"].post(f"{A}/adjustments", json=body, headers=headers(a, key))


async def decide(a: dict[str, Any], request: dict[str, Any], verb: str, **extra: Any) -> httpx.Response:
    body: dict[str, Any] = {"payload_hash": request["payload_hash"], **extra}
    if verb == "reject":
        body.setdefault("note", "No procede: falta el comprobante de la reclamación")
    return await a["client"].post(f"{A}/adjustments/{request['id']}/{verb}", json=body, headers=a["csrf"])


async def view(a: dict[str, Any], request_id: str) -> dict[str, Any]:
    return dict((await a["client"].get(f"{A}/adjustments/{request_id}")).json())


async def approve(requester: dict[str, Any], approver: dict[str, Any], request: dict[str, Any]) -> str:
    """El flujo legítimo completo: firma quien solicitó y firma otra persona; con las dos firmas se ejecuta."""
    first = await sign(request["id"], requester["key"], reviewed_hash=request["payload_hash"])
    assert first == "signed", first
    return await sign(request["id"], approver["key"], reviewed_hash=request["payload_hash"])


async def third_admin(client: httpx.AsyncClient) -> dict[str, Any]:
    third = await admin_with_mfa(client)
    third["client"] = client
    third["uid"] = await user_id_of(third["email"])
    third["key"], third["key_id"] = await new_key(third["uid"])
    return third


async def adjusts() -> int:
    return await count("SELECT count(*) FROM ledger_transactions WHERE type IN ('admin_adjust','reversal')")


# ------------------------------------------------------------------------------------------------ flujo obligatorio
async def test_solicitar_no_mueve_nada_y_aprobar_por_otro_ejecuta_una_vez_con_auditoria(two_admins) -> None:  # type: ignore[no-untyped-def]
    a, b = two_admins
    target = await victim()
    r = await create(a, target, 750)
    assert r.status_code == 200, r.text
    q = r.json()
    assert (q["status"], q["amount"], q["reason"], q["can_decide"], q["can_cancel"]) == (
        "pending",
        750,
        REASON,
        False,
        True,
    )
    assert q["requested_by"]["id"] == str(a["uid"]) and q["target"]["id"] == str(target) and q["decided_by"] is None
    assert await adjusts() == 0 and (await balances(target))[:3] == (0, 0, 0)
    seen = (await b["client"].get(f"{A}/adjustments", params={"status": "pending"})).json()["items"]
    assert [x["id"] for x in seen] == [q["id"]] and seen[0]["can_decide"] is True
    web = await decide(b, seen[0], "approve")  # la web ya no aprueba, ni siquiera con sesión y MFA válidos
    assert web.status_code == 409 and web.json()["error"]["code"] == "signature_required", web.text
    assert await sign(q["id"], a["key"]) == "signed"  # una sola firma no mueve nada
    assert await adjusts() == 0 and (await view(b, q["id"]))["signatures"] == ["request"]
    assert await sign(q["id"], b["key"], reviewed_hash=q["payload_hash"]) == "executed"
    d = await view(b, q["id"])
    assert (
        d["status"] == "executed" and d["decided_by"]["id"] == str(b["uid"]) and d["executed_tx_id"] and d["decided_at"]
    )
    assert (await balances(target))[:3] == (750, 0, 0) and await adjusts() == 1
    assert [e["action"] for e in d["audit"]] == [
        "admin.adjustment_requested", "admin.adjustment_signed", "admin.adjustment_signed", "admin.adjustment_executed",
    ]  # fmt: skip
    executed = d["audit"][-1]
    assert executed["data"]["reviewed_digest"] == q["payload_hash"] and executed["actor_id"] == str(b["uid"])
    assert d["signatures"] == ["request", "approval"]
    async with get_sessionmaker()() as db:
        assert (await verify_ledger(db)).ok
    verify = await b["client"].get(f"{A}/audit/verify")
    assert verify.json()["ok"] is True


async def test_rechazar_cierra_sin_mover_nada_y_no_se_puede_reabrir(two_admins) -> None:  # type: ignore[no-untyped-def]
    a, b = two_admins
    q = (await create(a, await victim())).json()
    r = await decide(b, q, "reject")
    assert r.status_code == 200 and r.json()["status"] == "rejected" and r.json()["decision_note"]
    again = await decide(b, q, "reject")
    assert again.status_code == 409 and again.json()["error"]["code"] == "already_decided"
    for key in (a["key"], b["key"]):
        with pytest.raises(Exception, match="already_decided"):
            await sign(q["id"], key)
    assert await adjusts() == 0


async def test_quien_crea_nunca_puede_aprobar_ni_rechazar_y_solo_el_puede_cancelar(two_admins) -> None:  # type: ignore[no-untyped-def]
    a, b = two_admins
    q = (await create(a, await victim())).json()
    r = await decide(a, q, "reject")
    assert r.status_code == 403 and r.json()["error"]["code"] == "self_approval", r.text
    for _ in range(2):  # firmar dos veces como solicitante no cuenta como segunda persona
        assert await sign(q["id"], a["key"]) == "signed"
    assert await adjusts() == 0
    other = await b["client"].post(f"{A}/adjustments/{q['id']}/cancel", headers=b["csrf"])
    assert other.status_code == 403
    assert (await a["client"].post(f"{A}/adjustments/{q['id']}/cancel", headers=a["csrf"])).json()[
        "status"
    ] == "cancelled"
    with pytest.raises(Exception, match="already_decided"):
        await sign(q["id"], b["key"])
    assert await adjusts() == 0


async def test_jugadores_y_anonimos_no_pueden_nada(two_admins, make_client) -> None:  # type: ignore[no-untyped-def]
    a, _b = two_admins
    q = (await create(a, await victim())).json()
    async with make_client() as anon, make_client() as c:
        assert (await anon.get(f"{A}/adjustments")).status_code == 401
        p = await player(c)
        me = await user_id_of(p["email"])
        for method, path, body in (
            ("get", "/adjustments", None),
            ("get", f"/adjustments/{q['id']}", None),
            ("get", f"/users/{me}/wallet", None),
            ("post", "/adjustments", {"kind": "adjust", "target_user": str(me), "amount": 999999, "reason": REASON}),
            ("post", f"/adjustments/{q['id']}/approve", {"payload_hash": q["payload_hash"]}),
            ("post", f"/adjustments/{q['id']}/reject", {"payload_hash": q["payload_hash"], "note": REASON}),
            ("post", f"/adjustments/{q['id']}/cancel", None),
        ):
            r = await c.request(
                method, A + path, json=body, headers={**p["csrf"], "Idempotency-Key": "req-jugador-0001"}
            )
            assert r.status_code == 403, (path, r.status_code, r.text)
    assert await adjusts() == 0


async def test_sin_segundo_factor_completo_reciente_o_csrf_no_se_decide(two_admins) -> None:  # type: ignore[no-untyped-def]
    a, b = two_admins
    q = (await create(a, await victim())).json()
    body = {"payload_hash": q["payload_hash"], "note": REASON}
    r = await b["client"].post(f"{A}/adjustments/{q['id']}/reject", json=body)
    assert r.status_code == 403  # sin token CSRF
    eng = owner_engine()
    async with eng.begin() as conn:
        await conn.execute(
            text("UPDATE sessions SET mfa_verified_at = now() - interval '1 hour' WHERE user_id = :u"), {"u": b["uid"]}
        )
    await eng.dispose()
    r = await decide(b, q, "reject")
    assert r.status_code == 403 and r.json()["error"]["code"] == "mfa_step_up_required", r.text
    assert (await view(a, q["id"]))["status"] == "pending" and await adjusts() == 0


async def test_un_administrador_sin_segundo_factor_completado_no_entra(make_client) -> None:  # type: ignore[no-untyped-def]
    async with make_client() as c:
        email, _alias = await create_admin()
        data = await login(c, email)
        assert data["state"] == "mfa_enroll_required"
        r = await c.get(f"{A}/adjustments")
        assert r.status_code == 403 and r.json()["error"]["code"] == "mfa_required", r.text


# ------------------------------------------------------------------------------------------------ datos ligados a lo revisado
async def test_la_aprobacion_va_ligada_a_la_huella_de_lo_revisado(two_admins) -> None:  # type: ignore[no-untyped-def]
    a, b = two_admins
    target = await victim()
    first = (await create(a, target, 500)).json()
    second = (await create(a, target, 900000)).json()
    assert first["payload_hash"] != second["payload_hash"]
    with pytest.raises(Exception, match="payload_mismatch"):  # huella de otra solicitud
        await sign(second["id"], b["key"], reviewed_hash=first["payload_hash"])
    with pytest.raises(Exception, match="payload_mismatch"):
        await sign(first["id"], b["key"], reviewed_hash="00" * 32)
    assert await count("SELECT count(*) FROM admin_signatures") == 0 and await adjusts() == 0
    assert (await balances(target))[:3] == (0, 0, 0)
    recomputed = payload_hash(uuid.UUID(first["id"]), "adjust", target, 500, None, REASON, a["uid"]).hex()
    assert recomputed == first["payload_hash"]


@pytest.mark.parametrize(
    "sql",
    [
        "UPDATE admin_requests SET amount = 999999",
        "UPDATE admin_requests SET target_user = requested_by",
        "UPDATE admin_requests SET reason = 'otro motivo distinto y largo'",
        "UPDATE admin_requests SET requested_by = :b",
        "UPDATE admin_requests SET payload_hash = sha256('x')",
        "UPDATE admin_requests SET status = 'executed', decided_by = requested_by, decided_at = now(), executed_tx_id = gen_random_uuid()",
        "UPDATE admin_requests SET status = 'rejected', decided_by = requested_by, decided_at = now()",
        "DELETE FROM admin_requests",
    ],
)
async def test_la_base_impide_alterar_la_solicitud(two_admins, sql: str) -> None:  # type: ignore[no-untyped-def]
    a, b = two_admins
    q = (await create(a, await victim())).json()
    async with get_sessionmaker()() as db:  # con el rol de la APLICACIÓN
        with pytest.raises(DBAPIError):
            await db.execute(text(sql), {"b": b["uid"]})
            await db.commit()
    assert (await a["client"].get(f"{A}/adjustments/{q['id']}")).json()["status"] == "pending"
    # y con el dueño del esquema tampoco (los disparadores aplican a todos)
    eng = owner_engine()
    with pytest.raises(DBAPIError):
        async with eng.begin() as conn:
            await conn.execute(text(sql), {"b": b["uid"]})
    await eng.dispose()


async def test_la_base_rechaza_cualquier_ajuste_o_reversion_sin_doble_aprobacion(two_admins) -> None:  # type: ignore[no-untyped-def]
    target = await victim()
    with pytest.raises(Exception, match="segundo administrador|solo lo asienta la tesoreria"):
        await execute(
            LedgerRequest(
                user_id=target, type="admin_adjust", idempotency_key="directo-sin-aprobar-1",
                postings=(Posting("issuance", -500), Posting("player_available", 500)), actor_type="admin", actor_id="atacante",
            )
        )  # fmt: skip
    assert (await balances(target))[:3] == (0, 0, 0) and await adjusts() == 0
    # una reversión directa tampoco
    async with get_sessionmaker()() as db:
        await ledger.lock_wallet(db, target)
        from app.modules.wallet.ledger import grant_signup

        await grant_signup(db, target)
        await db.commit()
    tx = await _tx(target, "signup_grant")
    with pytest.raises(Exception, match="segundo administrador|solo lo asienta la tesoreria"):
        async with get_sessionmaker()() as db:
            await ledger.reverse(db, user_id=target, tx_id=tx, idempotency_key="reversa-directa-01", actor_type="admin",
                                 actor_id="atacante", reason="sin aprobacion")  # fmt: skip
            await db.commit()
    assert (await balances(target))[:3] == (10_000, 0, 0)


async def _tx(user: uuid.UUID, kind: str) -> uuid.UUID:
    async with get_sessionmaker()() as db:
        return (  # type: ignore[no-any-return]
            await db.execute(
                text("SELECT id FROM ledger_transactions WHERE stream_id = :u AND type = :t"), {"u": user, "t": kind}
            )
        ).scalar_one()


async def test_una_solicitud_aprobada_no_sirve_para_otro_asiento_ni_otro_importe(two_admins) -> None:  # type: ignore[no-untyped-def]
    """Aunque alguien con acceso a la aplicación fabrique el cierre, el asiento debe coincidir con lo aprobado."""
    a, b = two_admins
    target, other = await victim(), await victim()
    q = (await create(a, target, 500)).json()
    assert await sign(q["id"], a["key"]) == "signed"
    for user, amount in ((target, 900), (other, 500), (target, 500)):  # ni siquiera el importe exacto
        with pytest.raises(Exception, match="aprobado|solicitud|tesoreria|firmas|permission denied"):
            async with get_sessionmaker()() as db:
                await ledger.lock_wallet(db, user)
                res = await ledger.post(
                    db,
                    LedgerRequest(
                        user_id=user, type="admin_adjust", idempotency_key=f"truco-{uuid.uuid4().hex}",
                        postings=(Posting("issuance", -amount), Posting("player_available", amount)),
                        actor_type="admin", actor_id=str(b["uid"]),
                    ),
                )  # fmt: skip
                await db.execute(
                    text("UPDATE admin_requests SET status='executed', decided_by=:b, decided_at=now(), executed_tx_id=:t "
                         "WHERE id=:i"),
                    {"b": b["uid"], "t": res.tx_id, "i": uuid.UUID(q["id"])},
                )  # fmt: skip
                await db.commit()
    assert await adjusts() == 0 and (await balances(target))[:3] == (0, 0, 0) == (await balances(other))[:3]


# ------------------------------------------------------------------------------------------------ repetición y concurrencia
async def test_repetir_la_solicitud_con_la_misma_clave_no_crea_otra(two_admins) -> None:  # type: ignore[no-untyped-def]
    a, _b = two_admins
    target = await victim()
    for attempt in range(
        1, 4
    ):  # la carrera depende de los tiempos: se provoca varias veces (bajo el límite por minuto)
        key = f"req-{uuid.uuid4().hex[:20]}"
        out = await asyncio.gather(*[create(a, target, 300, key) for _ in range(5)])
        assert all(o.status_code == 200 for o in out), [o.text for o in out if o.status_code != 200]
        assert len({o.json()["id"] for o in out}) == 1
        assert await count("SELECT count(*) FROM admin_requests") == attempt
    different = await create(a, target, 301, key)
    assert different.status_code == 409 and different.json()["error"]["code"] == "idempotency_conflict"


async def test_doble_clic_y_dos_aprobadores_a_la_vez_ejecutan_una_sola_vez(two_admins, make_client) -> None:  # type: ignore[no-untyped-def]
    a, b = two_admins
    async with make_client() as c3:
        third = await third_admin(c3)
        target = await victim()
        q = (await create(a, target, 400)).json()
        assert await sign(q["id"], a["key"]) == "signed"
        out = await asyncio.gather(
            *[sign(q["id"], x["key"]) for x in (b, third, b, third, b, third)], return_exceptions=True
        )
        assert [o for o in out if o == "executed"] == ["executed"], out
        assert all(o in ("executed", "already_executed") or "already_decided" in str(o) for o in out), out
        assert await adjusts() == 1 and (await balances(target))[:3] == (400, 0, 0)
        assert await count("SELECT count(*) FROM audit_log WHERE action = 'admin.adjustment_executed'") == 1
        decided = (await view(a, q["id"]))["decided_by"]["id"]
        winner = b if decided == str(b["uid"]) else third
        assert await sign(q["id"], winner["key"]) == "already_executed" and await adjusts() == 1


async def test_aprobar_y_rechazar_a_la_vez_solo_una_decision(two_admins, make_client) -> None:  # type: ignore[no-untyped-def]
    a, b = two_admins
    async with make_client() as c3:
        third = await third_admin(c3)
        target = await victim()
        q = (await create(a, target, 400)).json()
        assert await sign(q["id"], a["key"]) == "signed"
        signed, rejected = await asyncio.gather(
            sign(q["id"], b["key"]), decide(third, q, "reject"), return_exceptions=True
        )
        status = (await view(a, q["id"]))["status"]
        assert status in ("executed", "rejected"), (signed, rejected)
        assert (status == "executed") == (signed == "executed") == (await adjusts() == 1)
        assert (status == "rejected") == (getattr(rejected, "status_code", 0) == 200)


# ------------------------------------------------------------------------------------------------ roles
async def test_perder_el_rol_invalida_la_decision_y_la_solicitud(two_admins) -> None:  # type: ignore[no-untyped-def]
    a, b = two_admins
    target = await victim()
    q = (await create(a, target)).json()
    assert await sign(q["id"], a["key"]) == "signed"
    eng = owner_engine()
    async with eng.begin() as conn:
        await conn.execute(text("DELETE FROM user_roles WHERE user_id = :u AND role = 'admin'"), {"u": a["uid"]})
    with pytest.raises(Exception, match="not_admin"):  # quien solicitó ya no es administrador
        await sign(q["id"], b["key"])
    async with eng.begin() as conn:
        await conn.execute(text("INSERT INTO user_roles (user_id, role) VALUES (:u, 'admin')"), {"u": a["uid"]})
        await conn.execute(text("DELETE FROM user_roles WHERE user_id = :u AND role = 'admin'"), {"u": b["uid"]})
    with pytest.raises(Exception, match="not_admin"):  # quien va a aprobar ya no es administrador
        await sign(q["id"], b["key"])
    assert (await decide(b, q, "reject")).status_code == 403
    await eng.dispose()
    assert await adjusts() == 0


async def test_ninguna_ruta_publica_permite_darse_rol_de_administrador(make_client) -> None:  # type: ignore[no-untyped-def]
    async with make_client() as c:
        p = await player(c)
        r = await c.patch("/api/v1/me", json={"role": "admin", "roles": ["admin"]}, headers=p["csrf"])
        assert r.status_code in (404, 405, 422), r.text
        assert (await c.get("/api/v1/me")).json().get("roles", []) != ["admin"]
        assert (await c.get(f"{A}/adjustments")).status_code == 403


# ------------------------------------------------------------------------------------------------ billetera y fallos
@pytest.mark.parametrize(
    ("body", "code"),
    [
        ({"amount": 0}, "invalid_amount"), ({"amount": 1_000_001}, "invalid_amount"), ({"amount": None}, "invalid_amount"),
        ({"reason": "corto"}, "reason_required"), ({"reason": "          "}, "reason_required"),
        ({"kind": "reversal", "amount": None}, "invalid_request"),
    ],
)  # fmt: skip
async def test_solicitudes_invalidas(two_admins, body: dict, code: str) -> None:  # type: ignore[type-arg, no-untyped-def]
    a, _b = two_admins
    full = {"kind": "adjust", "target_user": str(await victim()), "amount": 100, "reason": REASON, **body}
    r = await a["client"].post(f"{A}/adjustments", json=full, headers=headers(a))
    assert r.status_code == 422 and r.json()["error"]["code"] == code, r.text
    assert await count("SELECT count(*) FROM admin_requests") == 0


async def test_no_se_puede_ajustar_la_propia_cuenta_ni_una_sin_billetera(two_admins) -> None:  # type: ignore[no-untyped-def]
    a, b = two_admins
    assert (await create(a, a["uid"])).status_code in (404, 422)
    assert (await create(a, b["uid"])).status_code == 404  # un administrador no tiene billetera de jugador
    assert (await create(a, uuid.uuid4())).status_code == 404


async def test_quitar_mas_de_lo_disponible_queda_como_fallida_sin_saldo_negativo(two_admins) -> None:  # type: ignore[no-untyped-def]
    a, b = two_admins
    target = await victim()
    q = (await create(a, target, -50)).json()
    with pytest.raises(Exception, match="execution_failed"):
        await approve(a, b, q)
    final = (await a["client"].get(f"{A}/adjustments/{q['id']}")).json()
    assert final["status"] == "failed" and final["failure_reason"] and (await balances(target))[:3] == (0, 0, 0)
    with pytest.raises(Exception, match="already_decided"):
        await sign(q["id"], b["key"])
    assert await adjusts() == 0


async def test_reversion_con_doble_aprobacion_y_sin_repetirla(two_admins) -> None:  # type: ignore[no-untyped-def]
    a, b = two_admins
    target = await victim()
    first = (await create(a, target, 800)).json()
    assert await approve(a, b, first) == "executed"
    tx = (await a["client"].get(f"{A}/users/{target}/wallet")).json()["transactions"][0]
    assert tx["type"] == "admin_adjust" and tx["reversible"] and tx["available"] == 800
    q = (await create(b, target, None, kind="reversal", target_tx=tx["id"])).json()
    assert q["amount"] == -800 and q["status"] == "pending"
    dup = await create(b, target, None, kind="reversal", target_tx=tx["id"])
    assert dup.status_code == 409
    assert await approve(b, a, q) == "executed"  # ahora solicita B y aprueba A
    assert (await view(a, q["id"]))["status"] == "executed"
    assert (await balances(target))[:3] == (0, 0, 0) and await adjusts() == 2
    later = await create(b, target, None, kind="reversal", target_tx=tx["id"])
    assert later.status_code == 409 and later.json()["error"]["code"] == "already_reversed"


async def test_reversion_de_creditos_ya_gastados_falla_sin_deuda(two_admins) -> None:  # type: ignore[no-untyped-def]
    a, b = two_admins
    target = await victim()
    first = (await create(a, target, 600)).json()
    assert await approve(a, b, first) == "executed"
    tx = await _tx(target, "admin_adjust")
    q = (await create(a, target, None, kind="reversal", target_tx=str(tx))).json()
    reservation = uuid.uuid4()  # gasta 500 como en un juego: reserva y liquidación sin premio
    async with unlinked_settlements_allowed():  # el gasto es solo para preparar el caso
        await service.reserve(target, 500, reservation)
        await service.settle(reservation, 0)
    with pytest.raises(Exception, match="execution_failed"):
        await approve(a, b, q)
    assert (await balances(target))[:3] == (100, 0, 0)


async def test_fallo_de_infraestructura_deja_la_solicitud_pendiente_y_reintentable(
    two_admins,
    monkeypatch: pytest.MonkeyPatch,  # type: ignore[no-untyped-def]
) -> None:
    a, b = two_admins
    target = await victim()
    q = (await create(a, target, 250)).json()
    assert await sign(q["id"], a["key"]) == "signed"
    real = ledger.post

    async def broken(db, req):  # type: ignore[no-untyped-def]
        await real(db, req)
        raise RuntimeError("caida de la base a media ejecucion")

    monkeypatch.setattr(ledger, "post", broken)
    with pytest.raises(RuntimeError):
        await sign(q["id"], b["key"])
    assert (await balances(target))[:3] == (0, 0, 0) and await adjusts() == 0
    assert (await a["client"].get(f"{A}/adjustments/{q['id']}")).json()["status"] == "pending"
    monkeypatch.setattr(ledger, "post", real)
    assert await sign(q["id"], b["key"]) == "executed"
    assert (await balances(target))[:3] == (250, 0, 0) and await adjusts() == 1


async def test_la_tesoreria_tambien_impide_la_autoaprobacion(two_admins) -> None:  # type: ignore[no-untyped-def]
    a, _b = two_admins
    target = await victim()
    q = (await create(a, target, 10)).json()
    second_key, _ = await new_key(a["uid"])  # ni con DOS claves propias se convierte en dos personas
    assert await sign(q["id"], a["key"]) == "signed"
    assert await sign(q["id"], second_key) == "signed"  # sigue siendo la misma persona: nada se ejecuta
    v = await view(a, q["id"])
    assert await adjusts() == 0 and v["status"] == "pending" and v["signatures"] == ["request"]
