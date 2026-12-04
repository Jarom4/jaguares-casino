"""Fase 3 · Correo de producción: TLS verificado, autenticación solo cifrada y contraseña desde un archivo de secreto."""

import ssl
from pathlib import Path
from typing import Any

import pytest

from app.core.config import Settings, get_settings
from app.modules.mailer import service


class FakeSMTP:
    calls: list[tuple[str, Any]] = []

    def __init__(self, host: str, port: int, timeout: float = 0, context: Any = None) -> None:
        FakeSMTP.calls.append(("connect", (host, port, type(self).__name__, context)))

    def __enter__(self) -> "FakeSMTP":
        return self

    def __exit__(self, *_: object) -> None:
        return None

    def starttls(self, context: Any = None) -> None:
        FakeSMTP.calls.append(("starttls", context))

    def login(self, user: str, password: str) -> None:
        FakeSMTP.calls.append(("login", (user, password)))

    def send_message(self, msg: Any) -> None:
        FakeSMTP.calls.append(("send", msg["To"]))


class FakeSMTPSSL(FakeSMTP):
    pass


@pytest.fixture
def smtp(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Path:
    FakeSMTP.calls = []
    monkeypatch.setattr(service.smtplib, "SMTP", FakeSMTP)
    monkeypatch.setattr(service.smtplib, "SMTP_SSL", FakeSMTPSSL)
    secret = tmp_path / "smtp_password"
    secret.write_text("clave-del-proveedor\n", encoding="utf-8")
    return secret


def _cfg(monkeypatch: pytest.MonkeyPatch, **values: Any) -> None:
    s = get_settings()
    for k, v in values.items():
        monkeypatch.setattr(s, k, v)


def test_starttls_verifica_certificado_y_luego_autentica(monkeypatch: pytest.MonkeyPatch, smtp: Path) -> None:
    _cfg(
        monkeypatch,
        smtp_host="smtp.proveedor",
        smtp_port=587,
        smtp_security="starttls",
        smtp_username="u",
        smtp_password_file=str(smtp),
    )
    service._send_sync("a@example.com", "asunto", "cuerpo")
    kinds = [c[0] for c in FakeSMTP.calls]
    assert kinds == ["connect", "starttls", "login", "send"]
    ctx = FakeSMTP.calls[1][1]
    assert isinstance(ctx, ssl.SSLContext) and ctx.verify_mode == ssl.CERT_REQUIRED and ctx.check_hostname
    assert FakeSMTP.calls[2][1] == ("u", "clave-del-proveedor")


def test_tls_implicito(monkeypatch: pytest.MonkeyPatch, smtp: Path) -> None:
    _cfg(
        monkeypatch,
        smtp_host="smtp.proveedor",
        smtp_port=465,
        smtp_security="tls",
        smtp_username="u",
        smtp_password_file=str(smtp),
    )
    service._send_sync("a@example.com", "asunto", "cuerpo")
    host, port, cls, ctx = FakeSMTP.calls[0][1]
    assert (port, cls) == (465, "FakeSMTPSSL") and isinstance(ctx, ssl.SSLContext)
    assert [c[0] for c in FakeSMTP.calls] == ["connect", "login", "send"]


def test_nunca_envia_credenciales_sin_cifrado(monkeypatch: pytest.MonkeyPatch, smtp: Path) -> None:
    _cfg(monkeypatch, smtp_security="none", smtp_username="u", smtp_password_file=str(smtp))
    with pytest.raises(RuntimeError):
        service._send_sync("a@example.com", "asunto", "cuerpo")
    assert "login" not in [c[0] for c in FakeSMTP.calls] and "send" not in [c[0] for c in FakeSMTP.calls]


def test_desarrollo_sin_usuario_no_autentica(monkeypatch: pytest.MonkeyPatch, smtp: Path) -> None:
    _cfg(monkeypatch, smtp_security="none", smtp_username="")
    service._send_sync("a@example.com", "asunto", "cuerpo")
    assert [c[0] for c in FakeSMTP.calls] == ["connect", "send"]


def test_modo_de_seguridad_invalido() -> None:
    with pytest.raises(ValueError):
        Settings(smtp_security="ssl3")
