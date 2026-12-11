"""Pasarela de pagos de PRUEBA: nunca usa una clave real, valida lo que pide y descarta respuestas en modo real."""

import time
import uuid
from pathlib import Path
from typing import Any

import pytest

from app import payments_gateway as pg


def _key(monkeypatch: pytest.MonkeyPatch, tmp_path: Path, value: str) -> None:
    f = tmp_path / "stripe"
    f.write_text(value, encoding="utf-8")
    monkeypatch.setenv("STRIPE_SECRET_KEY_FILE", str(f))


def test_sin_clave_no_esta_configurada(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    _key(monkeypatch, tmp_path, "")
    with pytest.raises(pg.GatewayError) as e:
        pg.stripe_key()
    assert e.value.code == "not_configured" and pg.configured() is False


@pytest.mark.parametrize(
    "real", ["sk_live_abc123", "rk_live_abc123", "rk_test_abc123", "pk_test_abc", "cualquier-cosa"]
)
def test_rechaza_cualquier_clave_que_no_sea_secreta_de_prueba(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, real: str
) -> None:
    _key(monkeypatch, tmp_path, real)
    with pytest.raises(pg.GatewayError) as e:
        pg.stripe_key()
    assert e.value.code == "live_key_refused" and pg.configured() is False


def test_acepta_clave_de_prueba(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    _key(monkeypatch, tmp_path, "sk_test_123\n")
    assert pg.stripe_key() == "sk_test_123" and pg.configured() is True


def _payload(**kw: Any) -> dict[str, Any]:
    base = {
        "deposit_id": str(uuid.uuid4()),
        "user_id": str(uuid.uuid4()),
        "amount_mxn": 100,
        "origin": "https://localhost:8443",
    }
    return {**base, **kw}


@pytest.mark.parametrize(
    "bad",
    [
        {"amount_mxn": 9}, {"amount_mxn": 5001}, {"amount_mxn": "100"}, {"amount_mxn": True}, {"amount_mxn": 10.5},
        {"origin": "https://evil.example"}, {"origin": "http://localhost:8443"}, {"origin": "https://8.8.8.8:8443"},
        {"deposit_id": "no-es-uuid"}, {"user_id": "x"},
    ],
)  # fmt: skip
def test_valida_la_solicitud_antes_de_hablar_con_stripe(monkeypatch: pytest.MonkeyPatch, bad: dict[str, Any]) -> None:
    called = []
    monkeypatch.setattr(pg, "_stripe", lambda *a, **k: called.append(a) or {})
    with pytest.raises(pg.GatewayError) as e:
        pg.create_checkout(_payload(**bad))
    assert e.value.status == 400 and called == []


def test_crea_la_sesion_en_pesos_con_regreso_a_la_billetera(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: dict[str, Any] = {}

    def fake(
        method: str, path: str, form: dict[str, str] | None = None, idempotency: str | None = None
    ) -> dict[str, Any]:
        seen.update(method=method, path=path, form=form, idem=idempotency)
        return {
            "id": "cs_test_abcdefghij1234",
            "url": "https://checkout.stripe.com/c/pay/cs_test_abcdefghij1234",
            "livemode": False,
        }

    monkeypatch.setattr(pg, "_stripe", fake)
    p = _payload(amount_mxn=250, origin="https://192.168.100.4:8443")
    out = pg.create_checkout(p)
    assert out["session_id"] == "cs_test_abcdefghij1234"
    form = seen["form"]
    assert form["line_items[0][price_data][currency]"] == "mxn"
    assert form["line_items[0][price_data][unit_amount]"] == "25000"
    assert form["client_reference_id"] == p["user_id"] and form["metadata[deposit_id]"] == p["deposit_id"]
    assert form["success_url"] == f"https://192.168.100.4:8443/billetera?deposito={p['deposit_id']}"
    assert seen["idem"] == f"vc-deposit-{p['deposit_id']}"
    # la sesión vence sola (Stripe acepta de 30 min a 24 h)
    assert 30 * 60 < int(form["expires_at"]) - int(time.time()) <= 36 * 60


def test_descarta_una_url_de_pago_ajena(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        pg,
        "_stripe",
        lambda *a, **k: {"id": "cs_test_abcdefghij1234", "url": "https://evil.example/pay", "livemode": False},
    )
    with pytest.raises(pg.GatewayError) as e:
        pg.create_checkout(_payload())
    assert e.value.code == "stripe_bad_response"


@pytest.mark.parametrize("sid", ["cs_live_abcdefghij1234", "../v1/charges", "cs_test_", "cs_test_abc/../x"])
def test_solo_consulta_sesiones_de_prueba(monkeypatch: pytest.MonkeyPatch, sid: str) -> None:
    monkeypatch.setattr(pg, "_stripe", lambda *a, **k: pytest.fail("no debió llamar a Stripe"))
    with pytest.raises(pg.GatewayError):
        pg.get_checkout(sid)


class _Resp:
    def __init__(self, status: int, body: bytes) -> None:
        self.status = status
        self._body = body

    def read(self, n: int) -> bytes:
        return self._body[:n]


def _fake_conn(status: int, body: bytes) -> type:
    class Conn:
        def __init__(self, *a: Any, **k: Any) -> None:
            pass

        def request(self, *a: Any, **k: Any) -> None:
            pass

        def getresponse(self) -> _Resp:
            return _Resp(status, body)

        def close(self) -> None:
            pass

    return Conn


def test_descarta_respuestas_en_modo_real(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    _key(monkeypatch, tmp_path, "sk_test_123")
    monkeypatch.setattr(pg.http.client, "HTTPSConnection", _fake_conn(200, b'{"id": "cs_test_x", "livemode": true}'))
    with pytest.raises(pg.GatewayError) as e:
        pg._stripe("GET", "/v1/checkout/sessions/cs_test_x")
    assert e.value.code == "livemode_refused"


def test_error_de_stripe_no_se_reenvia_tal_cual(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    _key(monkeypatch, tmp_path, "sk_test_123")
    body = b'{"error": {"type": "invalid_request_error", "message": "dato sensible 4242"}}'
    monkeypatch.setattr(pg.http.client, "HTTPSConnection", _fake_conn(400, body))
    with pytest.raises(pg.GatewayError) as e:
        pg._stripe("GET", "/v1/checkout/sessions/cs_test_x")
    assert e.value.code == "stripe_rejected" and "4242" not in str(e.value)


# ------------------------------------------------------------------------------------------------ Mercado Pago
def test_mp_sin_token_esta_desactivado(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("MP_ACCESS_TOKEN", raising=False)
    assert pg.mp_configured() is False
    with pytest.raises(pg.GatewayError) as e:
        pg.mp_token()
    assert e.value.code == "not_configured"


def test_mp_preferencia_en_pesos_con_referencia_de_la_compra(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: dict[str, Any] = {}

    def fake(method: str, path: str, body: Any = None, idempotency: str | None = None) -> dict[str, Any]:
        seen.update(method=method, path=path, body=body)
        return {
            "id": "123-abc",
            "init_point": "https://www.mercadopago.com.mx/x",
            "sandbox_init_point": "https://sandbox.mercadopago.com.mx/x",
        }

    monkeypatch.setattr(pg, "_mp", fake)
    pid = str(uuid.uuid4())
    base = {
        "purchase_id": pid,
        "amount_mxn": 100,
        "chips": 2000,
        "back_url": f"https://localhost:8443/billetera?compra={pid}",
    }
    out = pg.mp_create_preference({**base, "notification_url": None, "auto_return": False})
    b = seen["body"]
    assert seen["path"] == "/checkout/preferences" and b["external_reference"] == pid
    assert b["items"][0]["unit_price"] == 100 and b["items"][0]["currency_id"] == "MXN"
    assert "notification_url" not in b and "auto_return" not in b
    assert out["sandbox_init_point"].startswith("https://sandbox.mercadopago.com")
    pg.mp_create_preference(
        {**base, "notification_url": "https://casino.example.com/api/pagos/webhook", "auto_return": True}
    )
    assert seen["body"]["auto_return"] == "approved" and seen["body"]["notification_url"].endswith("/api/pagos/webhook")
    for bad in ({"amount_mxn": "100"}, {"purchase_id": "x"}, {"back_url": "javascript:alert(1)"},
                {"notification_url": "http://inseguro.example/webhook"}):  # fmt: skip
        with pytest.raises(pg.GatewayError):
            pg.mp_create_preference({**base, "notification_url": None, **bad})


def test_mp_solo_consulta_ids_numericos(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(pg, "_mp", lambda *a, **k: pytest.fail("no debió llamar a Mercado Pago"))
    for bad in ("../v1/users/me", "12a", "", "1" * 31):
        with pytest.raises(pg.GatewayError):
            pg.mp_get_payment(bad)
    with pytest.raises(pg.GatewayError):
        pg.mp_search("no-es-uuid")


def test_mp_devolucion_total_del_pago_indicado(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: dict[str, Any] = {}

    def fake(method: str, path: str, body: Any = None, idempotency: str | None = None) -> dict[str, Any]:
        seen.update(method=method, path=path, body=body, idem=idempotency)
        return {"id": 1, "status": "approved"}

    monkeypatch.setattr(pg, "_mp", fake)
    pid = str(uuid.uuid4())
    assert pg.mp_refund({"payment_id": "123456", "purchase_id": pid}) == {"status": "approved"}
    assert seen == {"method": "POST", "path": "/v1/payments/123456/refunds", "body": {}, "idem": f"vc-refund-{pid}"}
    monkeypatch.setattr(pg, "_mp", lambda *a, **k: pytest.fail("no debió llamar a Mercado Pago"))
    for bad in ({"payment_id": "../x", "purchase_id": pid}, {"payment_id": "1", "purchase_id": "x"}):
        with pytest.raises(pg.GatewayError):
            pg.mp_refund(bad)
