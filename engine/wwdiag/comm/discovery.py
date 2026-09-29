"""Default targets and port enumeration."""

from __future__ import annotations

from typing import Iterable

# Default Wi-Fi ELM327 addresses/ports probed by the original scanner (V-LINK class adapters).
DEFAULT_HOSTS: tuple[str, ...] = ("192.168.0.10", "192.168.1.1", "192.168.4.1", "192.168.0.1")
DEFAULT_PORTS: tuple[int, ...] = (35000, 23)


def tcp_candidates(hosts: Iterable[str] = DEFAULT_HOSTS, ports: Iterable[int] = DEFAULT_PORTS) -> list[tuple[str, int]]:
    ports = tuple(ports)
    return [(h, p) for h in hosts for p in ports]


def list_serial_ports() -> list[dict[str, str]]:
    """Serial/COM ports known to the OS (empty list if pyserial is not installed)."""
    try:
        from serial.tools import list_ports
    except ImportError:
        return []
    return [
        {"device": p.device, "description": p.description or "", "hwid": p.hwid or ""}
        for p in sorted(list_ports.comports(), key=lambda p: p.device)
    ]
