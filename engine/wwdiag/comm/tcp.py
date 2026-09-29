"""TCP transport (Wi-Fi ELM327 adapters, the emulator)."""

from __future__ import annotations

import socket

from ..core.errors import WwdiagError, from_exception
from .base import Transport, TransportClosed


class TcpTransport(Transport):
    scheme = "tcp"

    def __init__(self, host: str, port: int, *, connect_timeout: float = 8.0) -> None:
        super().__init__()
        self.host = host
        self.port = int(port)
        self.connect_timeout = connect_timeout
        self._sock: socket.socket | None = None

    @property
    def description(self) -> str:
        return f"TCP {self.host}:{self.port}"

    def open(self) -> None:
        try:
            sock = socket.create_connection((self.host, self.port), timeout=self.connect_timeout)
            sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        except Exception as exc:
            raise from_exception(exc, what="Could not open the TCP connection to the adapter.", interface=self.description) from exc
        self._sock = sock
        self._open = True

    def close(self) -> None:
        sock, self._sock = self._sock, None
        self._open = False
        if sock is not None:
            try:
                sock.close()
            except OSError:
                pass

    def write(self, data: bytes) -> None:
        if self._sock is None:
            raise TransportClosed(self.description)
        try:
            self._sock.sendall(data)
        except Exception as exc:
            raise from_exception(exc, what="Could not send data to the adapter.", interface=self.description) from exc

    def read_some(self, timeout: float) -> bytes:
        if self._sock is None:
            raise TransportClosed(self.description)
        try:
            self._sock.settimeout(max(timeout, 0.001))
            data = self._sock.recv(8192)
        except socket.timeout:
            return b""
        except WwdiagError:
            raise
        except Exception as exc:
            raise from_exception(exc, what="Could not read from the adapter.", interface=self.description) from exc
        if not data:
            self._open = False
            raise TransportClosed(self.description, "The adapter closed the TCP connection.")
        return data
