"""Correo. Desarrollo: Mailpit (SMTP solo en la red interna). Producción: proveedor SMTP con TLS verificado y
autenticación. Nunca se registra el cuerpo, el destinatario ni la contraseña."""

import asyncio
import logging
import smtplib
import ssl
from email.message import EmailMessage

from app.core.config import get_settings, read_secret

log = logging.getLogger("vogel.mailer")


def _send_sync(to: str, subject: str, body: str) -> None:
    s = get_settings()
    msg = EmailMessage()
    msg["From"] = s.mail_from
    msg["To"] = to
    msg["Subject"] = subject
    msg.set_content(body)
    if s.smtp_security == "tls":
        with smtplib.SMTP_SSL(s.smtp_host, s.smtp_port, timeout=10, context=ssl.create_default_context()) as smtp:
            _login(smtp)
            smtp.send_message(msg)
        return
    with smtplib.SMTP(s.smtp_host, s.smtp_port, timeout=10) as smtp:
        if s.smtp_security == "starttls":
            smtp.starttls(context=ssl.create_default_context())  # verifica certificado y nombre del servidor
        _login(smtp)
        smtp.send_message(msg)


def _login(smtp: smtplib.SMTP) -> None:
    s = get_settings()
    if s.smtp_username:
        if s.smtp_security == "none":
            raise RuntimeError("no se envían credenciales SMTP sin cifrado")
        smtp.login(s.smtp_username, read_secret(s.smtp_password_file))


async def send_mail(to: str, subject: str, body: str) -> bool:
    """Devuelve False si falló el envío (el flujo del usuario no debe revelar si el correo existe)."""
    try:
        await asyncio.to_thread(_send_sync, to, subject, body)
    except Exception:
        log.warning("envio_de_correo_fallido", extra={"event": "mail_failed"})
        return False
    return True


def verification_mail(link: str) -> tuple[str, str]:
    return (
        "Verifica tu correo en Jaguares Casino",
        "Bienvenido a Jaguares Casino.\n\n"
        "Para activar tu cuenta abre este enlace (caduca en 1 hora y solo sirve una vez):\n\n"
        f"{link}\n\n"
        "Si no creaste esta cuenta, ignora este mensaje.\n"
        "Jaguares Casino usa créditos exclusivamente virtuales: no hay dinero real.\n",
    )


def already_registered_mail() -> tuple[str, str]:
    return (
        "Intento de registro en Jaguares Casino",
        "Alguien intentó registrar una cuenta con este correo, pero ya existe una.\n"
        "Si fuiste tú, inicia sesión o usa «¿Olvidaste tu contraseña?». Si no, puedes ignorar este mensaje.\n",
    )


def reset_mail(link: str) -> tuple[str, str]:
    return (
        "Restablece tu contraseña de Jaguares Casino",
        "Recibimos una solicitud para restablecer tu contraseña.\n"
        "Abre este enlace (caduca en 30 minutos y solo sirve una vez):\n\n"
        f"{link}\n\n"
        "Si no fuiste tú, ignora este mensaje: tu contraseña no cambia.\n",
    )


def password_changed_mail() -> tuple[str, str]:
    return (
        "Tu contraseña de Jaguares Casino cambió",
        "La contraseña de tu cuenta se cambió y se cerraron tus otras sesiones.\n"
        "Si no fuiste tú, restablece tu contraseña de inmediato.\n",
    )
