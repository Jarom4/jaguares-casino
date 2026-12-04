"""H6 · Certificados del modo LAN: restricciones de nombre, vigencia, reutilización de la CA y reemisión al cambiar la IP."""

import importlib.util
import ipaddress
import ssl
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID


def tool():  # type: ignore[no-untyped-def]
    spec = importlib.util.spec_from_file_location("lc", Path(__file__).resolve().parents[2] / "tools" / "lan_certs.py")
    if spec is None or spec.loader is None:
        raise RuntimeError("herramienta no encontrada")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def load(path: Path) -> x509.Certificate:
    return x509.load_pem_x509_certificate(path.read_bytes())


def test_la_ca_solo_puede_firmar_redes_privadas_y_localhost(tmp_path: Path) -> None:
    tool().ensure(tmp_path, "192.168.100.4")
    ca = load(tmp_path / "vogel-casino-ca.crt")
    constraints = ca.extensions.get_extension_for_class(x509.NameConstraints)
    assert constraints.critical and constraints.value.excluded_subtrees is None
    permitted = {str(s.value) for s in constraints.value.permitted_subtrees or []}
    assert permitted == {"10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16", "127.0.0.0/8", "localhost"}
    basic = ca.extensions.get_extension_for_class(x509.BasicConstraints).value
    assert basic.ca is True and basic.path_length == 0


def test_el_certificado_del_servidor_es_valido_para_la_ip_y_de_vida_corta(tmp_path: Path) -> None:
    tool().ensure(tmp_path, "192.168.100.4")
    ca, leaf = load(tmp_path / "vogel-casino-ca.crt"), load(tmp_path / "server.crt")
    leaf.verify_directly_issued_by(ca)
    san = leaf.extensions.get_extension_for_class(x509.SubjectAlternativeName).value
    assert san.get_values_for_type(x509.IPAddress) == [ipaddress.ip_address("192.168.100.4")]
    assert (leaf.not_valid_after_utc - leaf.not_valid_before_utc).days <= 398
    eku = leaf.extensions.get_extension_for_class(x509.ExtendedKeyUsage).value
    assert ExtendedKeyUsageOID.SERVER_AUTH in eku
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.load_cert_chain(tmp_path / "server.crt", tmp_path / "server.key")


def test_cambio_de_ip_reutiliza_la_ca_y_reemite_solo_el_certificado(tmp_path: Path) -> None:
    t = tool()
    first = t.ensure(tmp_path, "192.168.100.4")
    ca_before, leaf_before = (tmp_path / "vogel-casino-ca.crt").read_bytes(), (tmp_path / "server.crt").read_bytes()
    same = t.ensure(tmp_path, "192.168.100.4")
    assert same["certificado_emitido"] == "False" and (tmp_path / "server.crt").read_bytes() == leaf_before
    moved = t.ensure(tmp_path, "192.168.100.23")
    assert moved["certificado_emitido"] == "True" and moved["ca_creada"] == "False"
    assert moved["ca_huella_sha256"] == first["ca_huella_sha256"]
    assert (tmp_path / "vogel-casino-ca.crt").read_bytes() == ca_before  # el teléfono no tiene que reinstalar nada


def handshake(ca_file: Path, cert: Path, key: Path, name: str) -> None:
    """Handshake TLS REAL en memoria: OpenSSL valida la cadena, el nombre y las restricciones de nombre."""
    server = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    server.load_cert_chain(cert, key)
    client = ssl.create_default_context(cafile=str(ca_file))
    c_in, c_out, s_in, s_out = ssl.MemoryBIO(), ssl.MemoryBIO(), ssl.MemoryBIO(), ssl.MemoryBIO()
    c = client.wrap_bio(c_in, c_out, server_hostname=name)
    s = server.wrap_bio(s_in, s_out, server_side=True)
    done = [False, False]
    for _ in range(20):
        for i, side in enumerate((c, s)):
            if not done[i]:
                try:
                    side.do_handshake()
                    done[i] = True
                except ssl.SSLWantReadError:
                    pass
        s_in.write(c_out.read())
        c_in.write(s_out.read())
        if all(done):
            return
    raise AssertionError("el handshake no termino")


def test_un_cliente_que_confia_en_la_ca_acepta_el_servidor_de_la_lan(tmp_path: Path) -> None:
    tool().ensure(tmp_path, "192.168.100.4")
    handshake(tmp_path / "vogel-casino-ca.crt", tmp_path / "server.crt", tmp_path / "server.key", "192.168.100.4")
    with pytest.raises(ssl.SSLCertVerificationError):
        handshake(tmp_path / "vogel-casino-ca.crt", tmp_path / "server.crt", tmp_path / "server.key", "192.168.100.5")


@pytest.mark.parametrize("target", ["banco.example.com", "8.8.8.8"])
def test_aunque_roben_la_clave_la_ca_no_sirve_para_suplantar_internet(tmp_path: Path, target: str) -> None:
    """Se firma a la fuerza un certificado para un sitio público con la clave de la CA: el cliente lo RECHAZA."""
    t = tool()
    t.ensure(tmp_path, "192.168.100.4")
    ca = load(tmp_path / "vogel-casino-ca.crt")
    ca_key = serialization.load_pem_private_key((tmp_path / "ca.key").read_bytes(), password=None)
    key = ec.generate_private_key(ec.SECP256R1())
    now = datetime.now(UTC)
    san = x509.IPAddress(ipaddress.ip_address(target)) if target[0].isdigit() else x509.DNSName(target)
    forged = (
        x509.CertificateBuilder()
        .subject_name(x509.Name([x509.NameAttribute(NameOID.ORGANIZATION_NAME, "falso")]))
        .issuer_name(ca.subject)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - timedelta(hours=1))
        .not_valid_after(now + timedelta(days=30))
        .add_extension(x509.SubjectAlternativeName([san]), critical=False)
        .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
        .add_extension(x509.ExtendedKeyUsage([ExtendedKeyUsageOID.SERVER_AUTH]), critical=False)
        .add_extension(x509.AuthorityKeyIdentifier.from_issuer_public_key(ca_key.public_key()), critical=False)
        .sign(ca_key, hashes.SHA256())  # type: ignore[arg-type]
    )
    (tmp_path / "forged.crt").write_bytes(forged.public_bytes(serialization.Encoding.PEM))
    (tmp_path / "forged.key").write_bytes(t._key_pem(key))
    with pytest.raises(ssl.SSLCertVerificationError, match="permitted subtree"):
        handshake(tmp_path / "vogel-casino-ca.crt", tmp_path / "forged.crt", tmp_path / "forged.key", target)


@pytest.mark.parametrize("ip", ["8.8.8.8", "127.0.0.1", "169.254.10.1", "100.64.0.1", "172.32.0.1", "0.0.0.0"])  # noqa: S104
def test_no_se_emiten_certificados_para_direcciones_no_privadas(tmp_path: Path, ip: str) -> None:
    with pytest.raises(ValueError, match="privada"):
        tool().ensure(tmp_path, ip)
    assert not (tmp_path / "server.crt").exists()
