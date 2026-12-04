"""PLINKO (juego `plinko`, variante `tablero_v1`). Módulo PURO: no conoce billetera, ledger, base de datos ni jugadores.

Modelo: un tablero de n filas (8, 12 o 16). En cada fila la bola va a la izquierda (0) o a la derecha (1) con
probabilidad 1/2, independiente: es el ÚNICO azar. La casilla es k = número de «derechas» (0..n), así que
P(k) = C(n,k) / 2^n. El riesgo (bajo, medio, alto) NO cambia las probabilidades: solo elige OTRA tabla de premios.

Premios en DÉCIMAS (`m10`): pago = apuesta × m10 / 10, entero exacto porque la apuesta es múltiplo de 10.
RTP(n, riesgo) = Σ C(n,k) · m10_k / (10 · 2^n). Las 9 tablas son parte de la especificación publicada (inmutables: otro
premio exige una versión nueva) y su RTP queda entre 98.98 % y 99.00 % (objetivo 99 %, docs/27).
"""

from fractions import Fraction
from math import comb
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict

from app.modules.game_engine.contract import Evaluation, Game, GameSpec, GameStatus, OutcomeProbability
from app.modules.game_engine.rng import SecureRng

GAME_ID = "plinko"
VARIANT_ID = "tablero_v1"
ROW_OPTIONS = (8, 12, 16)
RISKS = ("bajo", "medio", "alto")
MIN_BET, MAX_BET, BET_STEP = 100, 5_000, 10

TABLES: dict[tuple[int, str], tuple[int, ...]] = {
    (8, "bajo"): (56, 28, 13, 8, 5, 8, 13, 28, 56),
    (8, "medio"): (130, 38, 14, 6, 3, 6, 14, 38, 130),
    (8, "alto"): (289, 47, 11, 4, 2, 4, 11, 47, 289),
    (12, "bajo"): (102, 54, 31, 19, 11, 7, 5, 7, 11, 19, 31, 54, 102),
    (12, "medio"): (359, 127, 49, 20, 10, 5, 4, 5, 10, 20, 49, 127, 359),
    (12, "alto"): (1596, 276, 67, 19, 7, 3, 2, 3, 7, 19, 67, 276, 1596),
    (16, "bajo"): (168, 103, 59, 36, 23, 14, 10, 7, 5, 7, 10, 14, 23, 36, 59, 103, 168),
    (16, "medio"): (1118, 431, 162, 68, 29, 15, 8, 5, 3, 5, 8, 15, 29, 68, 162, 431, 1118),
    (16, "alto"): (8949, 1701, 381, 94, 30, 11, 5, 3, 2, 3, 5, 11, 30, 94, 381, 1701, 8949),
}


def probability(rows: int, bucket: int) -> Fraction:
    return Fraction(comb(rows, bucket), 2**rows)


def rtp(rows: int, risk: str) -> Fraction:
    table = TABLES[(rows, risk)]
    return sum((probability(rows, k) * Fraction(m10, 10) for k, m10 in enumerate(table)), Fraction(0))


def variance(rows: int, risk: str) -> Fraction:
    """Varianza del multiplicador (pago / apuesta)."""
    table = TABLES[(rows, risk)]
    second = sum((probability(rows, k) * Fraction(m10 * m10, 100) for k, m10 in enumerate(table)), Fraction(0))
    return second - rtp(rows, risk) ** 2


def stats(rows: int, risk: str) -> dict[str, Any]:
    table = TABLES[(rows, risk)]
    mean = rtp(rows, risk)
    above = sum((probability(rows, k) for k, m10 in enumerate(table) if m10 > 10), Fraction(0))
    var = variance(rows, risk)
    return {
        "rtp": str(mean),
        "rtp_percent": round(mean.numerator * 100 / mean.denominator, 4),
        "house_edge_percent": round(100 - mean.numerator * 100 / mean.denominator, 4),
        "std_dev": round((var.numerator / var.denominator) ** 0.5, 3),
        "above_bet_percent": round(above.numerator * 100 / above.denominator, 4),
        "max_multiplier_x10": max(table),
    }


class PlinkoParams(BaseModel):
    """Estricto: solo filas y riesgo de la lista cerrada."""

    model_config = ConfigDict(extra="forbid", frozen=True, strict=True)

    rows: Literal[8, 12, 16]
    risk: Literal["bajo", "medio", "alto"]


def _path(raw: dict[str, Any], rows: int) -> list[int]:
    path = raw.get("path")
    if (
        set(raw) != {"path"}
        or not isinstance(path, list)
        or len(path) != rows
        or any(isinstance(s, bool) or s not in (0, 1) for s in path)
    ):
        raise ValueError("recorrido de plinko invalido")
    return list(path)


class PlinkoGame(Game):
    def __init__(self) -> None:
        self.spec = GameSpec(
            game_id=GAME_ID,
            name="Plinko",
            game_version="1.0.0",
            variant_id=VARIANT_ID,
            rules_version="1.0.0",
            paytable_version="1.0.0",
            min_bet=MIN_BET,
            max_bet=MAX_BET,
            instant=True,
            status=GameStatus.AVAILABLE,
            description="Plinko de 8, 12 o 16 filas con tres niveles de riesgo; cada fila es 50/50.",
            math={
                "model": "cada fila 1/2 izquierda o derecha, independiente; casilla = numero de derechas",
                "unit": "multiplicador en decimas",
                "tables": {f"{r}:{k}": list(v) for (r, k), v in TABLES.items()},
                "rtp": {f"{r}:{k}": str(rtp(r, k)) for r, k in TABLES},
                "bet_step": BET_STEP,
            },
        )

    def parse_params(self, params: dict[str, Any]) -> BaseModel:
        return PlinkoParams(**params)

    def validate_bet(self, bet: int) -> None:
        if bet % BET_STEP:
            raise ValueError("la apuesta debe ser multiplo de 10")

    def draw(self, params: BaseModel, rng: SecureRng) -> dict[str, Any]:
        """Una decisión 50/50 por fila. No recibe apuesta, jugador, saldo ni historial."""
        if not isinstance(params, PlinkoParams):
            raise TypeError("parametros de otro juego")
        return {"path": [rng.randbelow(2) for _ in range(params.rows)]}

    def evaluate(self, params: BaseModel, raw: dict[str, Any]) -> Evaluation:
        if not isinstance(params, PlinkoParams):
            raise TypeError("parametros de otro juego")
        bucket = sum(_path(raw, params.rows))
        m10 = TABLES[(params.rows, params.risk)][bucket]
        outcome = "win" if m10 > 10 else "push" if m10 == 10 else "partial"
        return Evaluation(
            outcome=outcome,
            details={"bucket": bucket, "multiplier_x10": m10, "rows": params.rows, "risk": params.risk},
        )

    def payout(self, bet: int, params: BaseModel, evaluation: Evaluation) -> int:
        m10 = evaluation.details["multiplier_x10"]
        if bet % BET_STEP or isinstance(m10, bool) or not isinstance(m10, int):
            raise ValueError("apuesta o resultado incoherente")
        return bet * m10 // 10

    def outcomes(self, params: BaseModel) -> list[OutcomeProbability]:
        if not isinstance(params, PlinkoParams):
            raise TypeError("parametros de otro juego")
        n = params.rows
        return [
            OutcomeProbability(raw={"path": [1] * k + [0] * (n - k)}, probability=probability(n, k))
            for k in range(n + 1)
        ]

    def public_view(self, raw: dict[str, Any], evaluation: Evaluation) -> dict[str, Any]:
        return {"path": list(raw["path"]), "outcome": evaluation.outcome, **evaluation.details}

    def public_info(self) -> dict[str, Any]:
        return {
            "rows": list(ROW_OPTIONS),
            "risks": list(RISKS),
            "bet_step": BET_STEP,
            "tables": {f"{r}:{k}": list(v) for (r, k), v in TABLES.items()},
            "stats": {f"{r}:{k}": stats(r, k) for r, k in TABLES},
        }
