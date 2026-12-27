"""Que URL o portal aceita para o emissor OIDC (ADR 0012, item 3(a)). Sem Django e sem rede."""

import ipaddress
import socket
from urllib.parse import urlsplit


def invalid_url_reason(url: str, allow_query: bool = False) -> str | None:
    """Por que a URL não serve, ou `None` se serve."""
    # Fora do ASCII visível, o resolvedor pode ler outro host (dígitos de largura total).
    if not all("!" <= char <= "~" for char in url) or "\\" in url:
        return "has a space, a control or a non-ASCII character"
    if "#" in url or ("?" in url and not allow_query):
        return "must not have a query or a fragment"
    try:
        parts = urlsplit(url)
        parts.port  # noqa: B018 - lança `ValueError` para porta inválida
    except ValueError:
        return "is not a valid URL"
    if parts.scheme != "https" or not parts.hostname:
        return "must be an https URL with a host"
    if "@" in parts.netloc or "%" in parts.netloc:
        return "must not have credentials or escapes in the host"
    if _is_local(parts.hostname.rstrip(".")):
        return "must not point to this machine"
    return None


def invalid_origin_reason(url: str) -> str | None:
    """Uma origem: `https://host[:porta]`, sem caminho."""
    if reason := invalid_url_reason(url):
        return reason
    return "must not have a path" if urlsplit(url).path else None


def _is_local(host: str) -> bool:
    if not host or host == "localhost" or host.endswith(".localhost"):
        return True
    try:
        address = ipaddress.ip_address(host)
    except ValueError:
        try:
            # As formas curtas, octais e hexadecimais de IPv4 que o resolvedor aceita.
            address = ipaddress.IPv4Address(socket.inet_aton(host))
        except OSError:
            return False
    address = getattr(address, "ipv4_mapped", None) or address
    return address.is_loopback or address.is_unspecified
