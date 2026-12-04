"""Esquemas de entrada y salida. Entrada estricta: sin campos extra, longitudes acotadas."""

from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field


class In(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=False, frozen=True)


class RegisterIn(In):
    email: str = Field(min_length=3, max_length=254)
    alias: str = Field(min_length=1, max_length=40)
    password: str = Field(min_length=1, max_length=256)
    age_confirmed: bool


class EmailIn(In):
    email: str = Field(min_length=3, max_length=254)


class TokenIn(In):
    token: str = Field(min_length=20, max_length=200)


class RegisterOut(BaseModel):
    message: str
    state: str | None = None  # "ok" cuando la cuenta queda creada y con la sesión iniciada
    csrf_token: str | None = None


class LoginIn(In):
    email: str = Field(min_length=3, max_length=254)
    password: str = Field(min_length=1, max_length=256)


class ResetIn(In):
    token: str = Field(min_length=20, max_length=200)
    new_password: str = Field(min_length=1, max_length=256)


class ChangePasswordIn(In):
    current_password: str = Field(min_length=1, max_length=256)
    new_password: str = Field(min_length=1, max_length=256)


class CodeIn(In):
    code: str = Field(min_length=6, max_length=32)


class ProfileIn(In):
    alias: str | None = Field(default=None, min_length=1, max_length=40)
    avatar_key: str | None = Field(default=None, min_length=1, max_length=20)


class Message(BaseModel):
    message: str


class SessionInfo(BaseModel):
    id: str
    current: bool
    created_at: datetime
    last_seen_at: datetime
    expires_at: datetime
    ip: str | None
    user_agent: str | None
    auth_level: str


class MfaStatus(BaseModel):
    enrolled: bool  # tiene al menos un método (TOTP o llave WebAuthn)
    required: bool
    totp: bool
    webauthn: int  # número de llaves activas
    recovery_codes_left: int


class MeOut(BaseModel):
    id: str
    email: str
    alias: str
    avatar_key: str
    status: str
    roles: list[str]
    permissions: list[str]
    email_verified: bool
    age_confirmed_at: datetime
    mfa: MfaStatus
    auth_level: str
    session_expires_at: datetime
    csrf_token: str


class LoginOut(BaseModel):
    state: str
    csrf_token: str


class EnrollOut(BaseModel):
    qr_data_uri: (
        str  # QR generado localmente (SVG en data URI); contiene el secreto: solo se entrega a quien se configura
    )
    secret: str  # la interfaz lo oculta hasta que la persona pida la entrada manual


class ConfirmOut(BaseModel):
    recovery_codes: list[str]  # vacío si ya tenía códigos de otro método
    csrf_token: str | None = None
    state: str


class WebauthnCredentialIn(In):
    """El objeto `credential` es el que produce el navegador (navigator.credentials); py_webauthn lo valida."""

    credential: dict[str, Any]


class WebauthnRegisterIn(WebauthnCredentialIn):
    name: str = Field(min_length=1, max_length=40)


class WebauthnCredentialOut(BaseModel):
    id: str
    name: str
    created_at: datetime
    last_used_at: datetime | None
    user_verified: bool
    backed_up: bool
    transports: list[str]


class AdminUserOut(BaseModel):
    id: str
    email: str
    alias: str | None
    status: str
    roles: list[str]
    email_verified: bool
    mfa_enrolled: bool
    created_at: datetime
    last_login_at: datetime | None


class AdminUsersOut(BaseModel):
    users: list[AdminUserOut]
    next_cursor: str | None


class AuditStreamOut(BaseModel):
    stream_id: str
    ok: bool
    events: int
    first_bad_seq: int | None
    reason: str | None


class AuditVerifyOut(BaseModel):
    ok: bool
    streams: list[AuditStreamOut]
    checkpoints_ok: bool
    checkpoints_reason: str | None


# ------------------------------------------------------------------------------------------------ billetera (H2)
class WalletBalancesOut(BaseModel):
    available: int
    reserved: int
    surplus: int
    net_worth: int


class BonusStateOut(BaseModel):
    amount: int
    eligible: bool
    reason: str | None  # None | cooldown | no_headroom
    available_at: datetime | None


class RechargeStateOut(BaseModel):
    amount: int
    eligible: bool
    reason: str | None  # None | has_funds | open_bets | cooldown | weekly_limit
    available_at: datetime | None
    used_in_window: int
    max_in_window: int
    cooldown_hours: int


class WalletOut(WalletBalancesOut):
    funds_cap: int
    headroom: int
    max_release: int
    open_reservations: int
    version: int
    server_time: datetime
    bonus: BonusStateOut
    recharge: RechargeStateOut


class OperationOut(BaseModel):
    transaction_id: str
    type: str
    replayed: bool
    amount: int  # créditos que entraron al disponible por esta operación (calculados por el servidor)
    wallet: WalletBalancesOut


class DeltaOut(BaseModel):
    available: int
    reserved: int
    surplus: int


class MovementOut(BaseModel):
    id: str
    seq: int
    type: str
    created_at: datetime
    reservation_id: str | None
    delta: DeltaOut
    after: DeltaOut


class HistoryOut(BaseModel):
    items: list[MovementOut]
    next_before: int | None


class StatsOut(BaseModel):
    transactions: int
    bonuses_claimed: int
    recharges_used: int
    surplus_releases: int
    refunds: int
    total_reserved: int
    bets_settled_won: int
    bets_settled_lost: int
    total_staked_settled: int
    total_paid_out: int
    net_result: int
    surplus_from_prizes: int
    surplus_released: int


class RankingRowOut(BaseModel):
    rank: int
    alias: str
    avatar: str
    net_worth: int


class RankingOut(BaseModel):
    items: list[RankingRowOut]
    me: dict[str, Any]
    server_time: datetime


class NetWorthOut(BaseModel):
    net_worth: int
    available: int
    reserved: int
    surplus: int
    rank: int | None
    ranking_visible: bool
