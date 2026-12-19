import ipaddress
import socket

_LOCALHOST_NAMES = frozenset({"localhost", "localhost.localdomain"})


def is_loopback_host(host: str | None) -> bool:
    if not host:
        return False
    normalized = host.strip().strip("[]").lower()
    if normalized in _LOCALHOST_NAMES:
        return True
    try:
        return ipaddress.ip_address(normalized).is_loopback
    except ValueError:
        return False


def address_family(host: str) -> socket.AddressFamily:
    normalized = host.strip().strip("[]")
    try:
        if ipaddress.ip_address(normalized).version == 6:
            return socket.AF_INET6
    except ValueError:
        return socket.AF_INET
    return socket.AF_INET


def bind_host(host: str) -> str:
    normalized = host.strip().strip("[]")
    if normalized.lower() in _LOCALHOST_NAMES:
        return "127.0.0.1"
    return normalized
