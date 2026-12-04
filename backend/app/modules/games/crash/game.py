"""CRASH (juego `crash`, variante `curva_v1`). Módulo PURO: no conoce relojes, base de datos, billetera ni jugadores.

DISTRIBUCIÓN. Un único sorteo uniforme u en [0, N), N = 2^52, con el generador del motor (semilla comprometida):
    X = min( ⌊99·N / (N − u)⌋ , 100 000 )      (centésimas: 235 = 2.35×; tope 1 000.00×)
Para todo c entre 99 y 100 000:  P(X ≥ c) = ⌊99·N/c⌋ / N ≈ 0.99 / (c/100).
REGLA DE COBRO: un cobro en el multiplicador c tiene éxito si y solo si c ≤ X (mínimo 101 = 1.01×). Por eso el RTP de
CUALQUIER objetivo es c·⌊99·N/c⌋/(100·N): 99 % menos un error menor que 2⁻⁴⁰. La ronda queda decidida antes de empezar.

CURVA. El multiplicador es una función ENTERA del número de pasos de 50 ms:  M(n) = ⌊100 · 1.003^n⌋. La ronda «cae» en el
primer paso n con M(n) > X; el reloj es del SERVIDOR (lo aplica `app.modules.crash`). Pago = apuesta · c / 100 (entero
exacto: la apuesta es múltiplo de 100).

Una ronda tiene UNA sola acción de cierre: `CASHOUT:c` (cobro manual), `AUTO:a` (auto-cobro elegido al apostar), `MAX`
(llegó a 1 000×) o `CRASH`.
"""

from fractions import Fraction
from functools import cache
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from app.modules.game_engine.contract import Evaluation, GameSpec, GameStatus, InteractiveGame, InteractiveState
from app.modules.game_engine.rng import SecureRng

GAME_ID = "crash"
VARIANT_ID = "curva_v1"
N = 2**52
EDGE_NUMERATOR = 99  # centésimas: RTP objetivo 99 %
MIN_CASHOUT, MAX_X100 = 101, 100_000
MIN_BET, MAX_BET, BET_STEP = 100, 5_000, 100
TICK_MS = 50
GROWTH_NUM, GROWTH_DEN = 1003, 1000
COUNTDOWN_MS = 3_000
GRACE_MS = 2_000  # una pérdida (o un auto-cobro) solo se registra pasado este margen (ver app.modules.crash)


def crash_point(u: int) -> int:
    if not 0 <= u < N:
        raise ValueError("sorteo fuera de rango")
    return min(EDGE_NUMERATOR * N // (N - u), MAX_X100)


def p_reach(c: int) -> Fraction:
    """P(X ≥ c) exacta para 99 ≤ c ≤ 100 000."""
    if not EDGE_NUMERATOR <= c <= MAX_X100:
        raise ValueError("multiplicador fuera de rango")
    return Fraction(EDGE_NUMERATOR * N // c, N)


def target_math(c: int) -> dict[str, Any]:
    p = p_reach(c)
    mult = Fraction(c, 100)
    mean = p * mult
    var = p * mult * mult - mean * mean
    return {
        "target_x100": c,
        "win_probability": str(p),
        "win_percent": round(p.numerator * 100 / p.denominator, 6),
        "rtp_percent": round(mean.numerator * 100 / mean.denominator, 6),
        "std_dev": round((var.numerator / var.denominator) ** 0.5, 3),
    }


@cache
def curve() -> tuple[int, ...]:
    """M(n) para n = 0.. hasta superar el tope. Aritmética entera exacta (sin coma flotante)."""
    values = []
    num, den = 100, 1
    while True:
        values.append(num // den)
        if values[-1] > MAX_X100:
            return tuple(values)
        num *= GROWTH_NUM
        den *= GROWTH_DEN


def multiplier_at(elapsed_ms: int) -> int:
    values = curve()
    return values[min(max(elapsed_ms, 0) // TICK_MS, len(values) - 1)]


def first_tick(predicate_value: int, *, strictly_above: bool) -> int:
    """Primer paso n con M(n) ≥ valor (o > valor)."""
    values = curve()
    low, high = 0, len(values) - 1
    while low < high:
        mid = (low + high) // 2
        if values[mid] > predicate_value or (not strictly_above and values[mid] == predicate_value):
            high = mid
        else:
            low = mid + 1
    return low


def crash_ms(x: int) -> int:
    """Instante (desde el despegue) en que cae una ronda con punto X: primer paso con M(n) > X."""
    return first_tick(x, strictly_above=True) * TICK_MS


def closing(x: int, auto: int | None) -> tuple[str, int]:
    """Cómo y CUÁNDO se cierra sola una ronda si el jugador no cobra: (acción, milisegundos desde el despegue)."""
    if auto is not None and auto <= x:
        return f"AUTO:{auto}", first_tick(auto, strictly_above=False) * TICK_MS
    if x >= MAX_X100:
        return "MAX", first_tick(MAX_X100, strictly_above=False) * TICK_MS
    return "CRASH", crash_ms(x)


class CrashParams(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, strict=True)

    auto_cashout_x100: int | None = Field(default=None, ge=MIN_CASHOUT, le=MAX_X100)


class CrashState(InteractiveState):
    def __init__(self, bet: int, auto: int | None, x: int) -> None:
        self.bet = bet
        self.auto = auto
        self.x = x
        self.action: str | None = None

    @property
    def finished(self) -> bool:
        return self.action is not None

    @property
    def legal_actions(self) -> list[str]:
        return []  # el cobro lo decide el servidor con SU reloj: no hay una lista que el cliente pueda elegir

    @property
    def actions(self) -> list[str]:
        return [self.action] if self.action else []

    @property
    def wagers(self) -> list[tuple[str, int, int]]:
        return []

    def accepts(self, action: str, *, auto: bool) -> bool:
        if self.finished:
            return False
        try:
            self.cashed_at(action)  # solo se acepta un cierre posible para ESTE punto de caída
        except ValueError:
            return False
        return True

    def abandon_action(self) -> str | None:
        return None  # un abandono lo resuelve el servicio de Crash con el reloj del servidor

    def cashed_at(self, action: str) -> int:
        """Multiplicador (centésimas) al que se cobra con esa acción, o 0 si es una caída. Valida la coherencia."""
        if self.auto is not None and self.auto <= self.x:
            if action == f"AUTO:{self.auto}":
                return self.auto
            if action.startswith("CASHOUT:"):
                value = int(action[8:])
                if MIN_CASHOUT <= value < self.auto:
                    return value
        elif action == "MAX" and self.x >= MAX_X100:
            return MAX_X100
        elif action == "CRASH" and self.x < MAX_X100:
            return 0
        elif action.startswith("CASHOUT:"):
            value = int(action[8:])
            if MIN_CASHOUT <= value <= self.x and (self.auto is None or value < self.auto):
                return value
        raise ValueError("cierre incoherente con la ronda")

    def apply(self, action: str) -> None:
        if self.finished:
            raise ValueError("la ronda ya termino")
        self.cashed_at(action)
        self.action = action

    def total_wagered(self) -> int:
        return self.bet

    def gross_payout(self) -> int:
        if self.action is None:
            raise ValueError("la ronda no ha terminado")
        return self.bet * self.cashed_at(self.action) // 100

    def transcript(self) -> dict[str, Any]:
        """Solo con la ronda cerrada: entonces (y solo entonces) se conoce el punto de caída."""
        if self.action is None:
            raise ValueError("la ronda no ha terminado")
        cashed = self.cashed_at(self.action)
        kind = self.action.split(":")[0]
        return {
            "crash_x100": self.x,
            "auto_cashout_x100": self.auto,
            "close": {"CASHOUT": "manual", "AUTO": "auto", "MAX": "max", "CRASH": "crash"}[kind],
            "cashed_x100": cashed or None,
        }

    def evaluation_details(self, raw: dict[str, Any]) -> dict[str, Any]:
        return {k: raw[k] for k in ("crash_x100", "close", "cashed_x100")}

    def public_view(self) -> dict[str, Any]:
        if self.finished:
            return {**self.transcript(), "phase": "finished"}
        return {"phase": "playing", "auto_cashout_x100": self.auto}  # NUNCA el punto de caída


class CrashGame(InteractiveGame):
    timed = True  # su cierre depende del reloj del servidor: lo lleva app.modules.crash

    def __init__(self) -> None:
        self.spec = GameSpec(
            game_id=GAME_ID,
            name="Crash",
            game_version="1.0.0",
            variant_id=VARIANT_ID,
            rules_version="1.0.0",
            paytable_version="1.0.0",
            min_bet=MIN_BET,
            max_bet=MAX_BET,
            instant=False,
            status=GameStatus.AVAILABLE,
            description="Cobra antes de que la curva caiga. La caída se decide antes de despegar.",
            math={
                "n": str(N),
                "crash_point": "min(floor(99*N/(N-u)), 100000), u uniforme en [0,N)",
                "cashout_rule": "un cobro en c tiene exito si y solo si c <= X; c >= 101",
                "curve": "floor(100 * (1003/1000)^n), n = ms // 50",
                "countdown_ms": COUNTDOWN_MS,
                "grace_ms": GRACE_MS,
                "bet_step": BET_STEP,
            },
        )

    def parse_params(self, params: dict[str, Any]) -> BaseModel:
        return CrashParams(**params)

    def validate_bet(self, bet: int) -> None:
        if bet % BET_STEP:
            raise ValueError("la apuesta debe ser multiplo de 100")

    def new_shoe(self, params: BaseModel, rng: SecureRng) -> list[int]:
        return [crash_point(rng.randbelow(N))]

    def replay(self, params: BaseModel, shoe: list[int], bet: int, actions: list[str]) -> InteractiveState:
        if not isinstance(params, CrashParams):
            raise TypeError("parametros de otro juego")
        state = CrashState(bet, params.auto_cashout_x100, shoe[0])
        for action in actions:
            state.apply(action)
        return state

    def public_view(self, raw: dict[str, Any], evaluation: Evaluation) -> dict[str, Any]:
        return {**raw, "phase": "finished", "outcome": evaluation.outcome}

    def public_info(self) -> dict[str, Any]:
        return {
            "rtp_percent": 99.0,
            "min_cashout_x100": MIN_CASHOUT,
            "max_x100": MAX_X100,
            "bet_step": BET_STEP,
            "countdown_ms": COUNTDOWN_MS,
            "tick_ms": TICK_MS,
            "growth": GROWTH_NUM / GROWTH_DEN,
            "instant_crash_percent": round(100 - float(p_reach(MIN_CASHOUT)) * 100, 4),
            "targets": [target_math(c) for c in (101, 120, 150, 200, 300, 500, 1_000, 5_000, 10_000, 100_000)],
        }
