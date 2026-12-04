"""Errores del motor de juegos. `code` es estable y apto para respuestas de API; nunca incluyen datos internos."""


class GameEngineError(Exception):
    code = "game_error"
    status = 400

    def __init__(self, message: str = "", *, code: str | None = None) -> None:
        super().__init__(message or self.code)
        if code:
            self.code = code


class GameUnavailable(GameEngineError):
    code = "game_unavailable"
    status = 404


class InvalidBet(GameEngineError):
    code = "invalid_bet"
    status = 422


class RoundNotFound(GameEngineError):
    code = "round_not_found"
    status = 404


class RoundStateError(GameEngineError):
    code = "round_state_invalid"
    status = 409


class GameExecutionError(GameEngineError):
    """El código del juego falló al generar, evaluar o pagar: la ronda se reembolsa y se marca FAILED."""

    code = "game_failed"
    status = 500


class FairnessUnavailable(GameEngineError):
    """No se puede abrir o validar la semilla comprometida: se falla de forma segura (la ronda queda reservada y se reembolsa)."""

    code = "fairness_unavailable"
    status = 503


class SeedHasOpenRounds(GameEngineError):
    code = "seed_has_open_rounds"
    status = 409


class IllegalAction(GameEngineError):
    """La decisión no está permitida por las reglas en este momento."""

    code = "illegal_action"
    status = 422


class OpenRoundExists(GameEngineError):
    """Ya hay una partida abierta de ese juego: hay que terminarla (o recuperarla) antes de repartir otra."""

    code = "open_round_exists"
    status = 409

    def __init__(self, message: str = "", *, round_id: str | None = None) -> None:
        super().__init__(message)
        self.round_id = round_id
