"""Constantes de la economía virtual (reglas aprobadas, docs/06 y D-08/D-18/D-20).

Los mismos valores están fijados en la migración 0003 (CHECK y funciones de la base de datos). Una prueba compara
ambos lados para impedir que se desvíen.
"""

FUNDS_CAP = 1_000_000  # tope de fondos jugables: disponible + reservado
SIGNUP_GRANT = 10_000
DAILY_BONUS = 1_000
RECOVERY_TOPUP = 5_000

PLAYER_ACCOUNTS = ("player_available", "player_reserved", "player_surplus")
SYSTEM_ACCOUNTS = ("house", "issuance")  # para monederos de bots de simulación se usan bot_house / bot_issuance
BOT_SYSTEM_ACCOUNTS = {"house": "bot_house", "issuance": "bot_issuance"}

TX_TYPES = (
    "signup_grant",
    "daily_bonus",
    "recovery_topup",
    "bet_place",
    "bet_settle",
    "refund",
    "surplus_release",
    "admin_adjust",
    "reversal",
    "deposit",
    "chip_purchase",
    "chip_purchase_refund",
)
REVERSIBLE_TYPES = ("signup_grant", "daily_bonus", "recovery_topup", "surplus_release", "admin_adjust")
ACTOR_TYPES = ("player", "system", "admin")

INT64_MAX = 2**63 - 1

# Depósitos de PRUEBA con Stripe (modo prueba, no se mueve dinero real; ADR-0012). 1 peso depositado = 1 crédito.
# La base de datos exige los mismos límites (migración 0017).
CREDITS_PER_MXN = 1
DEPOSIT_MIN_MXN = 10
DEPOSIT_MAX_MXN = 5_000
DEPOSIT_DAILY_MAX_MXN = 10_000  # suma de depósitos abiertos o pagados en 24 h móviles
