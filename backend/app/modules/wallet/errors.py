"""Errores del ledger. Nunca incluyen datos sensibles; `code` es estable y apto para respuestas de API."""


class LedgerError(Exception):
    code = "ledger_error"

    def __init__(self, message: str = "", *, code: str | None = None) -> None:
        super().__init__(message or self.code)
        if code:
            self.code = code


class WalletNotFound(LedgerError):
    code = "wallet_not_found"


class InsufficientFunds(LedgerError):
    code = "insufficient_funds"


class CapExceeded(LedgerError):
    code = "funds_cap_exceeded"


class InvalidPosting(LedgerError):
    code = "invalid_posting"


class IdempotencyConflict(LedgerError):
    """La misma clave de idempotencia se usó con una solicitud distinta."""

    code = "idempotency_conflict"


class NotEligible(LedgerError):
    code = "not_eligible"


class LedgerRejected(LedgerError):
    """La base de datos rechazó el asiento (restricción, disparador o permiso). Nada se guardó."""

    code = "ledger_rejected"


class WalletBusy(LedgerError):
    """Espera de bloqueo, interbloqueo o tiempo agotado tras reintentar con la misma clave. Reintentable."""

    code = "wallet_busy"


class BusinessRejection(LedgerError):
    """Regla económica que impide la operación (no es un fallo): no crea transacción y no consume enfriamientos."""

    code = "business_rejection"

    def __init__(
        self, message: str = "", *, code: str | None = None, reason: str | None = None, available_at: object = None
    ) -> None:
        super().__init__(message, code=code)
        self.reason = reason
        self.available_at = available_at  # datetime | None


class BonusCooldown(BusinessRejection):
    code = "bonus_cooldown"


class BonusNoHeadroom(BusinessRejection):
    code = "bonus_no_headroom"


class RechargeNotEligible(BusinessRejection):
    code = "recharge_not_eligible"


class NothingToRelease(BusinessRejection):
    code = "nothing_to_release"


class ReservationNotFound(BusinessRejection):
    code = "reservation_not_found"


class ReservationClosed(BusinessRejection):
    code = "reservation_closed"


class InvalidAmount(LedgerError):
    code = "invalid_amount"
