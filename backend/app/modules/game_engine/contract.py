"""Contrato común de los juegos (H3). Un juego es un módulo independiente que describe SU matemática y sus reglas; el motor
se ocupa de todo lo demás (apuestas, billetera, rondas, estados, auditoría).

Separación de responsabilidades (cada paso es una función distinta y probable por separado):
  parse_params  -> validación estricta de los parámetros de la apuesta (nunca confía en el cliente)
  draw          -> ÚNICO paso que consume aleatoriedad; recibe SOLO los parámetros y el RNG (no conoce al jugador,
                   su saldo ni su historial: la imparcialidad queda garantizada por la propia firma)
  evaluate      -> pura y determinista: clasifica el resultado crudo
  payout        -> pura y determinista, aritmética ENTERA exacta: pago bruto en créditos
  outcomes      -> distribución exacta (Fraction) para calcular RTP, varianza, etc. y comprobar al publicar

Definiciones (docs/19 §Modelo matemático): pago bruto = créditos que se devuelven al jugador (incluye la apuesta);
ganancia neta = pago bruto - apuesta; RTP = E[pago bruto] / apuesta; ventaja de la casa = 1 - RTP.
"""

import hashlib
import json
import re
from abc import ABC, abstractmethod
from enum import StrEnum
from fractions import Fraction
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.modules.game_engine.rng import SecureRng

_ID = re.compile(r"^[a-z][a-z0-9_]{2,31}$")
_VER = re.compile(r"^[0-9]{1,3}\.[0-9]{1,3}\.[0-9]{1,3}$")


class GameStatus(StrEnum):
    AVAILABLE = "available"
    DISABLED = "disabled"
    TEST_ONLY = "test_only"  # herramienta de prueba del motor: nunca aparece en el catálogo público


class GameSpec(BaseModel):
    """Especificación INMUTABLE de una variante con una versión de reglas y de tabla de pagos."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    game_id: str
    name: str = Field(min_length=1, max_length=60)
    game_version: str
    variant_id: str
    rules_version: str
    paytable_version: str
    min_bet: int = Field(ge=1)
    max_bet: int = Field(ge=1)
    instant: bool = True  # True: se resuelve en la misma petición; False: rondas con pasos (futuros juegos)
    status: GameStatus = GameStatus.DISABLED
    description: str = Field(default="", max_length=400)
    math: dict[str, Any] = Field(default_factory=dict)  # configuración matemática y tabla de pagos (JSON puro)

    @field_validator("game_id", "variant_id")
    @classmethod
    def _ids(cls, v: str) -> str:
        if not _ID.fullmatch(v):
            raise ValueError("identificador inválido")
        return v

    @field_validator("game_version", "rules_version", "paytable_version")
    @classmethod
    def _versions(cls, v: str) -> str:
        if not _VER.fullmatch(v):
            raise ValueError("versión inválida (se espera X.Y.Z)")
        return v

    @field_validator("max_bet")
    @classmethod
    def _limits(cls, v: int, info: Any) -> int:
        if "min_bet" in info.data and v < info.data["min_bet"]:
            raise ValueError("max_bet no puede ser menor que min_bet")
        return v

    @property
    def key(self) -> tuple[str, str, str, str, str]:
        return (self.game_id, self.variant_id, self.game_version, self.rules_version, self.paytable_version)

    def canonical_json(self) -> bytes:
        """Forma canónica de la especificación PUBLICABLE (sin `status`: la disponibilidad es mutable y vive aparte)."""
        data = self.model_dump(mode="json", exclude={"status"})
        return json.dumps(data, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")

    def spec_hash(self) -> bytes:
        return hashlib.sha256(self.canonical_json()).digest()


class Evaluation(BaseModel):
    """Resultado clasificado de una ronda (serializable y verificable)."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    outcome: str = Field(min_length=1, max_length=40)  # etiqueta estable: p. ej. "win", "lose", "push"
    details: dict[str, Any] = Field(default_factory=dict)


class OutcomeProbability(BaseModel):
    """Un resultado crudo posible con su probabilidad EXACTA."""

    model_config = ConfigDict(frozen=True, arbitrary_types_allowed=True)

    raw: dict[str, Any]
    probability: Fraction


class Game(ABC):
    """Contrato que implementa cada juego. No debe importar billetera, ledger, auditoría ni la base de datos."""

    spec: GameSpec
    managed: bool = False  # True: sus rondas las lleva un servicio propio (póker); los endpoints genéricos no pueden
    interactive: bool = False  # True solo en los juegos con decisiones del jugador (InteractiveGame)

    def validate_bet(self, bet: int) -> None:
        """Reglas del importe propias del juego (p. ej. cantidades pares). Lanza ValueError si no es válido."""
        return None

    def validate_stake(self, bet: int, params: BaseModel) -> None:
        """Coherencia entre el importe total y los parámetros ya validados (p. ej. varias apuestas en una ronda)."""
        self.validate_bet(bet)

    @abstractmethod
    def parse_params(self, params: dict[str, Any]) -> BaseModel:
        """Valida y normaliza los parámetros de la apuesta (modelos estrictos, `extra='forbid'`)."""

    @abstractmethod
    def draw(self, params: BaseModel, rng: SecureRng) -> dict[str, Any]:
        """Genera el resultado crudo. Es el ÚNICO lugar donde se consume aleatoriedad."""

    @abstractmethod
    def evaluate(self, params: BaseModel, raw: dict[str, Any]) -> Evaluation:
        """Clasifica el resultado crudo (determinista y pura)."""

    @abstractmethod
    def payout(self, bet: int, params: BaseModel, evaluation: Evaluation) -> int:
        """Pago BRUTO en créditos enteros (incluye la devolución de la apuesta cuando corresponda)."""

    @abstractmethod
    def outcomes(self, params: BaseModel) -> list[OutcomeProbability]:
        """Distribución exacta de resultados crudos (las probabilidades suman exactamente 1)."""

    def public_info(self) -> dict[str, Any]:
        """Datos PÚBLICOS y estáticos de las reglas para la interfaz (tabla de pagos, formas de ganar…). Por defecto, ninguno."""
        return {}

    def public_view(self, raw: dict[str, Any], evaluation: Evaluation) -> dict[str, Any]:
        """Lo que se puede mostrar al jugador. Nunca incluye nada del generador (no existe estado que mostrar)."""
        return {"outcome": evaluation.outcome, "result": raw, "details": evaluation.details}


class InteractiveState(ABC):
    """Estado de una ronda con decisiones: se RECONSTRUYE siempre a partir de la baraja (determinada por la semilla
    comprometida) y de la lista de acciones del jugador. No hay estado oculto guardado: todo es reproducible."""

    @property
    @abstractmethod
    def finished(self) -> bool: ...

    @property
    @abstractmethod
    def legal_actions(self) -> list[str]:
        """Acciones permitidas por las REGLAS (la billetera puede restringirlas por falta de saldo)."""

    @property
    @abstractmethod
    def actions(self) -> list[str]: ...

    @property
    @abstractmethod
    def wagers(self) -> list[tuple[str, int, int]]:
        """Apuestas ADICIONALES generadas hasta ahora, en orden: (tipo, índice de mano, importe)."""

    @abstractmethod
    def apply(self, action: str) -> None:
        """Aplica una acción legal; lanza ValueError si no lo es."""

    @abstractmethod
    def total_wagered(self) -> int: ...

    @abstractmethod
    def gross_payout(self) -> int:
        """Pago bruto TOTAL (solo si terminó)."""

    @abstractmethod
    def transcript(self) -> dict[str, Any]:
        """Resultado completo y verificable (solo si terminó)."""

    @abstractmethod
    def public_view(self) -> dict[str, Any]:
        """Lo que puede ver el jugador AHORA: nunca cartas ocultas ni futuras."""

    @abstractmethod
    def evaluation_details(self, raw: dict[str, Any]) -> dict[str, Any]:
        """Resumen estable del resultado (`raw` = transcript) que se guarda en la evaluación de la ronda."""

    @abstractmethod
    def abandon_action(self) -> str | None:
        """La acción que aplica el SISTEMA a una partida abandonada (nunca un reembolso por ir perdiendo)."""

    def accepts(self, action: str, *, auto: bool) -> bool:
        return action in self.legal_actions or (auto and action == self.abandon_action())


class InteractiveGame(Game):
    """Juego con varios pasos del jugador. El motor guarda la lista de acciones; la baraja sale del flujo comprometido (D-06)."""

    interactive = True
    timed: bool = False  # True: el cierre depende del reloj del servidor (Crash)

    def required_balance(self, bet: int) -> int:
        """Saldo disponible mínimo para EMPEZAR (p. ej. el ante y lo que costará igualar). Solo se reserva `bet`."""
        return bet

    @abstractmethod
    def new_shoe(self, params: BaseModel, rng: SecureRng) -> list[int]:
        """Único punto aleatorio: baraja completa (con el SecureRng del motor)."""

    @abstractmethod
    def replay(self, params: BaseModel, shoe: list[int], bet: int, actions: list[str]) -> InteractiveState: ...

    # Los métodos de una sola tirada no aplican a un juego interactivo.
    def draw(self, params: BaseModel, rng: SecureRng) -> dict[str, Any]:
        raise NotImplementedError("juego interactivo: usa new_shoe y replay")

    def evaluate(self, params: BaseModel, raw: dict[str, Any]) -> Evaluation:
        raise NotImplementedError("juego interactivo: usa replay")

    def payout(self, bet: int, params: BaseModel, evaluation: Evaluation) -> int:
        raise NotImplementedError("juego interactivo: usa replay")

    def outcomes(self, params: BaseModel) -> list[OutcomeProbability]:
        raise NotImplementedError("juego interactivo: la distribución depende de las decisiones")
