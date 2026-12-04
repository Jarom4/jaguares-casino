"""PostgreSQL como ÚLTIMA BARRERA: asientos descuadrados, saldos declarados falsos, gramática por tipo, tope,
negativos, modificación del ledger y del monedero, y aislamiento entre economías. Todo contra la base real."""

import uuid

import pytest

from app.db.session import get_sessionmaker
from tests.wallet_helpers import (
    attempt,
    balances,
    count,
    fund,
    maintenance_engine,
    make_user,
    owner_engine,
    raw_post,
    readonly_engine,
    run_sql,
    tx_count,
)

# R1: pruebas CONTABLES que liquidan reservas sin partida (atajo explícito, ver conftest `unlinked_settlements`).
pytestmark = pytest.mark.usefixtures("unlinked_settlements")

CAP = 1_000_000


# ------------------------------------------------------------------------------------------------ doble entrada
async def test_un_asiento_balanceado_se_acepta_y_deriva_el_saldo() -> None:
    u = await make_user()
    assert await attempt(u, "admin_adjust", [("issuance", -500), ("player_available", 500)]) is None
    assert await balances(u) == (500, 0, 0, 1)
    assert await count("SELECT COALESCE(sum(amount),0) FROM ledger_entries") == 0


async def test_un_asiento_descuadrado_se_rechaza_y_no_deja_nada() -> None:
    u = await make_user()
    err = await attempt(u, "admin_adjust", [("issuance", -500), ("player_available", 400)])
    assert err and "descuadrado" in err
    assert await balances(u) == (0, 0, 0, 0)
    assert await tx_count(u) == 0
    assert await count("SELECT count(*) FROM ledger_entries") == 0
    assert await count("SELECT count(*) FROM audit_log WHERE entity_type = 'ledger_tx'") == 0


async def test_una_transaccion_con_una_sola_entrada_se_rechaza() -> None:
    u = await make_user()
    err = await attempt(u, "admin_adjust", [("player_available", 1)])
    assert err and ("al menos dos" in err)
    assert await balances(u) == (0, 0, 0, 0)


async def test_importe_cero_se_rechaza() -> None:
    u = await make_user()
    err = await attempt(u, "admin_adjust", [("issuance", 0), ("player_available", 0)])
    assert err and "importe_no_cero" in err


# ------------------------------------------------------------------------------------------------ B': declarado = derivado
async def test_saldos_declarados_distintos_de_los_derivados_se_rechazan() -> None:
    u = await make_user()
    err = await attempt(u, "admin_adjust", [("issuance", -500), ("player_available", 500)], declared=(999, 0, 0))
    assert err and "declarados distintos de los derivados" in err
    assert await balances(u) == (0, 0, 0, 0)  # el rollback también deshizo la derivación del monedero


async def test_la_secuencia_declarada_debe_coincidir_con_la_version() -> None:
    u = await make_user()
    err = await attempt(u, "admin_adjust", [("issuance", -5), ("player_available", 5)], seq=7)
    assert err  # el declarado (seq 7) no coincide con la version derivada (1)


async def test_dos_sentencias_de_entradas_en_una_transaccion_se_rechazan() -> None:
    u = await make_user()
    err = await attempt(u, "admin_adjust", [("issuance", -5), ("player_available", 5)], extra_pair=True)
    assert err and "declarados distintos de los derivados" in err
    assert await balances(u) == (0, 0, 0, 0)


async def test_dos_transacciones_de_ledger_en_una_de_postgres_se_rechazan() -> None:
    u = await make_user()
    async with get_sessionmaker()() as db:
        await raw_post(db, u, "admin_adjust", [("issuance", -5), ("player_available", 5)])
        with pytest.raises(Exception, match="uq_ledger_transactions_txid|duplicate"):
            await raw_post(db, u, "admin_adjust", [("issuance", -5), ("player_available", 5)])
            await db.commit()
        await db.rollback()
    assert await balances(u) == (0, 0, 0, 0)


async def test_sin_evento_de_auditoria_el_asiento_no_se_confirma() -> None:
    u = await make_user()
    err = await attempt(u, "admin_adjust", [("issuance", -5), ("player_available", 5)], with_audit=False)
    assert err and "evento de auditoria" in err
    assert await balances(u) == (0, 0, 0, 0)


async def test_dos_eventos_de_auditoria_para_una_transaccion_se_rechazan() -> None:
    from app.modules.audit import service as audit

    u = await make_user()
    async with get_sessionmaker()() as db:
        tx = await raw_post(db, u, "admin_adjust", [("issuance", -5), ("player_available", 5)])
        with pytest.raises(Exception, match="uq_audit_log_ledger_tx|duplicate"):
            await audit.append(
                db, stream_id=f"wallet:{u}", actor_type="system", action="wallet.duplicado",
                entity_type="ledger_tx", entity_id=str(tx), data={},
            )  # fmt: skip
            await db.flush()
        await db.rollback()


async def test_las_entradas_no_se_agregan_a_una_transaccion_historica() -> None:
    u = await make_user()
    await fund(u, 100)
    async with get_sessionmaker()() as db:
        from sqlalchemy import text

        old_tx = (
            await db.execute(text("SELECT id FROM ledger_transactions WHERE stream_id = :u"), {"u": u})
        ).scalar_one()
        acc = (await db.execute(text("SELECT id FROM ledger_accounts WHERE kind = 'issuance'"))).scalar_one()
        with pytest.raises(Exception, match="misma transaccion"):
            await db.execute(
                text("INSERT INTO ledger_entries (tx_id, seq, account_id, amount) VALUES (:t, 50, :a, 1)"),
                {"t": old_tx, "a": acc},
            )
        await db.rollback()
    assert await balances(u) == (100, 0, 0, 1)


# ------------------------------------------------------------------------------------------------ límites de saldo
async def test_el_tope_de_fondos_jugables_lo_impone_la_base() -> None:
    u = await make_user()
    big = [("issuance", -(CAP + 1)), ("player_available", CAP + 1)]
    err = await attempt(u, "admin_adjust", big)  # cabecera con saldos declarados fuera de tope
    assert err and "saldos_declarados" in err
    err = await attempt(u, "admin_adjust", big, declared=(0, 0, 0))  # el declarado engañoso no salva al monedero
    assert err and "tope_fondos_jugables" in err
    await fund(u, CAP)
    assert await balances(u) == (CAP, 0, 0, 1)
    err = await attempt(u, "admin_adjust", [("issuance", -1), ("player_available", 1)], declared=(CAP, 0, 0))
    assert err and "tope_fondos_jugables" in err


async def test_saldos_negativos_los_impone_la_base() -> None:
    u = await make_user()
    neg = [("issuance", 1), ("player_available", -1)]
    err = await attempt(u, "admin_adjust", neg)
    assert err and "saldos_declarados" in err
    err = await attempt(u, "admin_adjust", neg, declared=(0, 0, 0))
    assert err and "disponible_no_negativo" in err
    await fund(u, 10)
    err = await attempt(u, "admin_adjust", [("issuance", 11), ("player_available", -11)], declared=(10, 0, 0))
    assert err and "disponible_no_negativo" in err
    assert await balances(u) == (10, 0, 0, 1)


async def test_el_excedente_no_tiene_tope_pero_tampoco_admite_negativos() -> None:
    u = await make_user()
    err = await attempt(u, "surplus_release", [("player_surplus", -5), ("player_available", 5)])
    assert err  # sin excedente no hay nada que liberar


# ------------------------------------------------------------------------------------------------ cuentas
async def test_no_se_pueden_mover_cuentas_de_otro_jugador() -> None:
    a, b = await make_user(), await make_user()
    async with get_sessionmaker()() as db:
        from sqlalchemy import text

        acc_b = (
            await db.execute(
                text("SELECT id FROM ledger_accounts WHERE user_id = :u AND kind = 'player_available'"), {"u": b}
            )
        ).scalar_one()
    err = await attempt(a, "admin_adjust", [("player_available", 7), (acc_b, -7)])
    assert err  # la transaccion afectaria a dos monederos
    assert await balances(b) == (0, 0, 0, 0)


async def test_las_economias_de_humanos_y_bots_estan_separadas() -> None:
    human = await make_user()
    bot = await make_user(bot="sim")
    err = await attempt(human, "admin_adjust", [("bot_issuance", -5), ("player_available", 5)])
    assert err and "no corresponden al tipo de monedero" in err
    err = await attempt(bot, "admin_adjust", [("issuance", -5), ("player_available", 5)])
    assert err and "no corresponden al tipo de monedero" in err
    assert await attempt(bot, "admin_adjust", [("bot_issuance", -5), ("player_available", 5)]) is None
    assert await balances(bot) == (5, 0, 0, 1)


# ------------------------------------------------------------------------------------------------ gramática por tipo
@pytest.mark.parametrize(
    "tx_type,postings",
    [
        ("signup_grant", [("issuance", -5000), ("player_available", 5000)]),  # importe equivocado
        ("daily_bonus", [("issuance", -2000), ("player_available", 2000)]),
        ("recovery_topup", [("issuance", -1000), ("player_available", 1000)]),
        ("signup_grant", [("house", -10000), ("player_available", 10000)]),  # contrapartida equivocada
        ("bet_place", [("issuance", -10), ("player_reserved", 10)]),  # reserva sin salir de disponible
        ("bet_place", [("player_surplus", -10), ("player_reserved", 10)]),  # el excedente NUNCA se apuesta
        ("admin_adjust", [("issuance", -10), ("player_reserved", 10)]),  # el ajuste no toca lo reservado
        ("admin_adjust", [("house", -10), ("player_available", 10)]),
        ("surplus_release", [("issuance", -10), ("player_available", 10)]),
    ],
)
async def test_la_gramatica_de_cada_tipo_rechaza_asientos_ajenos(tx_type: str, postings: list[tuple[str, int]]) -> None:
    u = await make_user()
    await fund(u, 100)
    res = uuid.uuid4() if tx_type == "bet_place" else None
    err = await attempt(u, tx_type, postings, reservation_id=res)
    assert err and (
        "asiento invalido" in err
        or "no se puede" in err
        or "no existe" in err
        or "no_negativo" in err
        or "saldos_declarados" in err
    ), err
    assert await balances(u) == (100, 0, 0, 1)


async def test_saldo_inicial_unico_por_cuenta() -> None:
    u = await make_user()
    ok = [("issuance", -10000), ("player_available", 10000)]
    assert await attempt(u, "signup_grant", ok, key="signup-uno-0001") is None
    err = await attempt(u, "signup_grant", ok, key="signup-dos-0002")
    assert err and "saldo_inicial" in err
    assert await balances(u) == (10000, 0, 0, 1)


async def test_ciclo_reserva_liquidacion_con_desbordamiento_del_documento_08() -> None:
    """Ejemplo numérico de docs/08 §4: A=900,000 R=100,000 S=0; premio de 300,000 -> A=1,000,000 S=200,000."""
    u = await make_user()
    await fund(u, 900_000)
    await fund(u, 100_000)
    res = uuid.uuid4()
    assert (
        await attempt(
            u, "bet_place", [("player_available", -100_000), ("player_reserved", 100_000)], reservation_id=res
        )
        is None
    )
    assert await balances(u) == (900_000, 100_000, 0, 3)
    # reparto incorrecto: A +50,000 / S +250,000 (A no se llena primero)
    bad = [
        ("player_reserved", -100_000),
        ("house", 100_000),
        ("house", -300_000),
        ("player_available", 50_000),
        ("player_surplus", 250_000),
    ]
    err = await attempt(u, "bet_settle", bad, reservation_id=res)
    assert err and "llenar primero el disponible" in err
    good = [
        ("player_reserved", -100_000),
        ("house", 100_000),
        ("house", -300_000),
        ("player_available", 100_000),
        ("player_surplus", 200_000),
    ]
    assert await attempt(u, "bet_settle", good, reservation_id=res) is None
    assert await balances(u) == (CAP, 0, 200_000, 4)
    # no se puede cerrar dos veces
    err = await attempt(u, "refund", [("player_reserved", -100_000), ("player_available", 100_000)], reservation_id=res)
    assert err and ("reserva_cierra" in err or "no_negativo" in err or "tope" in err or "saldos_declarados" in err)
    # apuesta de 1,000 (máximo de Dados) perdida -> holgura 1,000
    r2 = uuid.uuid4()
    assert (
        await attempt(u, "bet_place", [("player_available", -1_000), ("player_reserved", 1_000)], reservation_id=r2)
        is None
    )
    assert await attempt(u, "bet_settle", [("player_reserved", -1_000), ("house", 1_000)], reservation_id=r2) is None
    assert await balances(u) == (999_000, 0, 200_000, 6)
    # liberación: debe ser exactamente min(S, holgura) = 1,000
    err = await attempt(u, "surplus_release", [("player_surplus", -500), ("player_available", 500)])
    assert err and "min(excedente, holgura)" in err
    assert await attempt(u, "surplus_release", [("player_surplus", -1_000), ("player_available", 1_000)]) is None
    assert await balances(u) == (CAP, 0, 199_000, 7)


async def test_reembolso_exige_el_importe_reservado_y_la_reserva_existente() -> None:
    u = await make_user()
    await fund(u, 1_000)
    res = uuid.uuid4()
    assert (
        await attempt(u, "bet_place", [("player_available", -300), ("player_reserved", 300)], reservation_id=res)
        is None
    )
    err = await attempt(u, "refund", [("player_reserved", -200), ("player_available", 200)], reservation_id=res)
    assert err and "refund" in err
    err = await attempt(
        u, "refund", [("player_reserved", -300), ("player_available", 300)], reservation_id=uuid.uuid4()
    )
    assert err and "no existe en este monedero" in err
    assert (
        await attempt(u, "refund", [("player_reserved", -300), ("player_available", 300)], reservation_id=res) is None
    )
    assert await balances(u) == (1_000, 0, 0, 3)


async def test_una_reserva_no_se_abre_dos_veces() -> None:
    u = await make_user()
    await fund(u, 1_000)
    res = uuid.uuid4()
    assert (
        await attempt(u, "bet_place", [("player_available", -100), ("player_reserved", 100)], reservation_id=res)
        is None
    )
    err = await attempt(u, "bet_place", [("player_available", -100), ("player_reserved", 100)], reservation_id=res)
    assert err and "reserva_abre" in err


async def test_reversion_solo_el_asiento_exactamente_inverso_y_una_vez() -> None:
    u = await make_user()
    await fund(u, 1_000)
    async with get_sessionmaker()() as db:
        from sqlalchemy import text

        orig = (
            await db.execute(text("SELECT id FROM ledger_transactions WHERE stream_id = :u"), {"u": u})
        ).scalar_one()
    err = await attempt(u, "reversal", [("issuance", 400), ("player_available", -400)], reverses_tx_id=orig)
    assert err and "exactamente inverso" in err
    assert (
        await attempt(u, "reversal", [("issuance", 1_000), ("player_available", -1_000)], reverses_tx_id=orig) is None
    )
    assert await balances(u) == (0, 0, 0, 2)
    err = await attempt(u, "reversal", [("issuance", 1_000), ("player_available", -1_000)], reverses_tx_id=orig)
    assert err  # ya revertida (índice único) o saldo insuficiente


async def test_una_apuesta_no_se_revierte_con_reversal() -> None:
    u = await make_user()
    await fund(u, 1_000)
    res = uuid.uuid4()
    await attempt(u, "bet_place", [("player_available", -100), ("player_reserved", 100)], reservation_id=res)
    async with get_sessionmaker()() as db:
        from sqlalchemy import text

        bet = (
            await db.execute(
                text("SELECT id FROM ledger_transactions WHERE type = 'bet_place' AND stream_id = :u"), {"u": u}
            )
        ).scalar_one()
    err = await attempt(u, "reversal", [("player_available", 100), ("player_reserved", -100)], reverses_tx_id=bet)
    assert err and "no se puede revertir" in err


# ------------------------------------------------------------------------------------------------ inmutabilidad y monedero
@pytest.mark.parametrize("table", ["ledger_transactions", "ledger_entries", "ledger_accounts"])
async def test_la_aplicacion_no_puede_modificar_ni_borrar_el_ledger(table: str) -> None:
    u = await make_user()
    await fund(u, 10)
    sets = {
        "ledger_transactions": "type = 'refund'",
        "ledger_entries": "amount = 999",
        "ledger_accounts": "kind = 'house'",
    }
    async with get_sessionmaker()() as db:
        from sqlalchemy import text

        for sql in (f"UPDATE {table} SET {sets[table]}", f"DELETE FROM {table}", f"TRUNCATE {table}"):
            with pytest.raises(Exception, match="permission denied|permiso denegado|inmutables"):
                await db.execute(text(sql))
            await db.rollback()
    assert await balances(u) == (10, 0, 0, 1)


@pytest.mark.parametrize("table", ["ledger_transactions", "ledger_entries", "ledger_accounts"])
async def test_ni_el_dueno_del_esquema_puede_modificar_el_ledger(table: str) -> None:
    u = await make_user()
    await fund(u, 10)
    sets = {
        "ledger_transactions": "type = 'refund'",
        "ledger_entries": "amount = 999",
        "ledger_accounts": "kind = 'house'",
    }
    for sql in (f"UPDATE {table} SET {sets[table]}", f"DELETE FROM {table}", f"TRUNCATE {table}"):
        err = await run_sql(owner_engine(), sql)
        # TRUNCATE puede detenerse antes por las claves foráneas; en cualquier caso NO se ejecuta
        assert err and ("inmutables" in err or (sql.startswith("TRUNCATE") and "foreign key" in err.lower())), (
            sql,
            err,
        )
    assert await balances(u) == (10, 0, 0, 1)


async def test_la_aplicacion_no_puede_tocar_wallets_directamente() -> None:
    u = await make_user()
    await fund(u, 10)
    async with get_sessionmaker()() as db:
        from sqlalchemy import text

        for sql in (
            f"UPDATE wallets SET available = 999999 WHERE user_id = '{u}'",
            f"UPDATE wallets SET version = 99 WHERE user_id = '{u}'",
            f"DELETE FROM wallets WHERE user_id = '{u}'",
            "TRUNCATE wallets",
            f"INSERT INTO wallets (user_id, kind, available) VALUES ('{uuid.uuid4()}', 'player', 5)",
        ):
            with pytest.raises(Exception, match="permission denied|permiso denegado"):
                await db.execute(text(sql))
            await db.rollback()
    assert await balances(u) == (10, 0, 0, 1)


async def test_el_unico_privilegio_de_update_de_la_aplicacion_no_modifica_nada() -> None:
    """vc_app tiene UPDATE(updated_at) solo para poder bloquear la fila; la guardia rechaza cualquier UPDATE real."""
    from sqlalchemy import text

    u = await make_user()
    await fund(u, 10)
    async with get_sessionmaker()() as db:
        with pytest.raises(Exception, match="solo cambia mediante asientos"):
            await db.execute(text("UPDATE wallets SET updated_at = now() WHERE user_id = :u"), {"u": u})
        await db.rollback()
    assert await balances(u) == (10, 0, 0, 1)


async def test_ni_el_dueno_puede_actualizar_wallets_fuera_de_un_asiento() -> None:
    """Valida la guardia con pg_trigger_depth(): el UPDATE directo falla incluso para el dueño del esquema."""
    u = await make_user()
    await fund(u, 10)
    err = await run_sql(owner_engine(), f"UPDATE wallets SET available = 999999 WHERE user_id = '{u}'")
    assert err and "solo cambia mediante asientos" in err
    err = await run_sql(owner_engine(), f"UPDATE wallets SET kind = 'sim_bot' WHERE user_id = '{u}'")
    assert err and "solo cambia mediante asientos" in err
    err = await run_sql(owner_engine(), f"DELETE FROM wallets WHERE user_id = '{u}'")
    assert err and "no admite" in err
    err = await run_sql(owner_engine(), "TRUNCATE wallets")
    assert err and "no admite" in err
    err = await run_sql(
        owner_engine(), f"INSERT INTO wallets (user_id, available) VALUES ('{await make_user(wallet=False)}', 5)"
    )
    assert err and "debe estar vacio" in err
    assert await balances(u) == (10, 0, 0, 1)


# ------------------------------------------------------------------------------------------------ wallet_open
async def test_wallet_open_reglas_de_identidad() -> None:
    from sqlalchemy import text

    human = await make_user(wallet=False)
    sim = await make_user(bot="sim", wallet=False)
    adversary = await make_user(bot="adversary", wallet=False)
    async with get_sessionmaker()() as db:
        assert (await db.execute(text("SELECT public.wallet_open(:u)"), {"u": human})).scalar_one() == "player"
        assert (await db.execute(text("SELECT public.wallet_open(:u)"), {"u": sim})).scalar_one() == "sim_bot"
        assert (
            await db.execute(text("SELECT public.wallet_open(:u)"), {"u": human})
        ).scalar_one() == "player"  # idempotente
        await db.commit()
        with pytest.raises(Exception, match="solo los bots de simulacion"):
            await db.execute(text("SELECT public.wallet_open(:u)"), {"u": adversary})
        await db.rollback()
        with pytest.raises(Exception, match="no existe"):
            await db.execute(text("SELECT public.wallet_open(:u)"), {"u": uuid.uuid4()})
        await db.rollback()
    assert await count("SELECT count(*) FROM ledger_accounts WHERE user_id = :u", u=human) == 3
    assert await count("SELECT count(*) FROM wallets WHERE kind = 'sim_bot'") == 1
    assert await count("SELECT count(*) FROM wallets WHERE user_id = :u", u=adversary) == 0


async def test_otros_roles_no_pueden_abrir_monederos_ni_leer_secretos_ajenos() -> None:
    u = await make_user(wallet=False)
    for eng in (readonly_engine, maintenance_engine):
        err = await run_sql(eng(), f"SELECT public.wallet_open('{u}')")
        assert err and ("permission denied" in err or "permiso denegado" in err)
    assert await count("SELECT count(*) FROM wallets WHERE user_id = :u", u=u) == 0
