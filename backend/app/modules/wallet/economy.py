"""Reglas económicas PURAS (sin base de datos): holgura, reparto de premios, liberación, bono y recarga.

Son las reglas aprobadas (docs/06, D-08, D-15, D-18, D-20). Las usan el servicio (con el monedero bloqueado) y las
pruebas unitarias; PostgreSQL las vuelve a exigir al confirmar (`ledger_grammar`). Todo en créditos enteros.
"""

from dataclasses import dataclass
from datetime import datetime, timedelta

from app.modules.wallet.constants import DAILY_BONUS, FUNDS_CAP, RECOVERY_TOPUP

BONUS_COOLDOWN = timedelta(hours=24)
RECHARGE_COOLDOWN = timedelta(hours=12)
RECHARGE_WINDOW = timedelta(days=7)
RECHARGE_MAX_IN_WINDOW = 3


def headroom(available: int, reserved: int) -> int:
    """Espacio libre bajo el tope de fondos jugables (A + R <= 1,000,000)."""
    return FUNDS_CAP - (available + reserved)


def split_prize(prize: int, headroom_after_release: int) -> tuple[int, int]:
    """Reparte un premio ÍNTEGRO: primero al disponible hasta la holgura y el resto al excedente."""
    if prize < 0 or headroom_after_release < 0:
        raise ValueError("premio y holgura no pueden ser negativos")
    to_available = min(prize, headroom_after_release)
    return to_available, prize - to_available


def max_release(surplus: int, available: int, reserved: int) -> int:
    """min(excedente, 1,000,000 - disponible - reservado); nunca negativo."""
    return max(0, min(surplus, headroom(available, reserved)))


def net_worth(available: int, reserved: int, surplus: int) -> int:
    return available + reserved + surplus


@dataclass(frozen=True)
class BonusStatus:
    eligible: bool
    reason: str | None  # None | 'cooldown' | 'no_headroom'
    available_at: datetime | None  # fin del enfriamiento (si lo hay)


def bonus_status(last_claim: datetime | None, now: datetime, available: int, reserved: int) -> BonusStatus:
    """Bono diario: 24 h desde el último cobro EXITOSO y holgura suficiente. Un rechazo no consume nada."""
    if last_claim is not None and now - last_claim < BONUS_COOLDOWN:
        return BonusStatus(False, "cooldown", last_claim + BONUS_COOLDOWN)
    if headroom(available, reserved) < DAILY_BONUS:
        return BonusStatus(False, "no_headroom", None)
    return BonusStatus(True, None, None)


@dataclass(frozen=True)
class RechargeStatus:
    eligible: bool
    reason: str | None  # None | 'has_funds' | 'open_bets' | 'cooldown' | 'weekly_limit'
    available_at: datetime | None
    used_in_window: int


def recharge_status(
    available: int,
    reserved: int,
    surplus: int,
    open_reservations: int,
    recent_topups: list[datetime],  # recargas EXITOSAS, cualquier orden
    now: datetime,
) -> RechargeStatus:
    """Recarga de 5,000: A+R+S = 0, sin apuestas abiertas, 12 h entre recargas y 3 por 7 días móviles."""
    in_window = sorted((t for t in recent_topups if now - t < RECHARGE_WINDOW), reverse=True)
    wait_until: datetime | None = None
    if in_window and now - in_window[0] < RECHARGE_COOLDOWN:
        wait_until = in_window[0] + RECHARGE_COOLDOWN
    weekly: datetime | None = None
    if len(in_window) >= RECHARGE_MAX_IN_WINDOW:
        weekly = in_window[RECHARGE_MAX_IN_WINDOW - 1] + RECHARGE_WINDOW  # cuando sale la más antigua de las tres
    if net_worth(available, reserved, surplus) != 0:
        return RechargeStatus(False, "has_funds", None, len(in_window))
    if open_reservations > 0:
        return RechargeStatus(False, "open_bets", None, len(in_window))
    if weekly is not None:
        return RechargeStatus(False, "weekly_limit", max(weekly, wait_until or weekly), len(in_window))
    if wait_until is not None:
        return RechargeStatus(False, "cooldown", wait_until, len(in_window))
    return RechargeStatus(True, None, None, len(in_window))


__all__ = [
    "BONUS_COOLDOWN",
    "RECHARGE_COOLDOWN",
    "RECHARGE_MAX_IN_WINDOW",
    "RECHARGE_WINDOW",
    "RECOVERY_TOPUP",
    "BonusStatus",
    "RechargeStatus",
    "bonus_status",
    "headroom",
    "max_release",
    "net_worth",
    "recharge_status",
    "split_prize",
]
