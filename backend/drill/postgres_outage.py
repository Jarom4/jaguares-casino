"""SIMULACRO DE CAÍDA DE POSTGRESQL (criterio 15 de H3), contra la infraestructura REAL de desarrollo.

Lo orquesta `ops/scripts/drill-postgres.ps1`, que prepara una base AISLADA (`vogel_casino_test`, en el mismo servidor
PostgreSQL de desarrollo), arranca este programa y, cuando él se lo pide por archivos de señal, DETIENE y REINICIA el
contenedor de PostgreSQL de este proyecto (sin tocar volúmenes ni la base `vogel_casino`).

Qué hace: crea un jugador real (registro, correo en Mailpit, inicio de sesión), le acredita créditos y apuesta por la API
REAL (en proceso, con PostgreSQL y Redis reales) mientras PostgreSQL se cae:
  S1  caída ANTES de la apuesta · S2  caída A MITAD de la reserva (antes del COMMIT) · S3  caída A MITAD de la liquidación
  S3b caída a mitad de la liquidación + recuperación (reembolso) · S4  respuesta «perdida» (reintento tras el COMMIT)
  S5  reintentos en paralelo tras la recuperación · S6  caída durante la rotación de la semilla.
Después comprueba: nada duplicado, ningún crédito perdido ni atrapado, ninguna ronda inconsistente, ledger, auditoría y
rondas verificados. No usa ninguna base de datos de otros proyectos.
"""

import asyncio
import os
import sys
import time
import traceback
from pathlib import Path
from typing import Any

import httpx
from httpx import ASGITransport
from sqlalchemy import text

from app.db.session import get_sessionmaker
from app.main import app
from app.modules.audit import service as audit
from app.modules.game_engine.contract import GameStatus
from app.modules.game_engine.engine import Engine, get_engine
from app.modules.game_engine.registry import GameRegistry
from app.modules.game_engine.rng import production_rng
from app.modules.game_engine.verify import verify_rounds
from app.modules.wallet.verify import verify_ledger
from tests.conftest import ORIGIN, player
from tests.synthetic_games import UniformThreshold
from tests.wallet_helpers import balances, fund, user_id_of

SYNC = Path(os.environ.get("DRILL_SYNC_DIR", "/drill"))
G = "/api/v1/games"
BODY = {"variant_id": "n100", "bet": 100, "params": {"target": 50}}
results: list[tuple[str, bool, str]] = []


def check(name: str, ok: bool, detail: str = "") -> None:
    results.append((name, bool(ok), detail))
    print(f"[{'PASA ' if ok else 'FALLA'}] {name}" + (f"  ::  {detail}" if detail else ""), flush=True)


async def handshake(action: str, timeout: int = 240) -> None:
    """Pide al orquestador (host) detener o iniciar PostgreSQL y espera su confirmación."""
    ack = SYNC / f"{action}.ack"
    ack.unlink(missing_ok=True)
    (SYNC / f"{action}.req").write_text(str(time.time()), encoding="utf-8")
    deadline = time.time() + timeout
    while not ack.exists():
        if time.time() > deadline:
            raise TimeoutError(f"el orquestador no respondio a {action}")
        await asyncio.sleep(0.5)
    ack.unlink(missing_ok=True)
    print(f"        (PostgreSQL: {action} confirmado por el orquestador)", flush=True)


class DrillEngine(Engine):
    """Motor de producción con UN punto de enganche: al llegar a la auditoría de `hook` (justo antes del COMMIT de esa
    transacción) pide que PostgreSQL se detenga; la operación continúa y debe fallar de forma segura."""

    hook: str | None = None

    async def _audit(self, db: Any, user_id: Any, action: str, round_id: Any, meta: Any, data: Any) -> None:
        if self.hook == action:
            self.hook = None
            await handshake("stop")
        await super()._audit(db, user_id, action, round_id, meta, data)


def safe_error(r: httpx.Response) -> bool:
    body = r.text.lower()
    leaks = ("traceback", "asyncpg", "sqlalchemy", "postgres", "connection", "password", "secret", "vc_app", "psycopg")
    return 500 <= r.status_code < 600 and not any(w in body for w in leaks) and '"error"' in body


async def snapshot(uid: Any) -> dict[str, int]:
    async with get_sessionmaker()() as db:
        q = lambda sql, **p: db.execute(text(sql), p)  # noqa: E731
        rounds = (await q("SELECT count(*) FROM game_rounds WHERE user_id = :u", u=uid)).scalar_one()
        by = dict(
            (await q("SELECT type, count(*) FROM ledger_transactions WHERE stream_id = :u GROUP BY type", u=uid)).all()
        )
        open_rounds = (
            await q(
                "SELECT count(*) FROM game_rounds WHERE user_id = :u AND state NOT IN ('SETTLED','REFUNDED','FAILED')",
                u=uid,
            )
        ).scalar_one()
        nonce = (
            await q("SELECT next_nonce FROM fairness_seeds WHERE user_id = :u AND state = 'ACTIVE'", u=uid)
        ).scalar_one_or_none()
    avail, reserved, surplus, _ = await balances(uid)
    return {
        "rounds": int(rounds), "place": int(by.get("bet_place", 0)), "settle": int(by.get("bet_settle", 0)),
        "refund": int(by.get("refund", 0)), "open": int(open_rounds), "available": avail, "reserved": reserved,
        "surplus": surplus, "next_nonce": int(nonce) if nonce is not None else -1,
    }  # fmt: skip


async def row_of(uid: Any, key: str) -> tuple[Any, ...] | None:
    async with get_sessionmaker()() as db:
        r = (
            await db.execute(
                text(
                    "SELECT state, nonce, payout, result IS NOT NULL FROM game_rounds WHERE user_id = :u AND idempotency_key = :k"
                ),
                {"u": uid, "k": key},
            )
        ).first()
    return tuple(r) if r else None


async def main() -> int:
    t0 = time.time()
    reg = GameRegistry()
    game = UniformThreshold(status=GameStatus.AVAILABLE, game_id="test_drill")
    reg.register(game)
    engine = DrillEngine(reg, production_rng(), allow_test_only=False, fairness=True)
    async with get_sessionmaker()() as db:
        await engine.publish(db, game, enabled=True)
        await db.commit()
    app.dependency_overrides[get_engine] = lambda: engine

    async with httpx.AsyncClient(
        transport=ASGITransport(app=app, client=("10.99.0.7", 40000), raise_app_exceptions=False),
        base_url=ORIGIN,
        headers={"Origin": ORIGIN},
        timeout=120,
    ) as client:
        p = await player(client)
        uid = await user_id_of(p["email"])
        await fund(uid, 10_000)
        start = await snapshot(uid)
        total = start["available"] + start["reserved"] + start["surplus"]
        print(f"Jugador de prueba autenticado; creditos iniciales: {total}", flush=True)

        def post(key: str) -> Any:
            return client.post(f"{G}/test_drill/rounds", json=BODY, headers={**p["csrf"], "Idempotency-Key": key})

        # ---------------------------------------------------------------- S1: caída antes de la apuesta
        print("\n== S1 · PostgreSQL caído ANTES de apostar", flush=True)
        await handshake("stop")
        r = await post("drill-s1-0001")
        w = await client.get("/api/v1/wallet")
        check(
            "S1 la apuesta con PostgreSQL caído falla de forma SEGURA (5xx genérico, sin datos internos)",
            safe_error(r),
            f"http={r.status_code}",
        )
        check(
            "S1 la consulta de billetera también falla de forma segura",
            safe_error(w) or w.status_code in (401, 503),
            f"http={w.status_code}",
        )
        await handshake("start")
        before = await snapshot(uid)
        check(
            "S1 nada se creó durante la caída (sin rondas ni asientos)",
            before["rounds"] == start["rounds"] and before["place"] == start["place"],
            str(before),
        )
        r = await post("drill-s1-0001")
        check(
            "S1 el reintento tras recuperar PostgreSQL funciona",
            r.status_code == 200 and r.json()["state"] == "SETTLED",
            f"http={r.status_code}",
        )
        s1 = await snapshot(uid)
        pay1 = r.json()["payout"]
        check(
            "S1 exactamente 1 ronda, 1 reserva y 1 liquidación; créditos exactos",
            s1["rounds"] == 1
            and s1["place"] == 1
            and s1["settle"] == 1
            and s1["available"] == start["available"] - 100 + pay1,
            str(s1),
        )

        # ---------------------------------------------------------------- S2: caída a mitad de la reserva
        print("\n== S2 · PostgreSQL cae A MITAD de la reserva (antes del COMMIT)", flush=True)
        engine.hook = "game.round_reserved"
        r = await post("drill-s2-0001")
        check("S2 la apuesta interrumpida falla de forma segura", safe_error(r), f"http={r.status_code}")
        await handshake("start")
        s2 = await snapshot(uid)
        check(
            "S2 la reserva y la ronda se DESHICIERON (ni créditos reservados ni ronda a medias)",
            s2["rounds"] == s1["rounds"]
            and s2["place"] == s1["place"]
            and s2["reserved"] == 0
            and s2["available"] == s1["available"],
            str(s2),
        )
        check(
            "S2 no se consumió ningún número de ronda de la semilla",
            s2["next_nonce"] == s1["next_nonce"],
            f"{s2['next_nonce']}",
        )
        r = await post("drill-s2-0001")
        s2b = await snapshot(uid)
        row = await row_of(uid, "drill-s2-0001")
        check(
            "S2 el reintento con la misma clave crea UNA sola ronda y la liquida",
            r.status_code == 200
            and row is not None
            and row[0] == "SETTLED"
            and s2b["rounds"] == s1["rounds"] + 1
            and s2b["place"] == s1["place"] + 1,
            str(row),
        )
        check(
            "S2 el número de ronda es el siguiente (sin saltos ni repeticiones)",
            row is not None and row[1] == s1["next_nonce"],
            str(row),
        )

        # ---------------------------------------------------------------- S3: caída a mitad de la liquidación
        print(
            "\n== S3 · PostgreSQL cae A MITAD de la liquidación (tras postear el premio, antes del COMMIT)", flush=True
        )
        pre = await snapshot(uid)
        engine.hook = "game.round_settled"
        r = await post("drill-s3-0001")
        check("S3 la liquidación interrumpida falla de forma segura", safe_error(r), f"http={r.status_code}")
        await handshake("start")
        mid = await snapshot(uid)
        row = await row_of(uid, "drill-s3-0001")
        check(
            "S3 la apuesta (ya confirmada) sigue RESERVADA, sin resultado ni premio, sin liquidar",
            row is not None
            and row[0] == "RESERVED"
            and row[3] is False
            and mid["settle"] == pre["settle"]
            and mid["reserved"] == 100,
            f"{row} {mid}",
        )
        check(
            "S3 ningún crédito perdido: disponible + reservado = antes - 0 (solo movido a reserva)",
            mid["available"] + mid["reserved"] == pre["available"] + pre["reserved"],
            str(mid),
        )
        r = await post("drill-s3-0001")
        s3 = await snapshot(uid)
        row = await row_of(uid, "drill-s3-0001")
        check(
            "S3 el reintento completa la ronda UNA sola vez (1 liquidación nueva)",
            r.status_code == 200
            and row is not None
            and row[0] == "SETTLED"
            and s3["settle"] == pre["settle"] + 1
            and s3["place"] == pre["place"] + 1,
            str(row),
        )
        check(
            "S3 el premio se acreditó UNA vez: saldo = antes - apuesta + premio",
            s3["reserved"] == 0
            and s3["available"] + s3["surplus"] == pre["available"] + pre["surplus"] - 100 + r.json()["payout"],
            str(s3),
        )

        # ---------------------------------------------------------------- S3b: caída + recuperación por reembolso
        print("\n== S3b · caída a mitad de la liquidación y RECUPERACIÓN por reembolso", flush=True)
        pre = await snapshot(uid)
        engine.hook = "game.round_settled"
        r = await post("drill-s3b-001")
        check("S3b la liquidación interrumpida falla de forma segura", safe_error(r), f"http={r.status_code}")
        await handshake("start")
        done = await engine.recover_stuck(0)
        row = await row_of(uid, "drill-s3b-001")
        s3b = await snapshot(uid)
        check(
            "S3b la recuperación reembolsa la ronda abierta (sin resultado: nadie puede «cancelar si pierde»)",
            done["refunded"] >= 1 and row is not None and row[0] == "REFUNDED" and row[3] is False,
            f"{done} {row}",
        )
        check(
            "S3b créditos restituidos íntegramente",
            s3b["available"] == pre["available"] and s3b["reserved"] == 0 and s3b["refund"] == pre["refund"] + 1,
            str(s3b),
        )
        r = await post("drill-s3b-001")
        s3c = await snapshot(uid)
        check(
            "S3b reintentar una ronda reembolsada NO la vuelve a ejecutar ni la liquida",
            r.status_code == 200
            and r.json()["state"] == "REFUNDED"
            and s3c["settle"] == s3b["settle"]
            and s3c["available"] == s3b["available"],
            f"{r.status_code} {s3c}",
        )

        # ---------------------------------------------------------------- S4: respuesta perdida tras el COMMIT
        print("\n== S4 · el cliente no recibió la respuesta (reintento tras el COMMIT)", flush=True)
        r1 = await post("drill-s4-0001")
        pre = await snapshot(uid)
        r2 = await post("drill-s4-0001")
        s4 = await snapshot(uid)
        check(
            "S4 el reintento devuelve la MISMA ronda y el mismo premio (replayed)",
            r2.status_code == 200
            and r2.json()["id"] == r1.json()["id"]
            and r2.json()["replayed"] is True
            and r2.json()["payout"] == r1.json()["payout"],
            "",
        )
        check("S4 sin nueva reserva ni liquidación ni cambio de saldo", s4 == pre, str(s4))

        # ---------------------------------------------------------------- S5: reintentos en paralelo
        print("\n== S5 · 8 reintentos simultáneos con la misma clave", flush=True)
        pre = await snapshot(uid)
        out = await asyncio.gather(*[post("drill-s5-0001") for _ in range(8)])
        s5 = await snapshot(uid)
        ids = {o.json()["id"] for o in out if o.status_code == 200}
        check(
            "S5 una sola ronda, una reserva y una liquidación",
            len(ids) == 1
            and s5["rounds"] == pre["rounds"] + 1
            and s5["place"] == pre["place"] + 1
            and s5["settle"] == pre["settle"] + 1,
            f"{sorted({o.status_code for o in out})} {s5}",
        )

        # ---------------------------------------------------------------- S6: caída durante la rotación
        print("\n== S6 · PostgreSQL caído durante la rotación de la semilla", flush=True)
        seeds_before = (await client.get(f"{G}/fairness/seeds")).json()["items"]
        await handshake("stop")
        r = await client.post(f"{G}/fairness/rotate", headers=p["csrf"])
        check("S6 la rotación con PostgreSQL caído falla de forma segura", safe_error(r), f"http={r.status_code}")
        await handshake("start")
        seeds_after = (await client.get(f"{G}/fairness/seeds")).json()["items"]
        check(
            "S6 la semilla activa y su compromiso no cambiaron ni se revelaron",
            [(s["seed_index"], s["state"], s["commitment"]) for s in seeds_after]
            == [(s["seed_index"], s["state"], s["commitment"]) for s in seeds_before]
            and seeds_after[0]["revealed_seed"] is None,
            "",
        )
        r = await client.post(f"{G}/fairness/rotate", headers=p["csrf"])
        check(
            "S6 la rotación posterior revela y compromete otra semilla",
            r.status_code == 200 and r.json()["revealed"]["state"] == "REVEALED",
            f"http={r.status_code}",
        )

        # ---------------------------------------------------------------- verificación final
        print("\n== Verificación final", flush=True)
        fin = await snapshot(uid)
        check(
            "FIN ninguna ronda abierta y ningún crédito reservado", fin["open"] == 0 and fin["reserved"] == 0, str(fin)
        )
        check(
            "FIN cada ronda (6) tiene su reserva y exactamente una liquidacion o un reembolso",
            fin["rounds"] == fin["settle"] + fin["refund"] and fin["place"] == fin["rounds"],
            str(fin),
        )
        async with get_sessionmaker()() as db:
            led = await verify_ledger(db)
        check("FIN verify-ledger OK", led.ok, "" if led.ok else str(led)[:300])
        async with get_sessionmaker()() as db:
            rep = await verify_rounds(db, reg, require_fairness=True)
        check(
            "FIN verify-rounds OK (incluye compromiso y reproducción de cada resultado)",
            rep.ok,
            f"rondas={rep.rounds} " + str(rep.findings)[:300],
        )
        async with get_sessionmaker()() as db:
            res = await audit.verify_all(db)
            cp_ok, _why = await audit.verify_checkpoints(db)
        check(
            "FIN auditoría: todas las cadenas y puntos de control OK",
            all(x.ok for x in res) and cp_ok,
            f"cadenas={len(res)}",
        )

    bad = [n for n, ok, _ in results if not ok]
    print(
        f"\nRESULTADO: {len(results) - len(bad)}/{len(results)} comprobaciones pasaron en {time.time() - t0:.0f}s",
        flush=True,
    )
    for n in bad:
        print(f"  FALLO: {n}", flush=True)
    return 1 if bad else 0


if __name__ == "__main__":
    try:
        code = asyncio.run(main())
    except Exception:  # noqa: BLE001
        traceback.print_exc()
        code = 2
    sys.exit(code)
