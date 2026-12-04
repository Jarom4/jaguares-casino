"""Configuración. Las contraseñas y claves se leen de archivos de secretos, nunca de variables de entorno."""

import ipaddress
import re
from functools import lru_cache
from pathlib import Path
from urllib.parse import urlparse

from pydantic import field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

RFC1918 = tuple(ipaddress.IPv4Network(n) for n in ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16"))


def read_secret(path: str) -> str:
    """Lee un secreto de un archivo (p. ej. /run/secrets/...). Falla si no existe o está vacío."""
    value = Path(path).read_text(encoding="utf-8").strip()
    if not value:
        raise ValueError("secreto vacio")
    return value


class Settings(BaseSettings):
    model_config = SettingsConfigDict(extra="ignore")

    app_env: str = "development"

    # --- Origen público (solo localhost). Se usa para la verificación de Origin, cookies y enlaces de correo.
    public_origin: str = "https://localhost:8443"
    # --- Modo de red local (H6, opcional y apagado por defecto): segundo origen EXACTO por el que entra el teléfono.
    # Solo se acepta https://<IPv4 privada>:<puerto>. Vacío = solo localhost.
    lan_origin: str = ""

    @field_validator("lan_origin")
    @classmethod
    def _private_lan_origin(cls, v: str) -> str:
        if not v:
            return ""
        match = re.fullmatch(r"https://([0-9.]{7,15}):([0-9]{2,5})", v)
        if match is None:
            raise ValueError("lan_origin debe ser https://<ipv4>:<puerto>")
        address = ipaddress.IPv4Address(match.group(1))
        if not any(address in net for net in RFC1918):
            raise ValueError("lan_origin solo admite direcciones privadas (RFC 1918)")
        return v

    # --- PostgreSQL (rol de la aplicación: sin DDL, privilegios por tabla)
    db_host: str = "postgres"
    db_port: int = 5432
    db_name: str = "vogel_casino"
    db_user: str = "vc_app"
    db_password_file: str = "/run/secrets/vc_app_password"  # noqa: S105 - ruta del secreto, no el valor

    # --- Redis (datos desechables: límites de intentos)
    redis_host: str = "redis"
    redis_port: int = 6379
    redis_db: int = 0
    redis_password_file: str = "/run/secrets/redis_password"  # noqa: S105 - ruta del secreto, no el valor

    # --- Correo. Desarrollo: Mailpit (solo red interna, sin cifrado). Producción: un proveedor SMTP con TLS
    # (`starttls` en el 587 o `tls` en el 465) y usuario/contraseña; la contraseña se lee de un archivo de secreto.
    smtp_host: str = "mailpit"
    smtp_port: int = 1025
    smtp_security: str = "none"  # none | starttls | tls
    smtp_username: str = ""
    smtp_password_file: str = ""
    mail_from: str = "Jaguares Casino <no-responder@vogel-casino.localhost>"

    @field_validator("smtp_security")
    @classmethod
    def _smtp_security(cls, v: str) -> str:
        if v not in ("none", "starttls", "tls"):
            raise ValueError("smtp_security debe ser none, starttls o tls")
        return v

    # --- Fase 3: administración por Internet (apagada por defecto; el despliegue la activa de forma explícita).
    admin_from_internet: bool = False
    # Decisión del propietario (Fase 3): registro inmediato, sin correo de verificación.
    # Con true vuelve el flujo con enlace.
    email_verification_required: bool = False

    # --- Claves de la aplicación (archivos de secretos)
    app_secret_key_file: str = "/run/secrets/app_secret_key"  # noqa: S105 - ruta, no el valor
    app_encryption_key_file: str = "/run/secrets/app_encryption_key"  # noqa: S105 - ruta, no el valor

    # --- Sesiones (segundos)
    session_idle_seconds: int = 30 * 60
    session_absolute_seconds: int = 12 * 3600
    admin_session_idle_seconds: int = 15 * 60
    admin_session_absolute_seconds: int = 8 * 3600
    session_touch_interval_seconds: int = 60
    admin_stepup_seconds: int = 10 * 60

    # --- Tokens de correo (segundos)
    email_token_ttl_seconds: int = 60 * 60
    reset_token_ttl_seconds: int = 30 * 60

    # --- Límite de intentos
    login_max_failures: int = 5
    login_lock_base_seconds: int = 60
    login_lock_max_seconds: int = 3600
    rate_limit_enabled: bool = True

    # --- Proxy de confianza (Caddy). Solo se usa X-Forwarded-For si el par TCP pertenece a estas redes.
    trusted_proxy_cidrs: str = "10.0.0.0/8,172.16.0.0/12,192.168.0.0/16,127.0.0.0/8"

    # --- WebAuthn: el RP ID es el nombre de host del origen público (localhost) y el origen esperado, exacto.
    webauthn_rp_name: str = "Jaguares Casino"
    webauthn_challenge_ttl_seconds: int = 120

    # --- Mantenimiento
    purge_retention_days: int = 7
    game_round_timeout_seconds: int = (
        120  # H3: una ronda con créditos reservados que no se resuelve se reembolsa tras este plazo
    )
    game_idle_timeout_seconds: int = 900  # partidas por pasos: tras este tiempo sin decisiones se juegan por el jugador

    # --- Depósitos de PRUEBA (Stripe en modo prueba). El backend NO tiene salida a internet ni la clave de Stripe:
    # pide todo a la pasarela interna `payments` (app.payments_gateway) por la red `pay`, con un token compartido.
    payments_url: str = "http://payments:8100"
    payments_token_file: str = "/run/secrets/payments_internal_token"  # noqa: S105 - ruta del secreto, no el valor

    # --- Compra de fichas con Mercado Pago (ADR-0014). Por petición del equipo van en variables de entorno (archivo
    # .env, fuera de git). MP_ACCESS_TOKEN solo lo recibe la pasarela `payments`; sin él la compra queda desactivada.
    mp_modo: str = "prueba"  # prueba | real
    mp_webhook_secret: str = ""  # vacío = no se valida x-signature (el pago se vuelve a consultar de todos modos)
    sitio_url_publica: str = ""  # vacío = public_origin. Con https se piden avisos (webhook) y regreso automático
    fichas_por_peso: int = 20
    paquetes_mxn: str = "50,100,200"
    max_diario_mxn: int = 500

    @field_validator("mp_modo")
    @classmethod
    def _mp_modo(cls, v: str) -> str:
        if v not in ("prueba", "real"):
            raise ValueError("MP_MODO debe ser prueba o real")
        return v

    @property
    def paquetes(self) -> tuple[int, ...]:
        return tuple(sorted({int(p) for p in self.paquetes_mxn.split(",") if p.strip()}))

    # --- Fase 2: datos deportivos (The Odds API). Solo los usa el servicio `sports-sync` (rol vc_sports).
    odds_api_key_file: str = "/run/secrets/odds_api_key"  # noqa: S105 - ruta del secreto, no el valor
    odds_api_base: str = "https://api.the-odds-api.com"
    odds_api_region: str = "eu"
    sports_events_interval_minutes: int = 60  # /events no consume créditos
    sports_odds_interval_minutes: int = 600  # 2 créditos por liga y llamada (1X2 y goles)
    sports_scores_interval_minutes: int = 180  # 2 créditos por liga y llamada; solo si hay boletos pendientes
    sports_reserve_credits: int = 25  # por debajo de este saldo de créditos solo se piden resultados
    sports_settle_interval_seconds: int = 60  # backend: cada cuánto liquida los boletos con resultado

    @property
    def cookie_secure(self) -> bool:
        return self.public_origin.startswith("https://")

    @property
    def webauthn_rp_id(self) -> str:
        return urlparse(self.public_origin).hostname or "localhost"


@lru_cache
def get_settings() -> Settings:
    return Settings()
