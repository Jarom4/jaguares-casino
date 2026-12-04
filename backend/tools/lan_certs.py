"""Autoridad certificadora LOCAL de VOGEL CASINO y certificado del modo de red local.

Por qué una CA propia y no la de Caddy: la CA interna de Caddy vive en memoria (cambia en cada arranque) y no tiene límites.
Esta es persistente (el teléfono la instala UNA vez) y lleva RESTRICCIONES DE NOMBRE críticas: solo puede firmar direcciones
IP privadas (RFC 1918), 127.0.0.0/8 y `localhost`. Aunque el teléfono confíe en ella y alguien robara su clave, NO sirve para
suplantar ningún sitio de Internet. La clave de la CA se queda en `secrets/lan/` (ignorada por Git) y no entra en ningún
contenedor en marcha; Caddy solo recibe el certificado y la clave del servidor.

Uso (lo llama ops/scripts/lan-start.ps1):  python lan_certs.py --ip 192.168.1.20 --out /salida
"""

import argparse
import ipaddress
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID

RFC1918 = tuple(ipaddress.IPv4Network(n) for n in ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16"))
PERMITTED = (*RFC1918, ipaddress.IPv4Network("127.0.0.0/8"))
CA_DAYS = 730
LEAF_DAYS = 397  # iOS y Chrome exigen certificados de servidor de vida corta
RENEW_BEFORE = timedelta(days=30)


def private_ip(text: str) -> ipaddress.IPv4Address:
    address = ipaddress.IPv4Address(text)
    if not any(address in net for net in RFC1918):
        raise ValueError(f"{text} no es una direccion privada (RFC 1918)")
    return address


def _name(cn: str) -> x509.Name:
    return x509.Name(
        [
            x509.NameAttribute(NameOID.ORGANIZATION_NAME, "VOGEL CASINO (local)"),
            x509.NameAttribute(NameOID.COMMON_NAME, cn),
        ]
    )


def _write(path: Path, data: bytes) -> None:
    path.write_bytes(data)


def _key_pem(key: ec.EllipticCurvePrivateKey) -> bytes:
    return key.private_bytes(
        serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()
    )


def make_ca(now: datetime) -> tuple[x509.Certificate, ec.EllipticCurvePrivateKey]:
    key = ec.generate_private_key(ec.SECP256R1())
    name = _name("VOGEL CASINO CA local (solo redes privadas)")
    cert = (
        x509.CertificateBuilder()
        .subject_name(name)
        .issuer_name(name)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - timedelta(hours=1))
        .not_valid_after(now + timedelta(days=CA_DAYS))
        .add_extension(x509.BasicConstraints(ca=True, path_length=0), critical=True)
        .add_extension(
            x509.KeyUsage(
                digital_signature=False,
                content_commitment=False,
                key_encipherment=False,
                data_encipherment=False,
                key_agreement=False,
                key_cert_sign=True,
                crl_sign=True,
                encipher_only=False,
                decipher_only=False,
            ),
            critical=True,
        )  # fmt: skip
        .add_extension(
            x509.NameConstraints(
                permitted_subtrees=[*(x509.IPAddress(n) for n in PERMITTED), x509.DNSName("localhost")],
                excluded_subtrees=None,
            ),
            critical=True,
        )
        .add_extension(x509.ExtendedKeyUsage([ExtendedKeyUsageOID.SERVER_AUTH]), critical=False)
        .add_extension(x509.SubjectKeyIdentifier.from_public_key(key.public_key()), critical=False)
        .sign(key, hashes.SHA256())
    )
    return cert, key


def make_leaf(
    ip: ipaddress.IPv4Address, ca: x509.Certificate, ca_key: ec.EllipticCurvePrivateKey, now: datetime
) -> tuple[x509.Certificate, ec.EllipticCurvePrivateKey]:
    key = ec.generate_private_key(ec.SECP256R1())
    cert = (
        x509.CertificateBuilder()
        # El CN NO puede ser la IP: OpenSSL lo trataría como nombre DNS y violaría las restricciones de nombre de la CA.
        .subject_name(_name("VOGEL CASINO servidor local"))
        .issuer_name(ca.subject)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - timedelta(hours=1))
        .not_valid_after(min(now + timedelta(days=LEAF_DAYS), ca.not_valid_after_utc))
        .add_extension(x509.SubjectAlternativeName([x509.IPAddress(ip)]), critical=False)
        .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
        .add_extension(
            x509.KeyUsage(
                digital_signature=True,
                content_commitment=False,
                key_encipherment=False,
                data_encipherment=False,
                key_agreement=False,
                key_cert_sign=False,
                crl_sign=False,
                encipher_only=False,
                decipher_only=False,
            ),
            critical=True,
        )  # fmt: skip
        .add_extension(x509.ExtendedKeyUsage([ExtendedKeyUsageOID.SERVER_AUTH]), critical=False)
        .add_extension(x509.AuthorityKeyIdentifier.from_issuer_public_key(ca_key.public_key()), critical=False)
        .sign(ca_key, hashes.SHA256())
    )
    return cert, key


def _leaf_is_current(path: Path, ip: ipaddress.IPv4Address, ca: x509.Certificate, now: datetime) -> bool:
    if not path.exists():
        return False
    cert = x509.load_pem_x509_certificate(path.read_bytes())
    try:
        cert.verify_directly_issued_by(ca)
    except Exception:  # noqa: BLE001 - cualquier fallo = se vuelve a emitir
        return False
    names = cert.extensions.get_extension_for_class(x509.SubjectAlternativeName).value
    return names.get_values_for_type(x509.IPAddress) == [ip] and cert.not_valid_after_utc - now > RENEW_BEFORE


def ensure(out: Path, ip_text: str, now: datetime | None = None) -> dict[str, str]:
    """Crea la CA si no existe (si existe se REUTILIZA) y (re)emite el certificado del servidor si hace falta."""
    now = now or datetime.now(UTC)
    ip = private_ip(ip_text)
    out.mkdir(parents=True, exist_ok=True)
    ca_crt, ca_pem = out / "ca.key", out / "vogel-casino-ca.crt"
    created_ca = not (ca_crt.exists() and ca_pem.exists())
    if created_ca:
        ca, ca_key = make_ca(now)
        _write(ca_crt, _key_pem(ca_key))
        _write(ca_pem, ca.public_bytes(serialization.Encoding.PEM))
    else:
        ca = x509.load_pem_x509_certificate(ca_pem.read_bytes())
        loaded = serialization.load_pem_private_key(ca_crt.read_bytes(), password=None)
        if not isinstance(loaded, ec.EllipticCurvePrivateKey):
            raise ValueError("clave de CA inesperada")
        ca_key = loaded
    reissued = created_ca or not _leaf_is_current(out / "server.crt", ip, ca, now)
    if reissued:
        leaf, leaf_key = make_leaf(ip, ca, ca_key, now)
        _write(out / "server.crt", leaf.public_bytes(serialization.Encoding.PEM))
        _write(out / "server.key", _key_pem(leaf_key))
    fingerprint = ":".join(f"{b:02X}" for b in ca.fingerprint(hashes.SHA256()))
    return {
        "ca_creada": str(created_ca),
        "certificado_emitido": str(reissued),
        "ca_huella_sha256": fingerprint,
        "ca_caduca": ca.not_valid_after_utc.date().isoformat(),
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--ip", required=True)
    parser.add_argument("--out", required=True)
    args = parser.parse_args(argv)
    try:
        info = ensure(Path(args.out), args.ip)
    except ValueError as exc:
        print(f"ERROR: {exc}")
        return 1
    for key, value in info.items():
        print(f"{key}={value}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
