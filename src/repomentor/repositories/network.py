"""Resolve the fixed acquisition hosts and reject non-public addresses."""

import ipaddress
import socket

from repomentor.core.errors import AnalysisError


def public_addresses(host: str) -> tuple[str, ...]:
    try:
        entries = socket.getaddrinfo(host, 443, type=socket.SOCK_STREAM, proto=socket.IPPROTO_TCP)
        addresses = tuple(dict.fromkeys(ipaddress.ip_address(entry[4][0]) for entry in entries))
    except (OSError, ValueError):
        raise AnalysisError("Could not resolve the public GitHub host.") from None
    if not addresses or any(
        not ip.is_global or ip.is_multicast or ip.is_reserved or "%" in str(ip) for ip in addresses
    ):
        raise AnalysisError("GitHub acquisition requires public network addresses.")
    return tuple(str(ip) for ip in addresses)
