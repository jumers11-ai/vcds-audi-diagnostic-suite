"""Transport registry: ``tcp://host:port`` and ``serial://COM3?baud=38400`` -> Transport.

New transports (KKL K-line cable, J2534, SocketCAN…) register a factory for their scheme; nothing
else in the engine changes.
"""

from __future__ import annotations

from typing import Callable
from urllib.parse import parse_qs, urlparse

from ..core.errors import WwdiagError
from .base import Transport
from .serial_port import SerialTransport
from .tcp import TcpTransport

Factory = Callable[[str], Transport]
_FACTORIES: dict[str, Factory] = {}


def register(scheme: str, factory: Factory) -> None:
    _FACTORIES[scheme.lower()] = factory


def parse_target(url: str) -> tuple[str, str]:
    parsed = urlparse(url)
    if not parsed.scheme:
        raise WwdiagError("E_INVALID_PARAMS", what=f"'{url}' is not a valid target.", reason="Use tcp://host:port or serial://PORT?baud=38400.")
    return parsed.scheme.lower(), url


def create(url: str) -> Transport:
    scheme, _ = parse_target(url)
    factory = _FACTORIES.get(scheme)
    if factory is None:
        raise WwdiagError("E_UNSUPPORTED", what=f"No transport is registered for '{scheme}://'.",
                          reason=f"Available: {', '.join(sorted(_FACTORIES)) or 'none'}.")
    return factory(url)


def _tcp(url: str) -> Transport:
    p = urlparse(url)
    if not p.hostname or not p.port:
        raise WwdiagError("E_INVALID_PARAMS", what=f"'{url}' needs a host and a port.", reason="Example: tcp://192.168.0.10:35000")
    return TcpTransport(p.hostname, p.port)


def _serial(url: str) -> Transport:
    p = urlparse(url)
    port = p.netloc or p.path
    if not port:
        raise WwdiagError("E_INVALID_PARAMS", what=f"'{url}' needs a port name.", reason="Example: serial://COM3?baud=38400")
    baud = int(parse_qs(p.query).get("baud", ["38400"])[0])
    return SerialTransport(port, baud)


register("tcp", _tcp)
register("serial", _serial)
