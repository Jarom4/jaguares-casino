"""Motor de juegos contra PostgreSQL REAL (H3): flujo completo de apuesta, liquidación, reembolso, idempotencia,
máquina de estados, protecciones de la base de datos, fallos a mitad de operación, recuperación, auditoría y verificación.
Todos los juegos son SINTÉTICOS (tests/synthetic_games.py); la aleatoriedad se controla con fuentes guionizadas SOLO aquí."""

import asyncio
import contextlib
import uuid

import pytest
from sqlalchemy import text

from app.db.session import get_sessionmaker
from app.modules.game_engine import engine as engine_module
from app.modules.game_engine.engine import BetRequest, Engine
from app.modules.game_engine.errors import (
    GameExecutionError,
    GameUnavailable,
    InvalidBet,
    RoundNotFound,
)
from app.modules.game_engine.registry import GameRegistry
from app.modules.game_engine.rng import production_rng
from app.modules.game_engine.verify import verify_rounds
from app.modules.wallet.errors import IdempotencyConflict, InsufficientFunds
from app.modules.wallet.verify import verify_ledger
from tests.synthetic_games import BadPayout, Broken, Deferred, UniformThreshold, Whale, Wheel, scripted_rng
from tests.wallet_helpers import attempt, balances, count, fund, make_user, owner_engine, run_sql

START = 5000


def bet_req(game: str = "test_threshold", variant: str = "n100", bet: int = 100, **params: object) -> BetRequest:
    return BetRequest(
        game_id=game, variant_id=variant, bet=bet, params=params or ({} if game == "test_wheel" else {"target": 50})
    )


async def build(*games: object, rng=None, allow_test_only: bool = True, enabled: bool = True) -> Engine:  # type: ignore[no-untyped-def]
    reg = GameRegistry()
    for g in games:
        reg.register(g)  # type: ignore[arg-type]
    eng = Engine(reg, rng or production_rng(), allow_test_only=allow_test_only)
    async with get_sessionmaker()() as db:
        for g in games:
            await eng.publish(db, g, enabled=enabled)  # type: ignore[arg-type]
        await db.commit()
    return eng


async def funded(amount: int = START) -> uuid.UUID:
    uid = await make_user()
    await fund(uid, amount)
    return uid


def key() -> str:
    return f"k-{uuid.uuid4().hex[:16]}"


async def rounds_of(uid: uuid.UUID) -> int:
    return await count("SELECT count(*) FROM game_rounds WHERE user_id = :u", u=uid)


async def assert_consistent(eng: Engine) -> None:
    async with get_sessionmaker()() as db:
        assert (await verify_ledger(db)).ok
    async with get_sessionmaker()() as db:
        rep = await verify_rounds(db, eng.registry)
        assert rep.ok, rep.findings


# ------------------------------------------------------------------------------------------------ flujo feliz
async def test_ganar_liquida_el_pago_bruto_y_deja_el_ledger_cuadrado() -> None:
    eng = await build(UniformThreshold(), rng=scripted_rng(10))  # 10 < 50 -> gana
    uid = await funded()
    view = await eng.play(uid, bet_req(), key())
    assert (view.state, view.outcome, view.payout, view.net, view.bet) == ("SETTLED", "win", 198, 98, 100)
    avail, reserved, surplus, _ = await balances(uid)
    assert (avail, reserved, surplus) == (START - 100 + 198, 0, 0)
    await assert_consistent(eng)


async def test_perder_no_paga_y_la_apuesta_pasa_a_la_casa() -> None:
    eng = await build(UniformThreshold(), rng=scripted_rng(80))
    uid = await funded()
    view = await eng.play(uid, bet_req(), key())
    assert (view.state, view.outcome, view.payout, view.net) == ("SETTLED", "lose", 0, -100)
    assert (await balances(uid))[:3] == (START - 100, 0, 0)
    await assert_consistent(eng)


async def test_empate_devuelve_exactamente_la_apuesta() -> None:
    eng = await build(Wheel(), rng=scripted_rng(55, width=1))  # ticket 55 -> tramo 'push' (55..74)
    uid = await funded()
    view = await eng.play(uid, BetRequest(game_id="test_wheel", variant_id="w100", bet=200, params={}), key())
    assert (view.outcome, view.payout, view.net) == ("push", 200, 0)
    assert (await balances(uid))[:3] == (START, 0, 0)
    await assert_consistent(eng)


async def test_la_ronda_queda_enlazada_al_ledger_y_a_la_auditoria() -> None:
    eng = await build(UniformThreshold(), rng=scripted_rng(10))
    uid = await funded()
    view = await eng.play(uid, bet_req(), key())
    types = [
        r[0]
        for r in await _rows(
            "SELECT type FROM ledger_transactions WHERE reservation_id = :r ORDER BY stream_seq", r=view.id
        )
    ]
    assert types == ["bet_place", "bet_settle"]
    actions = [
        r[0] for r in await _rows("SELECT action FROM audit_log WHERE entity_id = :e ORDER BY id", e=str(view.id))
    ]
    assert actions == ["game.round_reserved", "game.round_settled"]
    events = [
        r[0] for r in await _rows("SELECT to_state FROM game_round_events WHERE round_id = :r ORDER BY id", r=view.id)
    ]
    assert events == ["CREATED", "VALIDATED", "RESERVED", "RUNNING", "SETTLED"]
    row = (
        await _rows(
            "SELECT result_digest, spec_hash FROM game_rounds r JOIN game_versions v ON v.id = r.game_version_id WHERE r.id = :r",
            r=view.id,
        )
    )[0]
    assert len(bytes(row[0])) == 32 and len(bytes(row[1])) == 32


async def _rows(sql: str, **params: object) -> list[tuple]:  # type: ignore[type-arg]
    async with get_sessionmaker()() as db:
        return [tuple(r) for r in (await db.execute(text(sql), params)).all()]


async def test_no_se_guardan_secretos_del_generador_en_la_ronda() -> None:
    eng = await build(UniformThreshold(), rng=scripted_rng(10))
    uid = await funded()
    view = await eng.play(uid, bet_req(), key())
    dump = repr(await _rows("SELECT * FROM game_rounds WHERE id = :r", r=view.id)) + repr(
        await _rows("SELECT * FROM game_round_events WHERE round_id = :r", r=view.id)
    )
    for forbidden in ("seed", "entropy", "state_bytes", "urandom"):
        assert forbidden not in dump.lower()
    cols = [
        r[0] for r in await _rows("SELECT column_name FROM information_schema.columns WHERE table_name = 'game_rounds'")
    ]
    # D-06 (migracion 0006): solo la REFERENCIA a la semilla comprometida y la traza de extracciones (valores publicos tras revelar);
    # nunca bytes de entropia ni semillas en claro en la ronda.
    assert {c for c in cols if "seed" in c or "secret" in c or "rng" in c} <= {"fairness_seed_id", "rng_trace"}


# ------------------------------------------------------------------------------------------------ idempotencia
async def test_reintento_con_la_misma_clave_no_repite_cobro_ni_resultado() -> None:
    eng = await build(UniformThreshold(), rng=scripted_rng(10, 90))  # el segundo valor NO debe consumirse
    uid = await funded()
    k = key()
    first = await eng.play(uid, bet_req(), k)
    again = await eng.play(uid, bet_req(), k)
    assert again.id == first.id and again.replayed and again.state == "SETTLED" and again.payout == first.payout
    assert await rounds_of(uid) == 1
    assert await count("SELECT count(*) FROM ledger_transactions WHERE type IN ('bet_place','bet_settle')") == 2
    assert (await balances(uid))[:3] == (START - 100 + 198, 0, 0)


async def test_misma_clave_con_otra_apuesta_se_rechaza() -> None:
    eng = await build(UniformThreshold(), rng=scripted_rng(10))
    uid = await funded()
    k = key()
    await eng.play(uid, bet_req(), k)
    with pytest.raises(IdempotencyConflict):
        await eng.play(uid, bet_req(bet=200), k)
    with pytest.raises(IdempotencyConflict):
        await eng.play(uid, bet_req(target=51), k)
    assert await rounds_of(uid) == 1


async def test_la_misma_clave_en_dos_jugadores_son_rondas_distintas() -> None:
    eng = await build(UniformThreshold())
    a, b = await funded(), await funded()
    k = key()
    ra, rb = await eng.play(a, bet_req(), k), await eng.play(b, bet_req(), k)
    assert ra.id != rb.id


async def test_diez_reintentos_simultaneos_producen_una_sola_ronda() -> None:
    eng = await build(UniformThreshold())
    uid = await funded()
    k = key()
    out = await asyncio.gather(*[eng.play(uid, bet_req(), k) for _ in range(10)], return_exceptions=True)
    views = [o for o in out if not isinstance(o, BaseException)]
    assert views and len({v.id for v in views}) == 1 and all(v.state == "SETTLED" for v in views)
    assert await rounds_of(uid) == 1
    assert await count("SELECT count(*) FROM ledger_transactions WHERE type = 'bet_place'") == 1
    assert await count("SELECT count(*) FROM ledger_transactions WHERE type = 'bet_settle'") == 1
    await assert_consistent(eng)


@pytest.mark.parametrize("bad", ["", "corta", "con espacios aqui", "x" * 65, "ñandú-ñandú", "a;b;c;d;e;f"])
async def test_claves_de_idempotencia_invalidas(bad: str) -> None:
    eng = await build(UniformThreshold())
    uid = await funded()
    with pytest.raises(InvalidBet):
        await eng.play(uid, bet_req(), bad)


# ------------------------------------------------------------------------------------------------ validación
async def test_apuestas_fuera_de_limites_parametros_malos_y_juegos_desconocidos() -> None:
    eng = await build(UniformThreshold())
    uid = await funded()
    for bet in (9, 1001):
        with pytest.raises(InvalidBet):
            await eng.play(uid, bet_req(bet=bet), key())
    with pytest.raises(InvalidBet):
        await eng.play(
            uid, BetRequest(game_id="test_threshold", variant_id="n100", bet=100, params={"target": 100}), key()
        )
    with pytest.raises(InvalidBet):
        await eng.play(
            uid, BetRequest(game_id="test_threshold", variant_id="n100", bet=100, params={"target": 5, "x": 1}), key()
        )
    with pytest.raises(GameUnavailable):
        await eng.play(uid, BetRequest(game_id="inexistente", variant_id="n100", bet=100, params={}), key())
    assert await rounds_of(uid) == 0 and (await balances(uid))[:3] == (START, 0, 0)  # nada se cobró ni se creó


async def test_fondos_insuficientes_no_dejan_ronda_ni_asientos() -> None:
    eng = await build(UniformThreshold())
    uid = await funded(50)
    before = await count("SELECT count(*) FROM ledger_transactions")
    with pytest.raises(InsufficientFunds):
        await eng.play(uid, bet_req(bet=100), key())
    assert await rounds_of(uid) == 0
    assert await count("SELECT count(*) FROM ledger_transactions") == before


async def test_el_motor_de_produccion_rechaza_herramientas_de_prueba_y_juegos_desactivados() -> None:
    prod = await build(UniformThreshold(), allow_test_only=False)  # TEST_ONLY y motor sin permiso
    uid = await funded()
    with pytest.raises(GameUnavailable):
        await prod.play(uid, bet_req(), key())
    on = await build(UniformThreshold(), rng=scripted_rng(10))
    async with get_sessionmaker()() as db:
        await on.set_enabled(db, "test_threshold", "n100", False)  # el administrador desactiva la variante
        await db.commit()
    with pytest.raises(GameUnavailable):
        await on.play(uid, bet_req(), key())
    assert await rounds_of(uid) == 0


async def test_cuenta_suspendida_o_sin_billetera_no_puede_apostar() -> None:
    eng = await build(UniformThreshold())
    uid = await funded()
    async with get_sessionmaker()() as db:
        await db.execute(text("UPDATE users SET status = 'suspended' WHERE id = :u"), {"u": uid})
        await db.commit()
    with contextlib.suppress(Exception):
        await eng.play(uid, bet_req(), key())
    assert await rounds_of(uid) == 0
    ghost = await make_user(wallet=False)
    with pytest.raises(Exception):  # noqa: B017,PT011 - billetera inexistente
        await eng.play(ghost, bet_req(), key())
    assert await rounds_of(ghost) == 0


# ------------------------------------------------------------------------------------------------ versionado
async def test_publicar_es_idempotente_y_una_version_publicada_no_cambia() -> None:
    eng = await build(UniformThreshold())
    async with get_sessionmaker()() as db:
        await eng.publish(db, UniformThreshold())  # igual: sin efecto
        await db.commit()
    assert await count("SELECT count(*) FROM game_versions") == 1
    changed = UniformThreshold()
    changed.spec = changed.spec.model_copy(update={"max_bet": 5})
    async with get_sessionmaker()() as db:
        with pytest.raises(Exception, match="otra especificacion|version"):  # noqa: PT012
            await eng.publish(db, changed)
    err = await run_sql(owner_engine(), "UPDATE game_versions SET max_bet = 1")
    assert err is not None  # ni el dueno del esquema puede reescribir una version publicada (disparador)


async def test_una_ronda_antigua_conserva_su_version_y_las_nuevas_usan_otra_tabla_de_pagos() -> None:
    v1, v2 = Wheel(paytable="1.0.0"), Wheel(paytable="1.1.0", big=(6, 1))
    eng = await build(v1, rng=scripted_rng(0, 0))
    uid = await funded()
    old = await eng.play(uid, BetRequest(game_id="test_wheel", variant_id="w100", bet=100, params={}), key())
    assert old.paytable_version == "1.0.0"
    async with get_sessionmaker()() as db:
        eng.registry.register(v2)
        await eng.publish(db, v2, enabled=True)
        await db.commit()
    new = await eng.play(uid, BetRequest(game_id="test_wheel", variant_id="w100", bet=100, params={}), key())
    assert new.paytable_version == "1.1.0"  # lo último publicado
    async with get_sessionmaker()() as db:
        assert (await eng.get_round(db, uid, old.id)).paytable_version == "1.0.0"  # la ronda vieja conserva su version
    await assert_consistent(eng)


# ------------------------------------------------------------------------------------------------ ciclo de vida
async def test_juego_con_pasos_resolver_una_sola_vez() -> None:
    eng = await build(Deferred(), rng=scripted_rng(10, 10))
    uid = await funded()
    placed = await eng.play(uid, bet_req("test_deferred"), key())
    assert placed.state == "RESERVED" and placed.payout is None and placed.result is None  # sin resultado aún
    assert (await balances(uid))[:3] == (START - 100, 100, 0)
    assert (await _rows("SELECT result FROM game_rounds WHERE id = :r", r=placed.id))[0][0] is None
    done = await eng.resolve(placed.id, user_id=uid)
    assert done.state == "SETTLED" and done.payout == 198
    again = await eng.resolve(placed.id, user_id=uid)
    assert again.replayed and again.state == "SETTLED"
    assert await count("SELECT count(*) FROM ledger_transactions WHERE type = 'bet_settle'") == 1
    assert (await balances(uid))[:3] == (START - 100 + 198, 0, 0)
    await assert_consistent(eng)


async def test_reembolso_devuelve_la_apuesta_y_la_ronda_reembolsada_no_se_ejecuta() -> None:
    eng = await build(Deferred(), rng=scripted_rng(10))
    uid = await funded()
    placed = await eng.play(uid, bet_req("test_deferred"), key())
    refunded = await eng.refund(placed.id, user_id=uid)
    assert refunded.state == "REFUNDED" and (await balances(uid))[:3] == (START, 0, 0)
    after = await eng.resolve(placed.id, user_id=uid)  # no se vuelve a ejecutar
    assert after.state == "REFUNDED" and after.replayed and after.payout is None
    twice = await eng.refund(placed.id, user_id=uid)
    assert twice.replayed
    assert await count("SELECT count(*) FROM ledger_transactions WHERE type = 'refund'") == 1
    assert await count("SELECT count(*) FROM ledger_transactions WHERE type = 'bet_settle'") == 0
    await assert_consistent(eng)


async def test_una_ronda_liquidada_no_se_reembolsa_ni_se_liquida_otra_vez() -> None:
    eng = await build(UniformThreshold(), rng=scripted_rng(10))
    uid = await funded()
    view = await eng.play(uid, bet_req(), key())
    assert (await eng.refund(view.id, user_id=uid)).state == "SETTLED"
    assert (await eng.resolve(view.id, user_id=uid)).replayed
    assert (await balances(uid))[:3] == (START - 100 + 198, 0, 0)


async def test_bola_las_rondas_ajenas_se_tratan_como_inexistentes() -> None:
    eng = await build(UniformThreshold(), Deferred())
    a, b = await funded(), await funded()
    view = await eng.play(a, bet_req("test_deferred"), key())
    with pytest.raises(RoundNotFound):
        await eng.resolve(view.id, user_id=b)
    with pytest.raises(RoundNotFound):
        await eng.refund(view.id, user_id=b)
    async with get_sessionmaker()() as db:
        with pytest.raises(RoundNotFound):
            await eng.get_round(db, b, view.id)
        with pytest.raises(RoundNotFound):
            await eng.get_round(db, a, uuid.uuid4())
        assert await eng.history(db, b) == []
        assert [v.id for v in await eng.history(db, a)] == [view.id]


# ------------------------------------------------------------------------------------------------ fallos del juego
@pytest.mark.parametrize("game", [Broken(), BadPayout()])
async def test_un_juego_defectuoso_reembolsa_y_marca_la_ronda_como_fallida(game: UniformThreshold) -> None:
    eng = await build(game)
    uid = await funded()
    with pytest.raises(GameExecutionError):
        await eng.play(uid, bet_req(game.spec.game_id), key())
    assert (await balances(uid))[:3] == (START, 0, 0)  # sin créditos atrapados
    row = (await _rows("SELECT state, failure_reason, result, payout FROM game_rounds WHERE user_id = :u", u=uid))[0]
    assert row[0] == "FAILED" and row[1] == "game_failed" and row[2] is None and row[3] is None
    assert await count("SELECT count(*) FROM ledger_transactions WHERE type = 'refund'") == 1
    await assert_consistent(eng)


async def test_la_ronda_fallida_no_se_puede_reanudar() -> None:
    eng = await build(Broken())
    uid = await funded()
    k = key()
    with pytest.raises(GameExecutionError):
        await eng.play(uid, bet_req("test_broken"), k)
    again = await eng.play(uid, bet_req("test_broken"), k)  # mismo reintento: devuelve el estado final
    assert again.state == "FAILED" and again.replayed
    assert await rounds_of(uid) == 1 and (await balances(uid))[:3] == (START, 0, 0)


async def test_premio_enorme_se_reparte_entre_disponible_y_excedente_sin_perder_creditos() -> None:
    eng = await build(Whale(), rng=scripted_rng(0))
    uid = await funded(900_000)
    view = await eng.play(uid, bet_req("test_whale", bet=1000), key())
    assert view.payout == 5_000_000
    avail, reserved, surplus, _ = await balances(uid)
    assert avail + reserved <= 1_000_000 and reserved == 0
    assert avail + surplus == 900_000 - 1000 + 5_000_000  # nada se crea ni se pierde
    await assert_consistent(eng)


# ------------------------------------------------------------------------------------------------ recuperación
async def test_recuperacion_reembolsa_rondas_abiertas_vencidas_y_es_idempotente() -> None:
    eng = await build(Deferred())
    uid = await funded()
    stuck = await eng.play(uid, bet_req("test_deferred"), key())
    fresh = await eng.play(uid, bet_req("test_deferred"), key())
    await _age(stuck.id, 3600)
    assert await eng.recover_stuck(600) == {"refunded": 1, "failed": 0, "skipped": 0, "resolved": 0}
    assert await eng.recover_stuck(600) == {"refunded": 0, "failed": 0, "skipped": 0, "resolved": 0}
    states = dict(await _rows("SELECT id, state FROM game_rounds"))
    assert states[stuck.id] == "REFUNDED" and states[fresh.id] == "RESERVED"
    assert (await balances(uid))[:3] == (START - 100, 100, 0)
    await assert_consistent(eng)


async def _age(round_id: uuid.UUID, seconds: int) -> None:
    eng = owner_engine()
    try:
        async with eng.begin() as conn:
            await conn.execute(text("ALTER TABLE game_rounds DISABLE TRIGGER USER"))
            await conn.execute(
                text("UPDATE game_rounds SET created_at = created_at - make_interval(secs => :s) WHERE id = :r"),
                {"s": seconds, "r": round_id},
            )
            await conn.execute(text("ALTER TABLE game_rounds ENABLE TRIGGER USER"))
    finally:
        await eng.dispose()


# ------------------------------------------------------------------------------------------------ fallos a mitad de operación
async def test_un_fallo_tras_reservar_deshace_todo_ronda_asiento_y_auditoria(monkeypatch: pytest.MonkeyPatch) -> None:
    eng = await build(UniformThreshold())
    uid = await funded()
    before_audit = await count("SELECT count(*) FROM audit_log")

    async def boom(*a: object, **k: object) -> None:
        raise RuntimeError("caida simulada antes de confirmar")

    monkeypatch.setattr(Engine, "_audit", boom)
    with pytest.raises(RuntimeError):
        await eng.play(uid, bet_req(), key())
    assert await rounds_of(uid) == 0 and (await balances(uid))[:3] == (START, 0, 0)
    assert await count("SELECT count(*) FROM audit_log") == before_audit
    assert await count("SELECT count(*) FROM ledger_transactions WHERE type = 'bet_place'") == 0


async def test_un_fallo_al_liquidar_deja_la_ronda_reservada_y_la_recuperacion_la_reembolsa(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    eng = await build(UniformThreshold(), rng=scripted_rng(10))
    uid = await funded()
    placed = await eng.place_bet(uid, bet_req(), key())
    original = Engine._audit
    calls = {"n": 0}

    async def flaky(self: Engine, *a: object, **k: object) -> None:
        calls["n"] += 1
        raise RuntimeError("caida durante la liquidacion")

    monkeypatch.setattr(Engine, "_audit", flaky)
    with pytest.raises(RuntimeError):
        await eng.resolve(placed.id, user_id=uid)
    monkeypatch.setattr(Engine, "_audit", original)
    row = (await _rows("SELECT state, result, payout FROM game_rounds WHERE id = :r", r=placed.id))[0]
    assert row == ("RESERVED", None, None)  # el resultado NO sobrevive a una liquidación incompleta
    assert await count("SELECT count(*) FROM ledger_transactions WHERE type = 'bet_settle'") == 0
    assert (await balances(uid))[:3] == (START - 100, 100, 0)
    await _age(placed.id, 3600)
    assert (await eng.recover_stuck(600))["refunded"] == 1
    assert (await balances(uid))[:3] == (START, 0, 0)  # nadie puede 'cancelar si pierde': nunca hubo resultado


async def test_si_el_resultado_se_conoce_pero_el_commit_falla_se_reintenta_con_el_mismo_resultado_deseado() -> None:
    """Reintento tras fallo ANTES del commit: el segundo intento genera un resultado nuevo e independiente, porque el
    primero nunca existió (se deshizo con la transacción). Después de commit, el reintento solo repite lo guardado."""
    eng = await build(UniformThreshold(), rng=scripted_rng(10, 99))
    uid = await funded()
    placed = await eng.place_bet(uid, bet_req(), key())
    real = engine_module.ledger.post
    state = {"fail": True}

    async def post(db, req):  # type: ignore[no-untyped-def]
        out = await real(db, req)
        if state["fail"] and req.type == "bet_settle":
            state["fail"] = False
            raise RuntimeError("caida tras postear y antes del commit")
        return out

    engine_module.ledger.post = post  # type: ignore[assignment]
    try:
        with pytest.raises(RuntimeError):
            await eng.resolve(placed.id, user_id=uid)
        assert (await _rows("SELECT state FROM game_rounds WHERE id = :r", r=placed.id))[0][0] == "RESERVED"
        done = await eng.resolve(placed.id, user_id=uid)
    finally:
        engine_module.ledger.post = real  # type: ignore[assignment]
    assert done.state == "SETTLED"
    again = await eng.resolve(placed.id, user_id=uid)  # tras el COMMIT, el resultado queda fijo
    assert again.replayed and again.payout == done.payout and again.result == done.result


# ------------------------------------------------------------------------------------------------ protecciones de PostgreSQL
async def _app_sql(sql: str, **params: object) -> str | None:
    async with get_sessionmaker()() as db:
        try:
            await db.execute(text(sql), params)
            await db.commit()
            return None
        except Exception as exc:  # noqa: BLE001
            await db.rollback()
            return str(exc)


async def test_la_base_impide_saltar_estados_reescribir_resultados_y_borrar() -> None:
    eng = await build(UniformThreshold(), Deferred(), rng=scripted_rng(10))
    uid = await funded()
    settled = await eng.play(uid, bet_req(), key())
    open_round = await eng.play(uid, bet_req("test_deferred"), key())
    cases = [
        ("UPDATE game_rounds SET state = 'SETTLED' WHERE id = :r", open_round.id),  # RESERVED -> SETTLED sin pasar por RUNNING
        ("UPDATE game_rounds SET state = 'CREATED' WHERE id = :r", open_round.id),  # retroceso
        ("UPDATE game_rounds SET payout = 999999 WHERE id = :r", settled.id),  # reescribir pago
        ("UPDATE game_rounds SET state = 'RUNNING' WHERE id = :r", settled.id),  # reabrir una ronda cerrada
        ("UPDATE game_rounds SET bet = 1 WHERE id = :r", open_round.id),  # columnas inmutables
        ("UPDATE game_rounds SET user_id = gen_random_uuid() WHERE id = :r", open_round.id),
        ("UPDATE game_rounds SET params = '{}'::jsonb WHERE id = :r", open_round.id),
        ("DELETE FROM game_rounds WHERE id = :r", settled.id),
        ("TRUNCATE game_rounds", None),
        ("DELETE FROM game_round_events WHERE round_id = :r", settled.id),
        ("UPDATE game_round_events SET to_state = 'FAILED' WHERE round_id = :r", settled.id),
        ("UPDATE game_versions SET max_bet = 1", None),
        ("DELETE FROM game_versions", None),
        ("INSERT INTO game_round_events (round_id, from_state, to_state) VALUES (:r, NULL, 'SETTLED')", settled.id),
    ]  # fmt: skip
    for sql, rid in cases:
        err = await _app_sql(sql, **({"r": rid} if rid is not None else {}))
        assert err is not None, f"PostgreSQL aceptó: {sql}"
    states = dict(await _rows("SELECT id, state FROM game_rounds"))
    assert states == {settled.id: "SETTLED", open_round.id: "RESERVED"}


async def test_el_resultado_se_escribe_una_sola_vez() -> None:
    eng = await build(Deferred(), rng=scripted_rng(10))
    uid = await funded()
    placed = await eng.play(uid, bet_req("test_deferred"), key())
    await eng.resolve(placed.id, user_id=uid)
    err = await _app_sql("UPDATE game_rounds SET result = '{\"n\": 99}'::jsonb WHERE id = :r", r=placed.id)
    assert err is not None


async def test_una_reserva_de_juego_no_se_puede_crear_ni_cerrar_fuera_del_motor() -> None:
    """El enlace ledger<->ronda se exige en ambos sentidos con disparadores diferidos."""
    eng = await build(Deferred())
    uid = await funded()
    placed = await eng.play(uid, bet_req("test_deferred"), key())
    # 1) cerrar la reserva de una ronda abierta por la vía de la billetera (sin pasar por el motor)
    err = await attempt(uid, "refund", [("player_reserved", -100), ("player_available", 100)], reservation_id=placed.id)
    assert err is not None
    # 2) una reserva con un id que no corresponde a ninguna ronda ... es una reserva normal de la billetera: se permite
    #    solo si NO es de juego; aquí comprobamos que liquidar con importe distinto al de la ronda se rechaza
    err2 = await attempt(
        uid,
        "bet_settle",
        [("player_reserved", -100), ("house", -50), ("player_available", 150)],
        reservation_id=placed.id,
    )
    assert err2 is not None
    assert (await balances(uid))[:3] == (START - 100, 100, 0)
    assert (await _rows("SELECT state FROM game_rounds WHERE id = :r", r=placed.id))[0][0] == "RESERVED"


async def test_las_restricciones_de_la_tabla_rechazan_datos_incoherentes() -> None:
    eng = await build(UniformThreshold())
    uid = await funded()
    base = "INSERT INTO game_rounds (id, user_id, game_version_id, game_id, variant_id, rules_version, paytable_version, state, bet, params, idempotency_key, request_fingerprint{x}) SELECT gen_random_uuid(), :u, id, game_id, variant_id, rules_version, paytable_version, {state}, {bet}, '{{}}'::jsonb, :k, decode(repeat('ab',32),'hex'){y} FROM game_versions LIMIT 1"
    bad = [
        base.format(x="", y="", state="'SETTLED'", bet="10"),  # nace ya liquidada
        base.format(x="", y="", state="'CREATED'", bet="0"),  # apuesta no positiva
        base.format(x="", y="", state="'NOPE'", bet="10"),  # estado inexistente
        base.format(x=", payout", y=", 5", state="'CREATED'", bet="10"),  # nace con pago
    ]
    for sql in bad:
        assert await _app_sql(sql, u=uid, k=key()) is not None, sql
    assert await rounds_of(uid) == 0
    assert eng  # (motor construido para publicar la versión)


# ------------------------------------------------------------------------------------------------ concurrencia
async def test_apuestas_simultaneas_con_fondos_limitados_nunca_sobregiran() -> None:
    eng = await build(UniformThreshold())
    uid = await funded(1000)
    out = await asyncio.gather(
        *[eng.place_bet(uid, bet_req(bet=100), key()) for _ in range(16)], return_exceptions=True
    )
    ok = [o for o in out if not isinstance(o, BaseException)]
    failed = [o for o in out if isinstance(o, BaseException)]
    assert len(ok) == 10 and all(isinstance(f, InsufficientFunds) for f in failed), out
    assert (await balances(uid))[:3] == (0, 1000, 0)
    await asyncio.gather(*[eng.resolve(v.id, user_id=uid) for v in ok])
    avail, reserved, surplus, _ = await balances(uid)
    assert reserved == 0 and avail + surplus >= 0
    await assert_consistent(eng)


async def test_resolver_la_misma_ronda_en_paralelo_liquida_una_sola_vez() -> None:
    eng = await build(Deferred())
    uid = await funded()
    placed = await eng.play(uid, bet_req("test_deferred"), key())
    out = await asyncio.gather(*[eng.resolve(placed.id, user_id=uid) for _ in range(8)], return_exceptions=True)
    assert all(not isinstance(o, BaseException) for o in out), out
    assert len({(o.state, o.payout) for o in out}) == 1  # type: ignore[union-attr]
    assert await count("SELECT count(*) FROM ledger_transactions WHERE type = 'bet_settle'") == 1
    await assert_consistent(eng)


async def test_resolver_y_reembolsar_a_la_vez_deja_exactamente_un_final() -> None:
    eng = await build(Deferred())
    uid = await funded()
    placed = await eng.play(uid, bet_req("test_deferred"), key())
    out = await asyncio.gather(
        *[eng.resolve(placed.id, user_id=uid) for _ in range(4)], *[eng.refund(placed.id, user_id=uid) for _ in range(4)],
        return_exceptions=True,
    )  # fmt: skip
    assert all(not isinstance(o, BaseException) for o in out), out
    finals = {o.state for o in out}  # type: ignore[union-attr]
    assert len(finals) == 1 and finals <= {"SETTLED", "REFUNDED"}
    n_settle = await count("SELECT count(*) FROM ledger_transactions WHERE type = 'bet_settle'")
    n_refund = await count("SELECT count(*) FROM ledger_transactions WHERE type = 'refund'")
    assert n_settle + n_refund == 1  # nunca ambos
    assert (await balances(uid))[1] == 0
    await assert_consistent(eng)


# ------------------------------------------------------------------------------------------------ verificación
async def test_verificar_rondas_detecta_manipulaciones_hechas_por_el_dueno_del_esquema() -> None:
    eng = await build(UniformThreshold(), rng=scripted_rng(10, 10, 10))
    uid = await funded()
    views = [await eng.play(uid, bet_req(), key()) for _ in range(3)]
    await assert_consistent(eng)
    own = owner_engine()
    try:
        async with own.begin() as conn:
            await conn.execute(text("ALTER TABLE game_rounds DISABLE TRIGGER USER"))
            await conn.execute(
                text("UPDATE game_rounds SET payout = payout + 1, net = net + 1 WHERE id = :r"), {"r": views[0].id}
            )
            await conn.execute(
                text("UPDATE game_rounds SET result = '{\"n\": 77}'::jsonb WHERE id = :r"), {"r": views[1].id}
            )
            await conn.execute(text("ALTER TABLE game_rounds ENABLE TRIGGER USER"))
    finally:
        await own.dispose()
    async with get_sessionmaker()() as db:
        rep = await verify_rounds(db, eng.registry)
    assert not rep.ok
    flagged = {f.subject for f in rep.findings}
    assert (
        f"round:{views[0].id}" in flagged
        and f"round:{views[1].id}" in flagged
        and f"round:{views[2].id}" not in flagged
    )


async def test_verificar_rondas_senala_rondas_abiertas_vencidas() -> None:
    eng = await build(Deferred())
    uid = await funded()
    placed = await eng.play(uid, bet_req("test_deferred"), key())
    async with get_sessionmaker()() as db:
        assert (await verify_rounds(db, eng.registry, stale_after_seconds=600)).ok
    await _age(placed.id, 7200)
    async with get_sessionmaker()() as db:
        rep = await verify_rounds(db, eng.registry, stale_after_seconds=600)
    assert not rep.ok and any(
        f.check == "stale" or "vencid" in f.detail.lower() or "abierta" in f.detail.lower() for f in rep.findings
    )


async def test_historial_con_paginacion_por_cursor() -> None:
    eng = await build(UniformThreshold())
    uid = await funded()
    ids = [(await eng.play(uid, bet_req(), key())).id for _ in range(5)]
    async with get_sessionmaker()() as db:
        page1 = await eng.history(db, uid, limit=2)
        assert [v.id for v in page1] == ids[::-1][:2]
        cursor = (page1[-1].created_at, page1[-1].id)
        page2 = await eng.history(db, uid, before=cursor, limit=10)
        assert [v.id for v in page2] == ids[::-1][2:]
        assert len(await eng.history(db, uid, limit=1000)) == 5  # el límite se acota
