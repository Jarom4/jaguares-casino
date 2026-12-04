"""Reconstrucción y verificación del ledger: modelo contra la base de datos, detección de manipulaciones hechas por el
dueño del esquema, vínculo 1:1 con la auditoría, índice de auditoría y la herramienta `verify-ledger`."""

import json
import random
import uuid

import pytest
from sqlalchemy import text

from app import cli
from app.db.session import get_sessionmaker
from app.modules.audit import service as audit
from app.modules.wallet.ledger import LedgerRequest, Posting, execute
from app.modules.wallet.verify import verify_ledger
from tests.wallet_helpers import balances, count, fund, make_user, owner_engine, run_sql, triggers_off

# R1: pruebas CONTABLES que liquidan reservas sin partida (atajo explícito, ver conftest `unlinked_settlements`).
pytestmark = pytest.mark.usefixtures("unlinked_settlements")

CAP = 1_000_000


# ------------------------------------------------------------------------------------------------ reconstrucción
async def _sum_by_kind(user: uuid.UUID) -> tuple[int, int, int]:
    async with get_sessionmaker()() as db:
        rows = (
            await db.execute(
                text(
                    "SELECT a.kind, COALESCE(sum(e.amount),0) FROM ledger_accounts a LEFT JOIN ledger_entries e "
                    "ON e.account_id = a.id WHERE a.user_id = :u GROUP BY a.kind"
                ),
                {"u": user},
            )
        ).all()
    d = dict(rows)
    return d["player_available"], d["player_reserved"], d["player_surplus"]


async def test_modelo_aleatorio_contra_la_base_de_datos_y_reconstruccion_desde_el_ledger() -> None:
    """60 operaciones válidas por jugador (semilla fija) comparadas paso a paso con un modelo puro en Python."""
    rng = random.Random(20261124)
    users = [await make_user() for _ in range(3)]
    for u in users:
        A = R = S = 0
        open_res: dict[uuid.UUID, int] = {}
        for step in range(60):
            kind = rng.choice(["fund", "debit", "place", "settle", "refund", "release"])
            key = f"modelo-{u.hex[:8]}-{step:03d}"
            if kind == "fund":
                x = rng.choice([1_000, 50_000, 300_000, 900_000])
                if A + R + x > CAP:
                    continue
                await execute(
                    LedgerRequest(
                        u, "admin_adjust", key, (Posting("issuance", -x), Posting("player_available", x)), "admin"
                    )
                )
                A += x
            elif kind == "debit":
                if A < 10:
                    continue
                x = rng.randint(1, min(A, 5_000))
                await execute(
                    LedgerRequest(
                        u, "admin_adjust", key, (Posting("issuance", x), Posting("player_available", -x)), "admin"
                    )
                )
                A -= x
            elif kind == "place":
                if A < 10:
                    continue
                x = rng.randint(10, min(A, 200_000))
                res = uuid.uuid4()
                await execute(
                    LedgerRequest(
                        u,
                        "bet_place",
                        key,
                        (Posting("player_available", -x), Posting("player_reserved", x)),
                        "system",
                        reservation_id=res,
                    )
                )
                A, R = A - x, R + x
                open_res[res] = x
            elif kind == "settle" and open_res:
                res, x = rng.choice(list(open_res.items()))
                p = rng.choice([0, x // 2, x * 2, x * 5, 400_000])
                hol = CAP - (A + R - x)
                a_a = min(p, hol)
                a_s = p - a_a
                posts = [Posting("player_reserved", -x), Posting("house", x)]
                if p:
                    posts.append(Posting("house", -p))
                if a_a:
                    posts.append(Posting("player_available", a_a))
                if a_s:
                    posts.append(Posting("player_surplus", a_s))
                await execute(LedgerRequest(u, "bet_settle", key, tuple(posts), "system", reservation_id=res))
                A, R, S = A + a_a, R - x, S + a_s
                del open_res[res]
            elif kind == "refund" and open_res:
                res, x = rng.choice(list(open_res.items()))
                await execute(
                    LedgerRequest(
                        u,
                        "refund",
                        key,
                        (Posting("player_reserved", -x), Posting("player_available", x)),
                        "system",
                        reservation_id=res,
                    )
                )
                A, R = A + x, R - x
                del open_res[res]
            elif kind == "release":
                x = min(S, CAP - (A + R))
                if x <= 0:
                    continue
                await execute(
                    LedgerRequest(
                        u,
                        "surplus_release",
                        key,
                        (Posting("player_surplus", -x), Posting("player_available", x)),
                        "player",
                    )
                )
                A, S = A + x, S - x
            else:
                continue
            got = await balances(u)
            assert got[:3] == (A, R, S), (step, kind, got, (A, R, S))
            assert A + R <= CAP and min(A, R, S) >= 0
        assert await _sum_by_kind(u) == (A, R, S)  # el saldo se RECONSTRUYE desde las entradas
    async with get_sessionmaker()() as db:
        report = await verify_ledger(db)
        assert report.ok, report.findings
        assert report.transactions > 50
        assert all(r.ok for r in await audit.verify_all(db))


# ------------------------------------------------------------------------------------------------ manipulaciones
async def _tamper(tables: list[str], sqls: list[str]) -> None:
    eng = owner_engine()
    try:
        async with eng.begin() as conn, triggers_off(conn, *tables):
            for s in sqls:
                await conn.execute(text(s))
    finally:
        await eng.dispose()


async def _checks() -> set[str]:
    async with get_sessionmaker()() as db:
        report = await verify_ledger(db)
    return {f.check for f in report.findings}


@pytest.mark.parametrize(
    "tables,sql,expected",
    [
        (["wallets"], "UPDATE wallets SET available = available + 5", {"monedero_vs_ledger"}),
        (["wallets"], "UPDATE wallets SET version = version + 1", {"version"}),
        (
            ["ledger_entries"],
            "UPDATE ledger_entries SET amount = amount + 1 WHERE seq = 2",
            {"cadena", "doble_entrada", "saldo_declarado"},
        ),
        (
            ["ledger_entries"],
            "DELETE FROM ledger_entries WHERE seq = 2",
            {"cadena", "doble_entrada", "saldo_declarado"},
        ),
        (
            ["ledger_transactions"],
            "UPDATE ledger_transactions SET after_available = after_available + 1 WHERE stream_seq = 2",
            {"cadena", "saldo_declarado"},
        ),
        (["ledger_transactions"], "UPDATE ledger_transactions SET hash = prev_hash WHERE stream_seq = 2", {"cadena"}),
        (["ledger_transactions"], "UPDATE ledger_transactions SET actor_id = 'otro' WHERE stream_seq = 1", {"cadena"}),
        (
            ["audit_log"],
            "DELETE FROM audit_log WHERE entity_type = 'ledger_tx' AND entity_id IN (SELECT id::text FROM ledger_transactions WHERE stream_seq = 2)",
            {"auditoria"},
        ),
    ],
)
async def test_el_verificador_detecta_cada_manipulacion_del_duenio(
    tables: list[str], sql: str, expected: set[str]
) -> None:
    u = await make_user()
    await fund(u, 100)
    await fund(u, 50)
    assert await _checks() == set()  # estado sano
    await _tamper(tables, [sql])
    found = await _checks()
    assert expected & found, (expected, found)
    assert found, "la manipulación debe producir hallazgos"


async def test_un_evento_de_auditoria_huerfano_se_detecta() -> None:
    u = await make_user()
    await fund(u, 100)
    async with get_sessionmaker()() as db:
        await audit.append(
            db,
            stream_id=f"wallet:{u}",
            actor_type="system",
            action="wallet.falso",
            entity_type="ledger_tx",
            entity_id=str(uuid.uuid4()),
            data={},
        )
        await db.commit()
    assert "auditoria" in await _checks()


async def test_cadena_de_auditoria_de_h1_intacta_tras_operar_con_el_ledger() -> None:
    u = await make_user()
    for amount in (10, 20, 30):
        await fund(u, amount)
    async with get_sessionmaker()() as db:
        assert all(r.ok for r in await audit.verify_all(db))
        await audit.create_checkpoint(db)
        await db.commit()
        ok, reason = await audit.verify_checkpoints(db)
        assert ok, reason


# ------------------------------------------------------------------------------------------------ índice parcial de auditoría
async def test_el_indice_parcial_de_auditoria_aporta_una_mejora_demostrable() -> None:
    u = await make_user()
    await fund(u, 100)
    tx = await _scalar("SELECT id::text FROM ledger_transactions WHERE stream_id = :u", u=u)
    async with get_sessionmaker()() as db:
        await db.execute(
            text(
                "INSERT INTO audit_log (stream_id, stream_seq, actor_type, action, entity_type, entity_id, prev_hash, hash) "
                "SELECT 'relleno', g, 'system', 'relleno', 'user', g::text, '\\x00'::bytea, '\\x00'::bytea FROM generate_series(1, 40000) g"
            )
        )
        await db.commit()
    plan_sql = "EXPLAIN (FORMAT JSON) SELECT 1 FROM audit_log WHERE entity_type = 'ledger_tx' AND entity_id = :id"
    eng = owner_engine()
    try:
        async with eng.begin() as conn:
            await conn.execute(text("ANALYZE audit_log"))
            with_idx = (await conn.execute(text(plan_sql), {"id": tx})).scalar_one()
        async with eng.connect() as conn:
            trans = await conn.begin()
            await conn.execute(text("DROP INDEX uq_audit_log_ledger_tx"))
            without_idx = (await conn.execute(text(plan_sql), {"id": tx})).scalar_one()
            await trans.rollback()  # el DDL es transaccional: el índice vuelve a existir
    finally:
        await eng.dispose()
    p1 = (with_idx if isinstance(with_idx, list) else json.loads(with_idx))[0]["Plan"]
    p0 = (without_idx if isinstance(without_idx, list) else json.loads(without_idx))[0]["Plan"]
    print(
        f"COSTE_PLAN con_indice={p1['Total Cost']} ({p1['Node Type']}) sin_indice={p0['Total Cost']} ({p0['Node Type']})"
    )
    assert "Index" in p1["Node Type"] and p1.get("Index Name") == "uq_audit_log_ledger_tx"
    assert p0["Node Type"] == "Seq Scan"
    assert p1["Total Cost"] * 20 < p0["Total Cost"], (p1["Total Cost"], p0["Total Cost"])
    # no altera los registros existentes: la inmutabilidad de H1 sigue vigente
    err = await run_sql(owner_engine(), "UPDATE audit_log SET action = 'x'")
    assert err and (
        "inmutable" in err or "append-only" in err.lower() or "no se puede" in err.lower() or "audit" in err.lower()
    )
    assert await count("SELECT count(*) FROM pg_indexes WHERE indexname = 'uq_audit_log_ledger_tx'") == 1


async def _scalar(sql: str, **params):  # type: ignore[no-untyped-def]
    async with get_sessionmaker()() as db:
        return (await db.execute(text(sql), params)).scalar_one()


# ------------------------------------------------------------------------------------------------ herramienta de línea de comandos
async def test_verify_ledger_cli_ok_y_con_hallazgos(capsys: pytest.CaptureFixture[str]) -> None:
    u = await make_user()
    await fund(u, 100)
    assert await cli.verify_ledger_cmd() == 0
    assert "Ledger: OK" in capsys.readouterr().out
    await _tamper(["wallets"], ["UPDATE wallets SET available = available + 1"])
    assert await cli.verify_ledger_cmd() == 1
    out = capsys.readouterr().out
    assert "monedero_vs_ledger" in out and "hallazgo" in out


async def test_las_dos_economias_conservan_cada_una_su_identidad() -> None:
    human, bot = await make_user(), await make_user(bot="sim")
    await fund(human, 500)
    await execute(
        LedgerRequest(
            bot,
            "admin_adjust",
            "bot-fondos-0001",
            (Posting("issuance", -300), Posting("player_available", 300)),
            "admin",
        )
    )
    async with get_sessionmaker()() as db:
        report = await verify_ledger(db)
        assert report.ok, report.findings
    assert await balances(human) == (500, 0, 0, 1) and await balances(bot) == (300, 0, 0, 1)
