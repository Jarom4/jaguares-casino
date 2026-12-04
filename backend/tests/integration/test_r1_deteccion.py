"""R1 · Los VERIFICADORES detectan las alteraciones. Aquí el atacante es más fuerte que la aplicación: el dueño del
esquema, que puede APAGAR las protecciones para alterar datos. La base no puede impedirlo; los verificadores y las anclas
sí deben notarlo. Todo con las protecciones como en producción y solo en la base de PRUEBAS."""

import contextlib
import json
import uuid
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

import pytest
import pytest_asyncio
from sqlalchemy import text

from app import cli, treasury
from app.db.session import get_sessionmaker
from app.modules.audit import service as audit
from app.modules.game_engine.engine import BetRequest, get_engine
from app.modules.game_engine.registry import get_registry
from app.modules.game_engine.verify import verify_rounds
from app.modules.games.builtin import register_builtin_games
from app.modules.games.dice.game import DiceGame
from app.modules.integrity import anchors, checks, signatures
from app.modules.wallet import hashing, ledger, service
from app.modules.wallet.ledger import LedgerRequest, Posting, grant_signup
from app.modules.wallet.verify import verify_ledger
from tests.treasury_helpers import new_key, sessions_as, sign
from tests.wallet_helpers import balances, count, make_user, owner_engine, production_guards


@pytest_asyncio.fixture(autouse=True)
async def _como_en_produccion() -> AsyncIterator[None]:
    async with production_guards():
        yield


async def owner(*statements: str, **params: Any) -> None:
    engine = owner_engine()
    try:
        async with engine.begin() as conn:
            for statement in statements:
                await conn.execute(text(statement), params)
    finally:
        await engine.dispose()


@contextlib.asynccontextmanager
async def trigger_off(table: str, *names: str) -> AsyncIterator[None]:
    await owner(*[f"ALTER TABLE {table} DISABLE TRIGGER {n}" for n in names])
    try:
        yield
    finally:
        await owner(*[f"ALTER TABLE {table} ENABLE TRIGGER {n}" for n in names])


async def player() -> uuid.UUID:
    user = await make_user()
    async with get_sessionmaker()() as db:
        await grant_signup(db, user)
        await db.commit()
    return user


async def ledger_findings() -> set[str]:
    async with get_sessionmaker()() as db:
        return {f.check for f in (await verify_ledger(db)).findings}


async def round_findings() -> set[str]:
    async with get_sessionmaker()() as db:
        return {f.check for f in (await verify_rounds(db, get_registry(), stale_after_seconds=10**9)).findings}


async def guard_findings() -> list[tuple[str, str]]:
    found: list[tuple[str, str]] = []
    async with get_sessionmaker()() as db:
        await checks.check_guards(db, lambda check, subject, _detail: found.append((check, subject)))
    return found


async def dice(user: uuid.UUID, bet: int = 100, params: dict[str, Any] | None = None) -> Any:
    request = BetRequest(
        game_id="dados", variant_id="suma_2d6", bet=bet, params=params or {"mode": "exact", "value": 2}
    )
    return await get_engine().play(user, request, f"r1-{uuid.uuid4().hex}")


@pytest_asyncio.fixture
async def real_games() -> None:
    engine = get_engine()
    async with get_sessionmaker()() as db:
        await engine.publish(db, DiceGame(), enabled=True)
        await db.commit()


@pytest_asyncio.fixture
async def admins() -> tuple[dict[str, Any], dict[str, Any]]:
    out = []
    for _ in range(2):
        uid = await make_user(admin=True, wallet=False)
        key, key_id = await new_key(uid)
        out.append({"uid": uid, "key": key, "key_id": key_id})
    return out[0], out[1]


async def request_adjust(requester: uuid.UUID, target: uuid.UUID, amount: int = 500) -> uuid.UUID:
    from app.modules.admin_ops.service import AdminRequests

    rid, _ = await AdminRequests().create(
        requester=requester, kind="adjust", target_user=target, amount=amount, target_tx=None,
        reason="ajuste legitimo de una prueba de integridad", request_key=f"r1-{uuid.uuid4().hex[:24]}",
    )  # fmt: skip
    return rid


async def executed_adjust(admins: tuple[dict[str, Any], dict[str, Any]]) -> tuple[uuid.UUID, uuid.UUID]:
    a, b = admins
    target = await player()
    rid = await request_adjust(a["uid"], target)
    assert await sign(rid, a["key"]) == "signed" and await sign(rid, b["key"]) == "executed"
    return target, rid


# ------------------------------------------------------------------------------------------------ estado sano
async def test_un_ajuste_firmado_por_dos_personas_verifica_y_lo_dice(admins) -> None:  # type: ignore[no-untyped-def]
    target, _rid = await executed_adjust(admins)
    assert (await balances(target))[:3] == (10_500, 0, 0)
    async with get_sessionmaker()() as db:
        report = await verify_ledger(db)
    assert report.ok and report.legacy_admin == 0, report.findings
    assert await guard_findings() == []


# ------------------------------------------------------------------------------------------------ premios
async def test_se_detecta_un_premio_sin_partida_metido_con_la_proteccion_apagada() -> None:
    victim = await player()
    reservation = uuid.uuid4()
    await service.reserve(victim, 1, reservation)
    assert await ledger_findings() == set()
    async with trigger_off("ledger_transactions", "ledger_settlement_requires_game"):
        await service.settle(reservation, 50_000_000)
    assert "premio_sin_partida" in await ledger_findings()
    assert ("proteccion", "ledger_transactions.ledger_settlement_requires_game") not in await guard_findings()


async def test_el_motor_no_puede_pagar_por_encima_del_tope_y_si_se_fuerza_se_detecta(real_games, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    user = await player()
    monkeypatch.setattr(DiceGame, "payout", lambda self, bet, params, evaluation: bet * 1_000)  # código comprometido
    with pytest.raises(Exception, match="tope"):
        await dice(user)
    assert await count("SELECT count(*) FROM ledger_transactions WHERE type = 'bet_settle'") == 0
    async with trigger_off("game_rounds", "game_rounds_limits"):
        await dice(user)
    monkeypatch.undo()
    assert "tope_de_pago" in await ledger_findings()
    assert "recalculo" in await round_findings()


async def test_riesgo_residual_un_pago_falso_dentro_del_tope_no_lo_impide_la_base_pero_se_detecta(
    real_games, monkeypatch
) -> None:  # type: ignore[no-untyped-def]
    """Un backend comprometido escribe el pago de sus partidas: la base solo puede acotarlo. `verify-rounds`, que
    repite el juego, SÍ lo detecta (ejecutado con el código bueno)."""
    user = await player()
    monkeypatch.setattr(DiceGame, "payout", lambda self, bet, params, evaluation: bet * 30)  # paga aunque se pierda
    for _ in range(6):  # exacto a 2: casi siempre se pierde
        await dice(user)
    monkeypatch.undo()
    assert await ledger_findings() == set()  # contablemente es coherente y está dentro del tope
    assert {"recalculo"} <= await round_findings()


@pytest.mark.parametrize(
    "bad",
    [
        "INSERT INTO game_payout_limits VALUES ('inventado', 1, 1, 1)",
        "UPDATE game_payout_limits SET max_return_x100 = 999999999 WHERE game_id = 'dados'",
    ],
)
async def test_la_aplicacion_no_toca_los_topes(bad: str) -> None:
    async with get_sessionmaker()() as db:
        with pytest.raises(Exception, match="permission denied"):
            await db.execute(text(bad))


def test_los_topes_de_referencia_son_los_que_dan_las_tablas_de_cada_juego() -> None:
    """El tope no cambia ningún pago: es el máximo que el propio juego puede pagar."""
    from app.modules.game_engine.registry import GameRegistry
    from app.modules.games.casino_holdem import game as holdem
    from app.modules.games.crash import game as crash
    from app.modules.games.dice import game as dados
    from app.modules.games.futbol import boleto
    from app.modules.games.futbol import game as futbol
    from app.modules.games.mines import game as mines
    from app.modules.games.plinko import game as plinko
    from app.modules.games.roulette import game as ruleta
    from app.modules.games.slots import model as slots

    best = max(mines.exact_multiplier(k, mines.last_pick(k)) for k in range(mines.MIN_MINES, mines.MAX_MINES + 1))
    spin = slots.LINE_COUNT * max(v[2] for v in slots.PAYTABLE.values())
    units = spin + max(slots.SCATTER_MULTIPLIER.values()) * slots.LINE_COUNT
    units += max(slots.FREE_SPINS.values()) * spin * slots.FREE_MULTIPLIER
    derived = {
        "dados": max(dados.MULTIPLIER_CENTS.values()),
        "ruleta": (max(ruleta.NET_ODDS.values()) + 1) * 100,
        "baccarat": 900,  # empate 8:1 más la apuesta
        "blackjack": 250,  # natural 3:2 más la apuesta
        "crash": crash.MAX_X100,
        "mines": -(-best.numerator * 100 // best.denominator),
        "plinko": max(max(t) for t in plinko.TABLES.values()) * 10,
        "slots": units * 100 // slots.LINE_COUNT,
        # ante: (1 + 100) + igualar: 2 × 2, sobre 3 antes apostados
        "casino_holdem": (1 + max(holdem.ANTE_ODDS.values()) + 4) * 100 // 3,
        "poker": None,
        "poker_mesas": None,
        "futbol_1x2": futbol.MAX_ODDS_X100,  # cuota máxima admitida (50.00)
        "futbol_boleto": boleto.MAX_TOTAL_ODDS_X100,  # momio combinado máximo (1 000.00)
    }
    registry = GameRegistry()
    register_builtin_games(registry)
    assert {g.spec.game_id for g in registry.all()} == set(checks.LIMITS) == set(derived)
    for game in registry.all():
        max_bet, _factor, max_return = checks.LIMITS[game.spec.game_id]
        assert game.spec.max_bet <= max_bet and max_return == derived[game.spec.game_id], game.spec.game_id


# ------------------------------------------------------------------------------------------------ aprobaciones
async def _forged_adjust(target: uuid.UUID) -> None:
    async with get_sessionmaker()() as db:
        await ledger.lock_wallet(db, target)
        await ledger.post(
            db,
            LedgerRequest(
                user_id=target, type="admin_adjust", idempotency_key=f"falso-{uuid.uuid4().hex}",
                postings=(Posting("issuance", -900), Posting("player_available", 900)), actor_type="admin", actor_id="x",
            ),
        )  # fmt: skip
        await db.commit()


async def test_se_detecta_un_ajuste_sin_firmas_metido_con_las_protecciones_apagadas() -> None:
    target = await player()
    async with trigger_off(
        "ledger_transactions", "ledger_admin_requires_treasurer", "zz_ledger_admin_requires_approval"
    ):
        await _forged_adjust(target)
    assert "aprobacion_no_autentica" in await ledger_findings()


@pytest.mark.parametrize(
    ("table", "trigger", "sql"),
    [
        ("admin_signatures", "admin_signatures_inmutable",
         "UPDATE admin_signatures SET signature = decode(repeat('ab', 64), 'hex') WHERE purpose = 'approval'"),
        ("admin_signatures", "admin_signatures_inmutable", "DELETE FROM admin_signatures WHERE purpose = 'request'"),
        ("admin_requests", "admin_requests_guard", "UPDATE admin_requests SET reason = 'motivo cambiado despues'"),
        ("admin_requests", "admin_requests_guard", "UPDATE admin_requests SET amount = 501"),
    ],
)  # fmt: skip
async def test_se_detecta_cualquier_alteracion_de_una_aprobacion_ejecutada(
    admins, table: str, trigger: str, sql: str
) -> None:  # type: ignore[no-untyped-def]
    await executed_adjust(admins)
    assert await ledger_findings() == set()
    async with trigger_off(table, trigger):
        await owner(sql)
    assert "aprobacion_no_autentica" in await ledger_findings()


async def test_una_firma_hecha_con_una_clave_ajena_no_es_autentica(admins) -> None:  # type: ignore[no-untyped-def]
    """El atacante firma con SU clave y atribuye la firma a la clave registrada del administrador."""
    _target, rid = await executed_adjust(admins)
    intruder = signatures.new_private_key()
    digest = bytes.fromhex(await _digest(rid))
    async with trigger_off("admin_signatures", "admin_signatures_inmutable"):
        await owner(
            "UPDATE admin_signatures SET signature = :s WHERE request_id = :i AND purpose = 'approval'",
            s=intruder.sign(signatures.message("approval", digest)),
            i=rid,
        )
    assert "aprobacion_no_autentica" in await ledger_findings()


async def _digest(rid: uuid.UUID) -> str:
    async with get_sessionmaker()() as db:
        return bytes(
            (await db.execute(text("SELECT payload_hash FROM admin_requests WHERE id = :i"), {"i": rid})).scalar_one()
        ).hex()


async def test_una_firma_no_sirve_para_otra_solicitud_ni_para_el_otro_papel(admins) -> None:  # type: ignore[no-untyped-def]
    a, b = admins
    target = await player()
    first, second = await request_adjust(a["uid"], target), await request_adjust(a["uid"], target, 900)
    assert await sign(first, a["key"]) == "signed"
    stolen = a["key"].sign(signatures.message("request", bytes.fromhex(await _digest(first))))
    assert not signatures.is_valid(
        signatures.public_bytes(a["key"]), stolen, signatures.message("request", bytes.fromhex(await _digest(second)))
    )
    assert not signatures.is_valid(
        signatures.public_bytes(a["key"]), stolen, signatures.message("approval", bytes.fromhex(await _digest(first)))
    )
    # aunque la aplicación copie la firma, no puede insertarla
    async with get_sessionmaker()() as db:
        with pytest.raises(Exception, match="permission denied"):
            await db.execute(
                text("INSERT INTO admin_signatures (request_id, purpose, signer, key_id, signature) VALUES (:i,'request',:u,:k,:s)"),
                {"i": second, "u": a["uid"], "k": a["key_id"], "s": stolen},
            )  # fmt: skip
    assert b["uid"] != a["uid"]


async def test_claves_no_registradas_revocadas_o_registradas_por_la_aplicacion_no_valen(admins) -> None:  # type: ignore[no-untyped-def]
    a, b = admins
    target = await player()
    rid = await request_adjust(a["uid"], target)
    with pytest.raises(Exception, match="unknown_key"):
        await sign(rid, signatures.new_private_key())
    async with sessions_as("vc_migrator") as maker:
        assert await cli.revoke_key(b["key_id"], maker=maker)
    with pytest.raises(Exception, match="unknown_key"):
        await sign(rid, b["key"])
    with pytest.raises(Exception, match="permission denied"):  # el backend no registra claves
        await cli.enroll_key(
            (await _email(a["uid"])), signatures.public_bytes(signatures.new_private_key()).hex(), "intruso"
        )
    outsider = await player()
    with pytest.raises(Exception, match="administrador activo"):  # ni el migrador registra la de un jugador
        async with sessions_as("vc_migrator") as maker:
            await cli.enroll_key(
                await _email(outsider),
                signatures.public_bytes(signatures.new_private_key()).hex(),
                "jugador",
                maker=maker,
            )
    assert (await balances(target))[:3] == (10_000, 0, 0)


async def _email(user: uuid.UUID) -> str:
    async with get_sessionmaker()() as db:
        return str((await db.execute(text("SELECT email FROM users WHERE id = :u"), {"u": user})).scalar_one())


async def test_nadie_aprueba_un_ajuste_a_su_favor_ni_la_aplicacion_puede_usar_la_tesoreria(admins) -> None:  # type: ignore[no-untyped-def]
    a, b = admins
    target = await player()
    rid = await request_adjust(a["uid"], target)
    assert await sign(rid, a["key"]) == "signed"
    with pytest.raises(Exception, match="tesoreria|permission denied"):  # el código de tesorería con el rol de la app
        await treasury.sign(get_sessionmaker(), rid, b["key"])
    assert (await balances(target))[:3] == (10_000, 0, 0)
    assert await count("SELECT count(*) FROM ledger_transactions WHERE type = 'admin_adjust'") == 0


# ------------------------------------------------------------------------------------------------ protecciones
@pytest.mark.parametrize(
    ("break_it", "repair", "expected"),
    [
        ("ALTER TABLE ledger_transactions DISABLE TRIGGER ledger_settlement_requires_game",
         "ALTER TABLE ledger_transactions ENABLE TRIGGER ledger_settlement_requires_game",
         ("proteccion", "ledger_transactions.ledger_settlement_requires_game")),
        ("ALTER TABLE user_roles DISABLE TRIGGER user_roles_guard",
         "ALTER TABLE user_roles ENABLE TRIGGER user_roles_guard", ("proteccion", "user_roles.user_roles_guard")),
        ("GRANT INSERT ON role_permissions TO vc_app", "REVOKE INSERT ON role_permissions FROM vc_app",
         ("privilegios", "role_permissions")),
        ("GRANT INSERT ON admin_signing_keys TO vc_app", "REVOKE INSERT ON admin_signing_keys FROM vc_app",
         ("privilegios", "admin_signing_keys")),
        ("UPDATE game_payout_limits SET max_return_x100 = 99999999 WHERE game_id = 'dados'",
         "UPDATE game_payout_limits SET max_return_x100 = 3492 WHERE game_id = 'dados'", ("topes", "dados")),
    ],
)  # fmt: skip
async def test_se_detecta_que_alguien_quito_una_proteccion(
    break_it: str, repair: str, expected: tuple[str, str]
) -> None:
    assert await guard_findings() == []
    await owner(break_it)
    try:
        assert expected in await guard_findings()
    finally:
        await owner(repair)
    assert await guard_findings() == []


async def test_sin_puntos_de_control_la_auditoria_ya_no_dice_ok(capsys) -> None:  # type: ignore[no-untyped-def]
    await player()
    assert await cli.verify_audit() == 1
    assert "NINGUNO" in capsys.readouterr().out
    assert await cli.checkpoint() == 0
    assert await cli.verify_audit() == 0


# ------------------------------------------------------------------------------------------------ anclas
async def _anchor(folder: Path, key: Any) -> Path:
    async with sessions_as("vc_treasurer") as maker:
        return await treasury.create_anchor(maker, folder, key)


async def _anchor_problems(folder: Path, key: Any) -> list[str]:
    async with get_sessionmaker()() as db:
        return await anchors.verify_anchors(db, folder, signatures.public_bytes(key))


async def test_sin_anclas_no_se_afirma_nada_y_con_actividad_normal_siguen_validas(tmp_path: Path, admins) -> None:  # type: ignore[no-untyped-def]
    key = signatures.new_private_key()
    assert "no hay ninguna ancla" in (await _anchor_problems(tmp_path, key))[0]
    await executed_adjust(admins)
    await _anchor(tmp_path, key)
    await player()  # actividad posterior legítima
    await _anchor(tmp_path, key)
    await executed_adjust(admins)
    assert await _anchor_problems(tmp_path, key) == []


async def test_se_detecta_reescribir_el_ledger_aunque_se_recalculen_las_huellas(tmp_path: Path) -> None:
    key = signatures.new_private_key()
    victim = await player()
    await _anchor(tmp_path, key)
    async with get_sessionmaker()() as db:
        t = (
            await db.execute(
                text("SELECT * FROM ledger_transactions WHERE stream_id = :u ORDER BY stream_seq DESC LIMIT 1"),
                {"u": victim},
            )
        ).one()
        entries = (
            await db.execute(text("SELECT seq, account_id, amount FROM ledger_entries WHERE tx_id = :t"), {"t": t.id})
        ).all()
    payload = hashing.header_payload(
        tx_id=t.id, stream_id=victim, stream_seq=t.stream_seq, tx_type=t.type, idempotency_key=t.idempotency_key,
        fingerprint=bytes(t.request_fingerprint), reservation_id=t.reservation_id, reverses_tx_id=t.reverses_tx_id,
        actor_type=t.actor_type, actor_id="reescrito", after=(t.after_available, t.after_reserved, t.after_surplus),
        created_at=t.created_at, result=t.result, entries=[(e.seq, e.account_id, e.amount) for e in entries],
    )  # fmt: skip
    async with trigger_off("ledger_transactions", "ledger_transactions_inmutable"):
        await owner(
            "UPDATE ledger_transactions SET actor_id = 'reescrito', hash = :h WHERE id = :t",
            h=hashing.tx_hash(bytes(t.prev_hash), payload),
            t=t.id,
        )
    assert await ledger_findings() == set()  # las huellas sin clave no lo notan...
    assert any("REESCRITO" in p for p in await _anchor_problems(tmp_path, key))  # ...el ancla firmada sí


async def test_se_detecta_borrar_el_final_de_una_cadena_de_auditoria(tmp_path: Path) -> None:
    key = signatures.new_private_key()
    victim = await player()
    await _anchor(tmp_path, key)
    async with trigger_off("audit_log", "audit_log_inmutable"):
        await owner(
            "DELETE FROM audit_log WHERE id = (SELECT max(id) FROM audit_log WHERE stream_id = :s)",
            s=f"wallet:{victim}",
        )
    async with get_sessionmaker()() as db:
        assert all(r.ok for r in await audit.verify_all(db))  # sin el final, la cadena parece sana
    assert any("BORRADO" in p for p in await _anchor_problems(tmp_path, key))


async def test_se_detectan_anclas_alteradas_quitadas_o_firmadas_por_otro(tmp_path: Path) -> None:
    key = signatures.new_private_key()
    for _ in range(3):
        await player()
        await _anchor(tmp_path, key)
    first, second, third = anchors.anchor_files(tmp_path)
    original = second.read_bytes()
    document = json.loads(original)
    document["body"]["ledger"] = {}
    second.write_bytes(json.dumps(document).encode())
    assert any("firma del ancla NO es auténtica" in p for p in await _anchor_problems(tmp_path, key))
    second.unlink()
    assert any("secuencia" in p for p in await _anchor_problems(tmp_path, key))
    second.write_bytes(original)
    assert await _anchor_problems(tmp_path, key) == []
    assert await _anchor_problems(tmp_path, signatures.new_private_key())  # otra clave pública: nada es auténtico
    assert first.exists() and third.exists()


async def test_no_se_ancla_un_estado_ya_alterado(tmp_path: Path) -> None:
    target = await player()
    async with trigger_off(
        "ledger_transactions", "ledger_admin_requires_treasurer", "zz_ledger_admin_requires_approval"
    ):
        await _forged_adjust(target)
    with pytest.raises(Exception, match="unhealthy"):
        await _anchor(tmp_path, signatures.new_private_key())
    assert anchors.anchor_files(tmp_path) == []


def test_las_claves_privadas_se_guardan_cifradas() -> None:
    key = signatures.new_private_key()
    with pytest.raises(ValueError):
        signatures.to_pem(key, "corta")
    pem = signatures.to_pem(key, "una frase de paso de prueba")
    assert b"ENCRYPTED" in pem
    with pytest.raises(ValueError):
        signatures.from_pem(pem, "otra frase equivocada")
    assert signatures.public_bytes(signatures.from_pem(pem, "una frase de paso de prueba")) == signatures.public_bytes(
        key
    )


def test_la_web_no_puede_importar_la_tesoreria() -> None:
    root = Path(__file__).resolve().parents[2] / "app"
    offenders = [
        p.name
        for p in root.rglob("*.py")
        if p.name != "treasury.py" and ("app.treasury" in p.read_text(encoding="utf-8").replace("(`app.treasury`)", ""))
    ]
    assert offenders == []
