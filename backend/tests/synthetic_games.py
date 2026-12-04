"""JUEGOS SINTÉTICOS DE PRUEBA del motor (H3). NO son juegos del casino: viven solo en `tests/`, tienen estado TEST_ONLY y no
forman parte del catálogo público ni de ningún despliegue. Su única finalidad es ejercitar el contrato, la aleatoriedad, la
evaluación, los pagos, la liquidación, la auditoría y la recuperación del motor.

También se incluyen fuentes de entropía GUIONIZADAS (para pruebas deterministas) y juegos defectuosos o «tramposos» que sirven
para comprobar que las pruebas DETECTAN errores (mutaciones). Nada de esto es importable desde `app`.
"""

from fractions import Fraction
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from app.modules.game_engine.contract import Evaluation, Game, GameSpec, GameStatus, OutcomeProbability
from app.modules.game_engine.rng import SecureRng


class ScriptedEntropy:
    """Entrega bytes predefinidos en orden. SOLO para pruebas deterministas (no existe en la aplicación)."""

    name = "scripted"

    def __init__(self, data: bytes = b"", *, cycle: bool = False) -> None:
        self._data = bytearray(data)
        self._cycle = bytes(data)
        self._pos = 0
        self.calls: list[int] = []
        self.cycle = cycle

    def read(self, n: int) -> bytes:
        self.calls.append(n)
        if self.cycle:
            out = bytes(self._cycle[(self._pos + i) % len(self._cycle)] for i in range(n))
            self._pos += n
            return out
        if self._pos + n > len(self._data):
            raise AssertionError("la fuente guionizada se quedó sin bytes")
        out = bytes(self._data[self._pos : self._pos + n])
        self._pos += n
        return out


def scripted_rng(*values: int, width: int = 1) -> SecureRng:
    """RNG que devuelve exactamente estos valores en bruto (cada uno con `width` bytes)."""
    return SecureRng(ScriptedEntropy(b"".join(v.to_bytes(width, "big") for v in values)))


# ------------------------------------------------------------------------------------------------ umbral uniforme
class ThresholdParams(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, strict=True)
    target: int = Field(ge=1, le=99)  # gana si el número sorteado (0..99) es < target


class UniformThreshold(Game):
    """Sorteo uniforme de 0..99; gana si sale < `target`. Pago bruto = suelo(apuesta * RTP * 100 / target) (redondeo
    hacia la casa, documentado). Con RTP nominal 99/100. Es la estructura del futuro juego de Dados, SIN serlo."""

    N = 100
    RTP_NUM, RTP_DEN = 99, 100

    def __init__(
        self,
        *,
        rules: str = "1.0.0",
        paytable: str = "1.0.0",
        status: GameStatus = GameStatus.TEST_ONLY,
        game_id: str = "test_threshold",
    ) -> None:
        self.spec = GameSpec(
            game_id=game_id, name="Prueba: umbral uniforme", game_version="1.0.0", variant_id="n100",
            rules_version=rules, paytable_version=paytable, min_bet=10, max_bet=1000, instant=True, status=status,
            description="Herramienta de prueba del motor. No es un juego.",
            math={"n": self.N, "rtp_nominal": f"{self.RTP_NUM}/{self.RTP_DEN}", "rounding": "floor"},
        )  # fmt: skip

    def parse_params(self, params: dict[str, Any]) -> BaseModel:
        return ThresholdParams(**params)

    def draw(self, params: BaseModel, rng: SecureRng) -> dict[str, Any]:
        return {"n": rng.randbelow(self.N)}

    def evaluate(self, params: BaseModel, raw: dict[str, Any]) -> Evaluation:
        assert isinstance(params, ThresholdParams)
        return Evaluation(outcome="win" if raw["n"] < params.target else "lose")

    def payout(self, bet: int, params: BaseModel, evaluation: Evaluation) -> int:
        assert isinstance(params, ThresholdParams)
        if evaluation.outcome != "win":
            return 0
        return (bet * self.RTP_NUM * self.N) // (self.RTP_DEN * params.target)

    def outcomes(self, params: BaseModel) -> list[OutcomeProbability]:
        return [OutcomeProbability(raw={"n": n}, probability=Fraction(1, self.N)) for n in range(self.N)]


# ------------------------------------------------------------------------------------------------ rueda con pesos
class NoParams(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class Wheel(Game):
    """Rueda con pesos enteros y tabla de pagos versionada. Tiene EMPATE (devolución de la apuesta)."""

    def __init__(
        self,
        *,
        paytable: str = "1.0.0",
        big: tuple[int, int] = (5, 1),
        rules: str = "1.0.0",
        game_id: str = "test_wheel",
    ) -> None:
        # (peso, multiplicador numerador, multiplicador denominador)
        self.table = [("lose", 55, 0, 1), ("push", 20, 1, 1), ("small", 20, 2, 1), ("big", 5, big[0], big[1])]
        self.spec = GameSpec(
            game_id=game_id, name="Prueba: rueda", game_version="1.0.0", variant_id="w100", rules_version=rules,
            paytable_version=paytable, min_bet=10, max_bet=5000, instant=True, status=GameStatus.TEST_ONLY,
            description="Herramienta de prueba del motor. No es un juego.",
            math={"table": [{"name": n, "weight": w, "mult": f"{a}/{b}"} for n, w, a, b in self.table]},
        )  # fmt: skip

    def parse_params(self, params: dict[str, Any]) -> BaseModel:
        return NoParams(**params)

    def draw(self, params: BaseModel, rng: SecureRng) -> dict[str, Any]:
        return {"slot": rng.weighted_index([w for _n, w, _a, _b in self.table])}

    def evaluate(self, params: BaseModel, raw: dict[str, Any]) -> Evaluation:
        return Evaluation(outcome=self.table[raw["slot"]][0])

    def payout(self, bet: int, params: BaseModel, evaluation: Evaluation) -> int:
        for name, _w, a, b in self.table:
            if name == evaluation.outcome:
                return (bet * a) // b
        raise ValueError("resultado desconocido")

    def outcomes(self, params: BaseModel) -> list[OutcomeProbability]:
        total = sum(w for _n, w, _a, _b in self.table)
        return [
            OutcomeProbability(raw={"slot": i}, probability=Fraction(w, total))
            for i, (_n, w, _a, _b) in enumerate(self.table)
        ]


# ------------------------------------------------------------------------------------------------ juego con pasos (no instantáneo)
class Deferred(UniformThreshold):
    """Igual que el umbral, pero NO instantáneo: la ronda queda RESERVED hasta que alguien la resuelve (recuperación)."""

    def __init__(self) -> None:
        super().__init__(game_id="test_deferred")
        self.spec = self.spec.model_copy(update={"instant": False, "name": "Prueba: con pasos"})


# ------------------------------------------------------------------------------------------------ juegos defectuosos (mutaciones)
class Broken(UniformThreshold):
    """Falla al generar el resultado: la ronda debe reembolsarse y quedar FAILED sin créditos atrapados."""

    def __init__(self) -> None:
        super().__init__(game_id="test_broken")

    def draw(self, params: BaseModel, rng: SecureRng) -> dict[str, Any]:
        raise RuntimeError("fallo simulado del juego")


class BadPayout(UniformThreshold):
    """Intenta pagar un importe inválido (negativo): el motor debe rechazarlo, reembolsar y marcar FAILED."""

    def __init__(self) -> None:
        super().__init__(game_id="test_badpayout")

    def payout(self, bet: int, params: BaseModel, evaluation: Evaluation) -> int:
        return -1


class Whale(UniformThreshold):
    """Siempre gana con un premio enorme (para probar el desbordamiento hacia el excedente)."""

    def __init__(self, multiplier: int = 5000) -> None:
        super().__init__(game_id="test_whale")
        self._mult = multiplier

    def evaluate(self, params: BaseModel, raw: dict[str, Any]) -> Evaluation:
        return Evaluation(outcome="win")

    def payout(self, bet: int, params: BaseModel, evaluation: Evaluation) -> int:
        return bet * self._mult


class Adaptive(UniformThreshold):
    """MUTACIÓN: ajusta dinámicamente la probabilidad tras una racha de pérdidas («pity timer»). Está prohibido en el
    motor; las pruebas de imparcialidad deben DETECTARLO."""

    def __init__(self) -> None:
        super().__init__(game_id="test_adaptive")
        self.losses = 0

    def draw(self, params: BaseModel, rng: SecureRng) -> dict[str, Any]:
        n = rng.randbelow(self.N)
        if self.losses >= 3:  # tras 3 derrotas seguidas, se «ayuda» al jugador
            n = n // 2
        assert isinstance(params, ThresholdParams)
        self.losses = 0 if n < params.target else self.losses + 1
        return {"n": n}
