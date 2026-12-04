"""Línea de comandos de las simulaciones.

  python -m tools.sim --game all --seed h12-2026 --out /salida
  python -m tools.sim --game casino_holdem --rounds 200000 --max-seconds 300

Sin red, sin base de datos y sin secretos (ver ops/scripts/simulate.ps1). Termina con código 1 si alguna comprobación
falla. Escribe `informe.json`, `informe.md` y un CSV de frecuencias por juego.
"""

import argparse
import csv
import json
import os
import platform
import sys
from collections.abc import Callable
from pathlib import Path

from tools.sim import casino
from tools.sim.core import P_LIMIT, Z_LIMIT, Budget, Report

# juego -> (función, rondas por defecto, significado de «rondas»)
GAMES: dict[str, tuple[Callable[..., None], int, str]] = {
    "dice": (casino.dice, 300_000, "rondas"),
    "roulette": (casino.roulette, 300_000, "giros"),
    "baccarat": (casino.baccarat, 60_000, "rondas"),
    "blackjack": (casino.blackjack, 60_000, "rondas por variante"),
    "crash": (casino.crash, 500_000, "rondas"),
    "casino_holdem": (casino.casino_holdem, 100_000, "partidas"),
}
MAX_ROUNDS = 5_000_000
MAX_SECONDS = 3_600


def run(game: str, *, seed: str, rounds: int | None = None, max_seconds: float = 900) -> Report:
    function, default, meaning = GAMES[game]
    count = default if rounds is None else rounds
    if not 1 <= count <= MAX_ROUNDS:
        raise ValueError(f"las rondas deben estar entre 1 y {MAX_ROUNDS}")
    if not 0 < max_seconds <= MAX_SECONDS:
        raise ValueError(f"el tope de tiempo debe estar entre 0 y {MAX_SECONDS} segundos")
    report = Report(game=game, seed=seed, config={"rounds_requested": count, "rounds_meaning": meaning})
    function(report, count, Budget(max_seconds))
    return report.finish()


def markdown(reports: list[Report], seed: str) -> str:
    out = [
        "# H12 · Resultados de las simulaciones",
        "",
        f"Semilla de PRUEBA: `{seed}` · umbrales: |z| ≤ {Z_LIMIT}, p ≥ {P_LIMIT}.",
        "",
    ]
    out += [
        "| Juego | Rondas | Comprobaciones | Fallan | Segundos | Truncada | Huella reproducible |",
        "|---|---:|---:|---:|---:|---|---|",
    ]
    for r in reports:
        failed = sum(not c["ok"] for c in r.checks)
        out.append(
            f"| {r.game} | {r.rounds:,} | {len(r.checks)} | {failed} | {r.performance['seconds']} | {'sí' if r.truncated else 'no'} | `{r.digest()[:16]}` |"
        )
    for r in reports:
        out += ["", f"## {r.game}", ""]
        for kind, title in (
            ("exacta", "Exactas"),
            ("integridad", "Integridad (contra implementación independiente)"),
            ("estadistica", "Estadísticas"),
        ):
            rows = [c for c in r.checks if c["kind"] == kind]
            if rows:
                out += (
                    [f"**{title}**", ""]
                    + [
                        f"- {'✔' if c['ok'] else '✘ FALLA'} {c['name']}" + (f" — {c['detail']}" if c["detail"] else "")
                        for c in rows
                    ]
                    + [""]
                )
        if "rtp" in r.metrics:
            out += [
                "| RTP | Rondas | Observado | IC 95 % | Teórico | Desviación | z |",
                "|---|---:|---:|---|---:|---:|---:|",
            ]
            for name, e in r.metrics["rtp"].items():
                out.append(
                    f"| {name} | {e['rounds']:,} | {e['observed'] * 100:.3f} % | {e['ci95'][0] * 100:.3f} – {e['ci95'][1] * 100:.3f} % | {e.get('theoretical', 0) * 100:.3f} % | {e.get('deviation', 0) * 100:+.3f} | {e.get('z', 0):+.2f} |"
                )
        if r.errors:
            out += ["", "**Errores**"] + [f"- {e}" for e in r.errors]
        out += ["", f"Rendimiento: {json.dumps(r.performance, ensure_ascii=False)}"]
    return "\n".join(out) + "\n"


def write(reports: list[Report], seed: str, folder: Path) -> None:
    folder.mkdir(parents=True, exist_ok=True)
    payload = {"seed": seed, "python": platform.python_version(), "reports": [r.as_json() for r in reports]}
    (folder / "informe.json").write_text(
        json.dumps(payload, indent=1, ensure_ascii=False, default=str) + "\n", encoding="utf-8"
    )
    (folder / "informe.md").write_text(markdown(reports, seed), encoding="utf-8")
    for r in reports:
        if r.frequencies:
            with (folder / f"frecuencias-{r.game}.csv").open("w", newline="", encoding="utf-8") as fh:
                writer = csv.DictWriter(fh, fieldnames=["table", "category", "observed", "expected", "probability"])
                writer.writeheader()
                writer.writerows(r.frequencies)


def main(argv: list[str] | None = None) -> int:
    if os.environ.get("APP_ENV") == "production":
        print("Las simulaciones no se ejecutan en un entorno de producción.")
        return 2
    parser = argparse.ArgumentParser(prog="python -m tools.sim", description="Simulaciones locales de VOGEL CASINO")
    parser.add_argument("--game", default="all", help=f"all o una lista separada por comas: {', '.join(GAMES)}")
    parser.add_argument(
        "--rounds", type=int, help="rondas (su significado depende del juego); por defecto, la de cada juego"
    )
    parser.add_argument("--seed", default="vogel-h12", help="semilla de PRUEBA reproducible")
    parser.add_argument("--max-seconds", type=float, default=900, help="tope de tiempo por juego")
    parser.add_argument("--out", type=Path, help="carpeta de salida (informe.json, informe.md, CSV)")
    args = parser.parse_args(argv)
    names = list(GAMES) if args.game == "all" else [g.strip() for g in args.game.split(",") if g.strip()]
    unknown = [g for g in names if g not in GAMES]
    if unknown or not names:
        parser.error(f"juego desconocido: {', '.join(unknown)}")
    reports = []
    for name in names:
        try:
            report = run(name, seed=args.seed, rounds=args.rounds, max_seconds=args.max_seconds)
        except ValueError as exc:
            parser.error(str(exc))
        reports.append(report)
        failed = [c for c in report.checks if not c["ok"]]
        print(
            f"{'OK ' if report.ok else 'MAL'} {name}: {report.rounds:,} rondas, {len(report.checks)} comprobaciones, {len(failed)} fallan, {report.performance['seconds']} s{' (TRUNCADA por tiempo)' if report.truncated else ''}  huella {report.digest()[:16]}",
            flush=True,
        )
        for c in failed:
            print(f"    FALLA [{c['kind']}] {c['name']}: {c['detail']}")
        for e in report.errors[:5]:
            print(f"    ERROR {e}")
    if args.out:
        write(reports, args.seed, args.out)
    return 0 if all(r.ok for r in reports) else 1


if __name__ == "__main__":
    sys.exit(main())
