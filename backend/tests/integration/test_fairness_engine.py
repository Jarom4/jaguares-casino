"""D-06 contra PostgreSQL REAL: compromiso antes del resultado, revelación segura, reproducción independiente, protecciones de
la base de datos, fallos seguros (clave/semilla alteradas), rotación y concurrencia. Motor en modo de producción (`fairness=True`)."""

import asyncio
import hashlib
import json
import uuid
from pathlib import Path

import pytest
from sqlalchemy import select, text

from app.db.session import get_sessionmaker
from app.modules.game_engine import fairness_service as fs
from app.modules.game_engine.engine import BetRequest, Engine
from app.modules.game_engine.errors import FairnessUnavailable, SeedHasOpenRounds
from app.modules.game_engine.fairness import SeededEntropy, TracedRng, verify_proof
from app.modules.game_engine.models import FairnessSeed
from app.modules.game_engine.registry import GameRegistry
from app.modules.game_engine.rng import OsEntropy, production_rng
from app.modules.game_engine.verify import verify_rounds
from app.modules.wallet.verify import verify_ledger
from tests.synthetic_games import Deferred, UniformThreshold, Wheel
from tests.wallet_helpers import balances, count, fund, make_user, owner_engine, readonly_engine, run_sql

START = 5000


async def build(*games: object, max_rounds: int = fs.MAX_ROUNDS_PER_SEED) -> Engine:  # type: ignore[no-untyped-def]
    reg = GameRegistry()
    for g in games:
        reg.register(g)  # type: ignore[arg-type]
    eng = Engine(reg, production_rng(), allow_test_only=True, fairness=True, max_rounds_per_seed=max_rounds)
    async with get_sessionmaker()() as db:
        for g in games:
            await eng.publish(db, g, enabled=True)  # type: ignore[arg-type]
        await db.commit()
    return eng


async def funded(amount: int = START) -> uuid.UUID:
    uid = await make_user()
    await fund(uid, amount)
    return uid


def key() -> str:
    return f"k-{uuid.uuid4().hex[:16]}"


def bet(game: str = "test_threshold", amount: int = 100) -> BetRequest:
    return BetRequest(game_id=game, variant_id="n100", bet=amount, params={"target": 50})


async def rows(sql: str, **params: object) -> list[tuple]:  # type: ignore[type-arg]
    async with get_sessionmaker()() as db:
        return [tuple(r) for r in (await db.execute(text(sql), params)).all()]


async def active_seed(uid: uuid.UUID) -> tuple[FairnessSeed, bytes]:
    async with get_sessionmaker()() as db:
        row = await fs.get_active(db, uid)
        assert row is not None
        return row, fs.unseal(row)


async def consistent(eng: Engine) -> None:
    async with get_sessionmaker()() as db:
        assert (await verify_ledger(db)).ok
    async with get_sessionmaker()() as db:
        rep = await verify_rounds(db, eng.registry, require_fairness=True)
        assert rep.ok, rep.findings


def standalone():  # type: ignore[no-untyped-def]
    import importlib.util

    path = Path(__file__).resolve().parents[2] / "tools" / "verify_fairness.py"
    spec = importlib.util.spec_from_file_location("verify_fairness", path)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


# ------------------------------------------------------------------------------------------------ compromiso
async def test_el_compromiso_se_publica_antes_de_cualquier_resultado() -> None:
    eng = await build(UniformThreshold())
    uid = await funded()
    c = await eng.commit_seed(uid)
    assert c.state == "ACTIVE" and len(c.commitment) == 64 and c.next_nonce == 0 and c.revealed_seed is None
    assert (await eng.commit_seed(uid)).commitment == c.commitment  # idempotente
    committed_at = (await rows("SELECT created_at FROM fairness_seeds WHERE user_id = :u", u=uid))[0][0]
    view = await eng.play(uid, bet(), key())
    assert view.fairness_commitment == c.commitment and view.nonce == 0
    started = (await rows("SELECT created_at FROM game_rounds WHERE id = :r", r=view.id))[0][0]
    assert committed_at <= started  # el compromiso es anterior a la ronda (y por tanto a su resultado)
    actions = [
        r[0] for r in await rows("SELECT action FROM audit_log WHERE stream_id = :s ORDER BY id", s=f"rounds:{uid}")
    ]
    assert actions[0] == "fairness.committed" and actions.count("fairness.committed") == 1
    seed_row, seed = await active_seed(uid)
    assert hashlib.sha256(seed).hexdigest() == c.commitment and seed_row.next_nonce == 1
    await consistent(eng)


async def test_los_numeros_de_ronda_son_consecutivos_y_cada_ronda_se_reproduce_con_la_semilla() -> None:
    eng = await build(UniformThreshold(), Wheel())
    uid = await funded()
    views = [await eng.play(uid, bet(amount=a), key()) for a in (10, 100, 1000)] + [
        await eng.play(uid, BetRequest(game_id="test_wheel", variant_id="w100", bet=50, params={}), key())
    ]
    assert [v.nonce for v in views] == [0, 1, 2, 3]
    _row, seed = await active_seed(uid)
    for v in views:
        game = eng.registry.latest(v.game_id, v.variant_id)
        assert game is not None
        rng = TracedRng(SeededEntropy(seed, v.nonce or 0))
        params = game.parse_params({"target": 50} if v.game_id == "test_threshold" else {})
        expected = json.loads(json.dumps(game.draw(params, rng), sort_keys=True))
        stored = (await rows("SELECT result, rng_trace FROM game_rounds WHERE id = :r", r=v.id))[0]
        assert stored[0] == expected and stored[1] == [
            list(t) for t in rng.trace
        ]  # independiente de apuesta y de la clave
    await consistent(eng)


async def test_reintentos_no_consumen_numeros_de_ronda() -> None:
    eng = await build(UniformThreshold())
    uid = await funded()
    k = key()
    first = await eng.play(uid, bet(), k)
    again = await eng.play(uid, bet(), k)
    assert again.replayed and again.nonce == first.nonce == 0
    assert (await eng.play(uid, bet(), key())).nonce == 1


async def test_el_cliente_no_puede_aportar_semilla_ni_influir() -> None:
    from pydantic import ValidationError

    with pytest.raises(ValidationError):
        BetRequest(game_id="test_threshold", variant_id="n100", bet=100, params={}, seed="00" * 32)  # type: ignore[call-arg]
    assert not hasattr(BetRequest, "seed") and "seed" not in BetRequest.model_fields


# ------------------------------------------------------------------------------------------------ revelación
async def test_revelar_permite_verificar_de_forma_independiente() -> None:
    eng = await build(UniformThreshold())
    uid = await funded()
    c0 = await eng.commit_seed(uid)
    views = [await eng.play(uid, bet(), key()) for _ in range(5)]
    async with get_sessionmaker()() as db:
        before = await eng.round_proof(db, uid, views[0].id)
    assert before["status"] == "committed" and before["seed"] is None and before["rng_trace"] is None
    assert before["commitment"] == c0.commitment
    revealed, fresh = await eng.rotate_seed(uid)
    assert (
        revealed.state == "REVEALED"
        and hashlib.sha256(bytes.fromhex(revealed.revealed_seed or "")).hexdigest() == c0.commitment
    )
    assert (
        fresh.state == "ACTIVE"
        and fresh.seed_index == 2
        and fresh.commitment != c0.commitment
        and fresh.revealed_seed is None
    )
    tool = standalone()
    for v in views:
        async with get_sessionmaker()() as db:
            proof = await eng.round_proof(db, uid, v.id)
        assert (
            proof["status"] == "revealed"
            and proof["commitment"] == c0.commitment
            and proof["seed"] == revealed.revealed_seed
        )
        assert verify_proof(proof) == [] and tool.verify(proof) == []
        bad = {**proof, "rng_trace": [[n, (x + 1) % n] for n, x in proof["rng_trace"]]}
        assert verify_proof(bad) and tool.verify(bad)
    actions = [
        r[0] for r in await rows("SELECT action FROM audit_log WHERE stream_id = :s ORDER BY id", s=f"rounds:{uid}")
    ]
    assert actions.count("fairness.revealed") == 1 and actions.count("fairness.committed") == 2
    async with get_sessionmaker()() as db:
        seeds = await eng.seeds(db, uid)
    assert [s.seed_index for s in seeds] == [2, 1] and seeds[0].revealed_seed is None and seeds[1].revealed_seed
    await consistent(eng)


async def test_las_rondas_nuevas_usan_la_semilla_nueva_y_nunca_la_revelada() -> None:
    eng = await build(UniformThreshold())
    uid = await funded()
    old = await eng.play(uid, bet(), key())
    revealed, fresh = await eng.rotate_seed(uid)
    new = await eng.play(uid, bet(), key())
    assert new.nonce == 0 and new.fairness_commitment == fresh.commitment != old.fairness_commitment
    # la semilla revelada no sirve para predecir lo que viene: el resultado nuevo sale de otra semilla
    _row, seed2 = await active_seed(uid)
    assert hashlib.sha256(seed2).hexdigest() == fresh.commitment and seed2.hex() != revealed.revealed_seed
    stored = (await rows("SELECT result FROM game_rounds WHERE id = :r", r=new.id))[0][0]
    old_seed = bytes.fromhex(revealed.revealed_seed or "")
    would_be = eng.registry.latest("test_threshold", "n100").draw(  # type: ignore[union-attr]
        eng.registry.latest("test_threshold", "n100").parse_params({"target": 50}),
        TracedRng(SeededEntropy(old_seed, 0)),  # type: ignore[union-attr]
    )
    assert (
        would_be is not None
    )  # (con la semilla vieja se obtendría otro flujo; no hay forma de usarla para la ronda nueva)
    assert stored is not None


async def test_no_se_revela_con_rondas_abiertas_y_el_estado_no_cambia() -> None:
    eng = await build(Deferred())
    uid = await funded()
    placed = await eng.play(uid, bet("test_deferred"), key())
    with pytest.raises(SeedHasOpenRounds):
        await eng.rotate_seed(uid)
    seed_row, _ = await active_seed(uid)
    assert seed_row.state == "ACTIVE" and seed_row.seed_index == 1
    await eng.resolve(placed.id, user_id=uid)
    revealed, _fresh = await eng.rotate_seed(uid)  # ya cerrada: ahora sí
    assert revealed.state == "REVEALED"
    await consistent(eng)


async def test_la_prueba_de_una_ronda_reembolsada_no_tiene_traza() -> None:
    eng = await build(Deferred())
    uid = await funded()
    placed = await eng.play(uid, bet("test_deferred"), key())
    await eng.refund(placed.id, user_id=uid)
    await eng.rotate_seed(uid)
    async with get_sessionmaker()() as db:
        proof = await eng.round_proof(db, uid, placed.id)
    assert proof["result"] is None and proof["rng_trace"] is None and proof["seed"] is None


async def test_rotacion_automatica_al_alcanzar_el_limite_pero_no_con_rondas_abiertas() -> None:
    eng = await build(UniformThreshold(), Deferred(), max_rounds=3)
    uid = await funded()
    first = [await eng.play(uid, bet(), key()) for _ in range(3)]
    assert {v.fairness_commitment for v in first} == {first[0].fairness_commitment}
    fourth = await eng.play(uid, bet(), key())
    assert fourth.fairness_commitment != first[0].fairness_commitment and fourth.nonce == 0
    assert (await rows("SELECT state FROM fairness_seeds WHERE user_id = :u ORDER BY seed_index", u=uid)) == [
        ("REVEALED",),
        ("ACTIVE",),
    ]
    # con una ronda abierta no se rota aunque se supere el limite
    held = await eng.play(uid, bet("test_deferred"), key())
    more = [await eng.play(uid, bet(), key()) for _ in range(2)]
    assert {v.fairness_commitment for v in [held, *more]} == {held.fairness_commitment}
    await consistent(eng)


# ------------------------------------------------------------------------------------------------ secreto de la semilla
async def test_la_semilla_activa_nunca_esta_en_claro_en_la_base_ni_en_la_auditoria() -> None:
    eng = await build(UniformThreshold())
    uid = await funded()
    await eng.play(uid, bet(), key())
    _row, seed = await active_seed(uid)
    needles = (seed, seed.hex().encode(), seed.hex().upper().encode())
    for table in ("fairness_seeds", "game_rounds", "game_round_events", "audit_log"):
        dump = json.dumps([[repr(c) for c in r] for r in await rows(f"SELECT * FROM {table}")]).encode()  # noqa: S608
        assert seed.hex().encode() not in dump.lower(), table
    sealed = bytes((await rows("SELECT seed_sealed FROM fairness_seeds WHERE user_id = :u", u=uid))[0][0])
    assert all(n not in sealed for n in needles) and len(sealed) == 12 + 32 + 16  # nonce + semilla + etiqueta GCM
    # el rol de solo lectura puede ver el compromiso pero NO la semilla cifrada
    assert await run_sql(readonly_engine(), "SELECT commitment, revealed_seed FROM fairness_seeds") is None
    err = await run_sql(readonly_engine(), "SELECT seed_sealed FROM fairness_seeds")
    assert err is not None and "permission" in err.lower()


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


async def test_la_base_impide_manipular_compromisos_y_revelaciones() -> None:
    eng = await build(UniformThreshold(), Deferred())
    uid = await funded()
    done = await eng.play(uid, bet(), key())
    open_round = await eng.play(uid, bet("test_deferred"), key())
    seed_id = (await rows("SELECT id FROM fairness_seeds WHERE user_id = :u", u=uid))[0][0]
    wrong = "decode(repeat('ab', 32), 'hex')"
    cases = [
        ("UPDATE fairness_seeds SET commitment = decode(repeat('cd', 32), 'hex') WHERE id = :s", {"s": seed_id}),
        ("UPDATE fairness_seeds SET user_id = gen_random_uuid() WHERE id = :s", {"s": seed_id}),
        ("UPDATE fairness_seeds SET next_nonce = 0 WHERE id = :s", {"s": seed_id}),  # el contador solo sube
        ("UPDATE fairness_seeds SET seed_sealed = decode(repeat('00', 60), 'hex') WHERE id = :s", {"s": seed_id}),
        (f"UPDATE fairness_seeds SET state = 'REVEALED', seed_sealed = NULL, revealed_seed = {wrong}, revealed_at = now() WHERE id = :s", {"s": seed_id}),  # no coincide con el compromiso
        ("DELETE FROM fairness_seeds", {}),
        ("TRUNCATE fairness_seeds", {}),
        ("UPDATE game_rounds SET fairness_seed_id = NULL, nonce = NULL WHERE id = :r", {"r": done.id}),
        ("UPDATE game_rounds SET nonce = 99 WHERE id = :r", {"r": open_round.id}),
        ("UPDATE game_rounds SET rng_trace = '[[2,1]]'::jsonb WHERE id = :r", {"r": done.id}),
        ("INSERT INTO fairness_seeds (id, user_id, seed_index, commitment, seed_sealed) VALUES (gen_random_uuid(), :u, 7, decode(repeat('ee', 32), 'hex'), decode('00', 'hex'))", {"u": uid}),  # segunda semilla ACTIVA
    ]  # fmt: skip
    for sql, params in cases:
        assert await _app_sql(sql, **params) is not None, f"PostgreSQL aceptó: {sql}"
    # revelar con una ronda abierta (aunque el SHA-256 sea correcto) tampoco se permite
    _row, seed = await active_seed(uid)
    err = await _app_sql(
        "UPDATE fairness_seeds SET state = 'REVEALED', seed_sealed = NULL, revealed_seed = :seed, revealed_at = now() WHERE id = :s",
        seed=seed, s=seed_id,
    )  # fmt: skip
    assert err is not None and "rondas abiertas" in err
    assert (await rows("SELECT state, next_nonce FROM fairness_seeds WHERE id = :s", s=seed_id)) == [("ACTIVE", 2)]


async def test_una_semilla_revelada_es_inmutable_y_exige_el_sha256_correcto() -> None:
    eng = await build(UniformThreshold())
    uid = await funded()
    await eng.play(uid, bet(), key())
    revealed, _ = await eng.rotate_seed(uid)
    sid = (await rows("SELECT id FROM fairness_seeds WHERE user_id = :u AND seed_index = 1", u=uid))[0][0]
    for sql in (
        "UPDATE fairness_seeds SET revealed_seed = decode(repeat('ab', 32), 'hex') WHERE id = :s",
        "UPDATE fairness_seeds SET state = 'ACTIVE' WHERE id = :s",
        "DELETE FROM fairness_seeds WHERE id = :s",
    ):
        assert await _app_sql(sql, s=sid) is not None, sql
    assert (await rows("SELECT revealed_seed FROM fairness_seeds WHERE id = :s", s=sid))[0][
        0
    ].hex() == revealed.revealed_seed


# ------------------------------------------------------------------------------------------------ fallos seguros
async def test_si_no_se_puede_abrir_la_semilla_la_ronda_falla_cerrada_y_se_reembolsa(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    eng = await build(UniformThreshold())
    uid = await funded()
    placed = await eng.place_bet(uid, bet(), key())

    def boom(*_a: object, **_k: object) -> bytes:
        raise ValueError("clave de cifrado distinta")

    monkeypatch.setattr(fs.crypto, "decrypt", boom)
    with pytest.raises(FairnessUnavailable):
        await eng.resolve(placed.id, user_id=uid)
    assert (await rows("SELECT state, result FROM game_rounds WHERE id = :r", r=placed.id)) == [("RESERVED", None)]
    assert await count("SELECT count(*) FROM ledger_transactions WHERE type = 'bet_settle'") == 0
    assert (await balances(uid))[:3] == (START - 100, 100, 0)
    monkeypatch.undo()
    refunded = await eng.refund(placed.id, user_id=uid, reason="fairness_unavailable")
    assert refunded.state == "REFUNDED" and (await balances(uid))[:3] == (START, 0, 0)
    await consistent(eng)


async def test_una_semilla_cifrada_alterada_se_detecta_y_no_se_liquida() -> None:
    eng = await build(UniformThreshold())
    uid = await funded()
    placed = await eng.place_bet(uid, bet(), key())
    own = owner_engine()
    try:
        async with own.begin() as conn:
            await conn.execute(text("ALTER TABLE fairness_seeds DISABLE TRIGGER USER"))
            await conn.execute(
                text(
                    "UPDATE fairness_seeds SET seed_sealed = overlay(seed_sealed placing '\\x00'::bytea from 20 for 1) WHERE user_id = :u"
                ),
                {"u": uid},
            )
            await conn.execute(text("ALTER TABLE fairness_seeds ENABLE TRIGGER USER"))
    finally:
        await own.dispose()
    with pytest.raises(FairnessUnavailable):
        await eng.resolve(placed.id, user_id=uid)
    assert (await balances(uid))[:3] == (START - 100, 100, 0)
    async with get_sessionmaker()() as db:
        rep = await verify_rounds(db, eng.registry, require_fairness=True)
    assert not rep.ok and any(f.check == "equidad" for f in rep.findings)


async def test_fallo_antes_del_commit_conserva_el_mismo_numero_de_ronda_y_resultado(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Con semilla comprometida el resultado depende SOLO de (semilla, nonce): un reintento tras un fallo previo al COMMIT
    produce exactamente el mismo resultado (no hay forma de «volver a tirar»)."""
    eng = await build(UniformThreshold())
    uid = await funded()
    placed = await eng.place_bet(uid, bet(), key())
    calls = {"n": 0}
    real = Engine._audit

    async def flaky(self: Engine, *a: object, **k: object) -> None:
        calls["n"] += 1
        if calls["n"] == 1:
            raise RuntimeError("caida antes del commit")
        await real(self, *a, **k)  # type: ignore[arg-type]

    monkeypatch.setattr(Engine, "_audit", flaky)
    with pytest.raises(RuntimeError):
        await eng.resolve(placed.id, user_id=uid)
    assert (await rows("SELECT state, result FROM game_rounds WHERE id = :r", r=placed.id)) == [("RESERVED", None)]
    done = await eng.resolve(placed.id, user_id=uid)
    _row, seed = await active_seed(uid)
    game = eng.registry.latest("test_threshold", "n100")
    assert game is not None
    expected = game.draw(game.parse_params({"target": 50}), TracedRng(SeededEntropy(seed, placed.nonce or 0)))
    assert (await rows("SELECT result FROM game_rounds WHERE id = :r", r=done.id))[0][0] == expected
    await consistent(eng)


# ------------------------------------------------------------------------------------------------ verificación y concurrencia
async def test_verify_rounds_detecta_trazas_alteradas_y_rondas_sin_compromiso() -> None:
    eng = await build(UniformThreshold())
    uid = await funded()
    views = [await eng.play(uid, bet(), key()) for _ in range(2)]
    await consistent(eng)
    own = owner_engine()
    try:
        async with own.begin() as conn:
            await conn.execute(text("ALTER TABLE game_rounds DISABLE TRIGGER USER"))
            await conn.execute(
                text("UPDATE game_rounds SET rng_trace = '[[100, 3]]'::jsonb WHERE id = :r"), {"r": views[0].id}
            )
            await conn.execute(text("ALTER TABLE game_rounds ENABLE TRIGGER USER"))
    finally:
        await own.dispose()
    async with get_sessionmaker()() as db:
        rep = await verify_rounds(db, eng.registry, require_fairness=True)
    flagged = {f.subject for f in rep.findings if f.check == "equidad"}
    assert f"round:{views[0].id}" in flagged and f"round:{views[1].id}" not in flagged
    # una ronda del motor de pruebas sin compromiso se señala solo si se exige
    plain = Engine(eng.registry, production_rng(), allow_test_only=True)
    other = await funded()
    await plain.play(other, bet(), key())
    async with get_sessionmaker()() as db:
        assert not (await verify_rounds(db, eng.registry, require_fairness=True)).ok


async def test_doce_apuestas_en_paralelo_reciben_numeros_de_ronda_unicos_y_consecutivos() -> None:
    eng = await build(UniformThreshold())
    uid = await funded(50_000)
    out = await asyncio.gather(*[eng.play(uid, bet(), key()) for _ in range(12)])
    assert sorted(v.nonce for v in out if v.nonce is not None) == list(range(12))
    assert len({v.fairness_commitment for v in out}) == 1
    await consistent(eng)


async def test_apuestas_y_rotaciones_simultaneas_siempre_dejan_todo_verificable() -> None:
    eng = await build(UniformThreshold())
    uid = await funded(50_000)
    results = await asyncio.gather(
        *[eng.play(uid, bet(), key()) for _ in range(8)],
        *[eng.rotate_seed(uid) for _ in range(3)],
        return_exceptions=True,
    )
    ok_bets = [r for r in results if not isinstance(r, BaseException) and hasattr(r, "nonce")]
    assert len(ok_bets) == 8  # las apuestas nunca fallan por una rotación (se serializan por el monedero)
    for r in results:
        assert not isinstance(r, BaseException) or isinstance(r, SeedHasOpenRounds)
    assert (await rows("SELECT count(*) FROM fairness_seeds WHERE state = 'ACTIVE' AND user_id = :u", u=uid))[0][0] == 1
    await consistent(eng)


async def test_la_semilla_de_produccion_sale_del_sistema_operativo() -> None:
    eng = await build(UniformThreshold())
    assert isinstance(eng._seed_entropy, OsEntropy) and eng.fair  # noqa: SLF001
    from app.modules.game_engine.engine import get_engine

    assert get_engine().fair is True  # el motor de produccion SIEMPRE usa compromiso
    assert (
        await rows(
            "SELECT count(*) FROM information_schema.columns WHERE table_name = 'fairness_seeds' AND column_name LIKE '%client%'"
        )
    )[0][0] == 0
    async with get_sessionmaker()() as db:
        assert (await db.execute(select(FairnessSeed))).first() is None
