"""Código QR del TOTP generado LOCALMENTE (biblioteca `segno`, sin dependencias ni red). El secreto nunca sale del servidor
hacia terceros: el QR viaja solo en la respuesta HTTPS al usuario que está configurando su propio segundo factor."""

import base64
import io

import segno


def totp_qr_svg(otpauth_uri: str) -> bytes:
    qr = segno.make(otpauth_uri, error="m", micro=False)
    buf = io.BytesIO()
    # Negro sobre blanco con margen de 4 módulos: máximo contraste para que las aplicaciones lo lean bien.
    qr.save(buf, kind="svg", scale=5, border=4, dark="#000000", light="#ffffff", xmldecl=False, nl=False)
    return buf.getvalue()


def totp_qr_data_uri(otpauth_uri: str) -> str:
    return "data:image/svg+xml;base64," + base64.b64encode(totp_qr_svg(otpauth_uri)).decode("ascii")
