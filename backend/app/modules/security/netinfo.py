"""Datos de la petición: IP del cliente (solo se confía en X-Forwarded-For si viene de nuestro proxy) y agente."""

import ipaddress
from functools import lru_cache

from fastapi import Request

from app.core.config import get_settings


@lru_cache
def _trusted_networks() -> tuple[ipaddress.IPv4Network | ipaddress.IPv6Network, ...]:
    nets = []
    for cidr in get_settings().trusted_proxy_cidrs.split(","):
        cidr = cidr.strip()
        if cidr:
            nets.append(ipaddress.ip_network(cidr, strict=False))
    return tuple(nets)


def _is_trusted(peer: str) -> bool:
    try:
        addr = ipaddress.ip_address(peer)
    except ValueError:
        return False
    return any(addr in net for net in _trusted_networks())


def client_ip(request: Request) -> str:
    peer = request.client.host if request.client else "unknown"
    if _is_trusted(peer):
        xff = request.headers.get("x-forwarded-for")
        if xff:
            # Caddy sobrescribe la cabecera con la dirección real: se usa el último elemento (el más cercano).
            candidate = xff.split(",")[-1].strip()
            try:
                return str(ipaddress.ip_address(candidate))
            except ValueError:
                return peer
    return peer


CHANNEL_HEADER = "x-vogel-channel"


def channel(request: Request) -> str:
    """Canal por el que entró la petición: `local` (la computadora del casino), `public` (Internet, Fase 3) o `lan`.
    La marca la pone Caddy (sobrescribe lo que mande el cliente) y solo se cree si el par TCP es el proxy de
    confianza. Cualquier valor desconocido se trata como LAN (el canal más restringido)."""
    peer = request.client.host if request.client else "unknown"
    value = request.headers.get(CHANNEL_HEADER)
    if not _is_trusted(peer) or value is None or value == "local":
        return "local"
    return "public" if value == "public" else "lan"


def is_lan_request(request: Request) -> bool:
    return channel(request) == "lan"


def is_public_request(request: Request) -> bool:
    return channel(request) == "public"


def user_agent(request: Request) -> str:
    return (request.headers.get("user-agent") or "")[:200]
