"""Transport abstraction: the only thing protocols know about hardware."""

from __future__ import annotations

import time
from abc import ABC, abstractmethod

from ..core.errors import WwdiagError


class TransportClosed(WwdiagError):
    def __init__(self, interface: str = "", reason: str = "The connection was closed.") -> None:
        super().__init__("E_TRANSPORT_CLOSED", what="The adapter connection is no longer open.", interface=interface, reason=reason)


class Transport(ABC):
    """A bidirectional byte pipe to an adapter.

    Contract: ``read_some(timeout)`` returns ``b""`` when nothing arrived within *timeout*
    seconds and raises :class:`TransportClosed` when the peer closed the connection.
    """

    scheme = ""

    def __init__(self) -> None:
        self._open = False

    @property
    @abstractmethod
    def description(self) -> str:
        """Human-readable target, e.g. ``TCP 192.168.0.10:35000``."""

    @abstractmethod
    def open(self) -> None: ...

    @abstractmethod
    def close(self) -> None: ...

    @abstractmethod
    def write(self, data: bytes) -> None: ...

    @abstractmethod
    def read_some(self, timeout: float) -> bytes: ...

    @property
    def is_open(self) -> bool:
        return self._open

    def drain(self, seconds: float = 0.3) -> bytes:
        """Discard anything the adapter sends spontaneously (banner, leftovers)."""
        deadline = time.monotonic() + seconds
        out = b""
        while time.monotonic() < deadline:
            try:
                data = self.read_some(min(0.1, max(0.001, deadline - time.monotonic())))
            except TransportClosed:
                break
            if not data:
                break
            out += data
        return out

    def __enter__(self) -> "Transport":
        self.open()
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()
