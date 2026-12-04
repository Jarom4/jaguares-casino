"""Base de las simulaciones: azar reproducible de pruebas, estadística y el informe de cada juego.

Tres clases de comprobación, que NO se mezclan:
  exacta       enumeración completa o aritmética racional: es una demostración para lo que enumera.
  integridad   cada ronda simulada se recalcula con una implementación INDEPENDIENTE; debe haber 0 discrepancias.
  estadistica  frecuencias o RTP observados frente a lo exacto, con umbrales fijos. Un fallo es una alarma; un acierto
               no demuestra nada por sí solo.
"""

import hashlib
import json
import math
import time
from collections import Counter
from collections.abc import Hashable, Iterable
from dataclasses import dataclass, field
from fractions import Fraction
from typing import Any

from app.modules.game_engine.fairness import SeededEntropy
from app.modules.game_engine.rng import SecureRng

SIM_LABEL = "vogel-sim-v1"
Z_LIMIT = 4.5  # |z| máximo admitido en RTP y proporciones (probabilidad de falsa alarma ≈ 7·10⁻⁶ por prueba)
P_LIMIT = 1e-4  # valor p mínimo en bondad de ajuste
MIN_EXPECTED = 5.0  # las categorías con menos casos esperados se agrupan antes de la prueba chi²


def sim_rng(seed: str, *labels: object) -> SecureRng:
    """Generador DETERMINISTA para simulaciones: mismo `seed` y etiquetas ⇒ mismos resultados. Usa el mismo muestreo sin
    sesgo del casino sobre un flujo HMAC-SHA256; no comparte nada con las semillas de las partidas reales."""
    key = hashlib.sha256("|".join([SIM_LABEL, seed, *map(str, labels)]).encode()).digest()
    return SecureRng(SeededEntropy(key, 0))


# ------------------------------------------------------------------------------------------------ estadística
def _gamma_q(a: float, x: float) -> float:
    """Gamma incompleta regularizada superior Q(a, x)."""
    if x <= 0:
        return 1.0
    if x < a + 1:
        term = total = 1.0 / a
        n = a
        for _ in range(10_000):
            n += 1
            term *= x / n
            total += term
            if term < total * 1e-15:
                break
        return 1.0 - total * math.exp(-x + a * math.log(x) - math.lgamma(a))
    b = x + 1 - a
    c = 1e300
    d = 1.0 / b
    h = d
    for i in range(1, 10_000):
        an = -i * (i - a)
        b += 2
        d = an * d + b
        d = 1e-300 if abs(d) < 1e-300 else d
        c = b + an / c
        c = 1e-300 if abs(c) < 1e-300 else c
        d = 1.0 / d
        delta = d * c
        h *= delta
        if abs(delta - 1) < 1e-15:
            break
    return math.exp(-x + a * math.log(x) - math.lgamma(a)) * h


def chi2_p(observed: Counter[Any], expected: dict[Any, float], n: int) -> tuple[float, int, float]:
    """(estadístico, grados de libertad, valor p). Agrupa las categorías raras."""
    if set(observed) - set(expected):
        return math.inf, 0, 0.0  # apareció algo imposible
    pooled: list[tuple[float, int]] = []
    rare_expected, rare_observed = 0.0, 0
    for key, probability in sorted(expected.items(), key=lambda kv: kv[1]):
        want = probability * n
        if want < MIN_EXPECTED:
            rare_expected += want
            rare_observed += observed.get(key, 0)
        else:
            pooled.append((want, observed.get(key, 0)))
    if rare_expected > 0:
        if rare_expected < MIN_EXPECTED and pooled:
            want, seen = pooled[0]
            pooled[0] = (want + rare_expected, seen + rare_observed)
        else:
            pooled.append((rare_expected, rare_observed))
    if len(pooled) < 2:
        return 0.0, 0, 1.0
    statistic = sum((seen - want) ** 2 / want for want, seen in pooled)
    df = len(pooled) - 1
    return statistic, df, _gamma_q(df / 2, statistic / 2)


@dataclass
class Running:
    """Media y varianza en una pasada (Welford)."""

    n: int = 0
    mean: float = 0.0
    m2: float = 0.0

    def add(self, x: float) -> None:
        self.n += 1
        delta = x - self.mean
        self.mean += delta / self.n
        self.m2 += delta * (x - self.mean)

    @property
    def sd(self) -> float:
        return math.sqrt(self.m2 / (self.n - 1)) if self.n > 1 else 0.0

    def interval(self, z: float = 1.959964) -> tuple[float, float]:
        half = z * self.sd / math.sqrt(self.n) if self.n else 0.0
        return self.mean - half, self.mean + half


# ------------------------------------------------------------------------------------------------ informe
@dataclass
class Report:
    game: str
    seed: str
    config: dict[str, Any] = field(default_factory=dict)
    checks: list[dict[str, Any]] = field(default_factory=list)
    metrics: dict[str, Any] = field(
        default_factory=dict
    )  # deterministas: dependen solo de la semilla y la configuración
    performance: dict[str, Any] = field(default_factory=dict)  # tiempos: cambian entre equipos y corridas
    frequencies: list[dict[str, Any]] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)
    rounds: int = 0
    failed_rounds: int = 0
    truncated: bool = False
    _started: float = field(default_factory=time.perf_counter)

    def check(self, kind: str, name: str, ok: bool, detail: str = "") -> bool:
        assert kind in ("exacta", "integridad", "estadistica")
        self.checks.append({"kind": kind, "name": name, "ok": bool(ok), "detail": detail})
        return ok

    def fail_round(self, why: str) -> None:
        self.failed_rounds += 1
        if len(self.errors) < 20:
            self.errors.append(why[:400])

    def rtp(
        self, name: str, observed: Running, theory: Fraction | float | None, theory_sd: float | None = None
    ) -> None:
        """RTP observado (media de pago/apuesta) frente al teórico, con intervalo de confianza del 95 %."""
        low, high = observed.interval()
        entry: dict[str, Any] = {
            "rounds": observed.n, "observed": round(observed.mean, 6), "ci95": [round(low, 6), round(high, 6)],
            "sd_observed": round(observed.sd, 4),
        }  # fmt: skip
        if theory is not None:
            expected = float(theory)
            sd = theory_sd if theory_sd is not None else observed.sd
            z = (observed.mean - expected) / (sd / math.sqrt(observed.n)) if sd > 0 and observed.n else 0.0
            entry.update(theoretical=round(expected, 6), deviation=round(observed.mean - expected, 6), z=round(z, 3))
            if theory_sd is not None:
                entry["sd_theoretical"] = round(theory_sd, 4)
            self.check(
                "estadistica", f"RTP observado compatible: {name}", abs(z) <= Z_LIMIT, f"z={z:.2f} (límite {Z_LIMIT})"
            )
        self.metrics.setdefault("rtp", {})[name] = entry

    def proportion(self, name: str, hits: int, n: int, theory: Fraction | float) -> None:
        p = float(theory)
        sd = math.sqrt(p * (1 - p) / n) if n else 0.0
        z = (hits / n - p) / sd if sd > 0 else (0.0 if hits / max(1, n) == p else math.inf)
        self.check(
            "estadistica",
            f"frecuencia compatible: {name}",
            abs(z) <= Z_LIMIT,
            f"observada {hits / n:.6f}, exacta {p:.6f}, z={z:.2f}",
        )

    def distribution(self, name: str, observed: Counter[Any], expected: dict[Any, float]) -> None:
        n = sum(observed.values())
        statistic, df, p = chi2_p(observed, expected, n)
        self.check(
            "estadistica",
            f"distribución compatible: {name}",
            p >= P_LIMIT,
            f"chi²={statistic:.2f}, gl={df}, p={p:.4f}, n={n}",
        )
        for key in sorted(expected, key=str):
            self.frequencies.append(
                {
                    "table": name,
                    "category": str(key),
                    "observed": observed.get(key, 0),
                    "expected": round(expected[key] * n, 3),
                    "probability": expected[key],
                }
            )

    def integrity(self, name: str, compared: int, mismatches: int) -> None:
        self.check(
            "integridad",
            name,
            mismatches == 0 and compared > 0,
            f"{compared} comparaciones, {mismatches} discrepancias",
        )

    @property
    def ok(self) -> bool:
        return bool(self.checks) and all(c["ok"] for c in self.checks) and not self.failed_rounds

    def finish(self) -> "Report":
        seconds = time.perf_counter() - self._started
        self.performance["seconds"] = round(seconds, 2)
        self.performance["rounds_per_second"] = round(self.rounds / seconds) if seconds > 0 else 0
        return self

    def reproducible(self) -> dict[str, Any]:
        return {
            "game": self.game, "seed": self.seed, "config": self.config, "rounds": self.rounds, "truncated": self.truncated,
            "failed_rounds": self.failed_rounds, "errors": self.errors, "checks": self.checks, "metrics": self.metrics,
            "frequencies": self.frequencies,
        }  # fmt: skip

    def digest(self) -> str:
        """Huella de todo lo que debe repetirse con la misma semilla (sin tiempos)."""
        return hashlib.sha256(json.dumps(self.reproducible(), sort_keys=True, default=str).encode()).hexdigest()

    def as_json(self) -> dict[str, Any]:
        return {**self.reproducible(), "digest": self.digest(), "performance": self.performance, "ok": self.ok}


@dataclass
class Budget:
    """Tope de tiempo por juego: una simulación nunca puede acaparar el equipo."""

    seconds: float
    started: float = field(default_factory=time.perf_counter)

    def spent(self) -> bool:
        return time.perf_counter() - self.started >= self.seconds


def counter(values: Iterable[Hashable]) -> Counter[Hashable]:
    return Counter(values)
