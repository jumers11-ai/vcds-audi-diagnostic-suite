"""Communication layer: byte transports to adapters (TCP, serial) and target discovery."""

from .base import Transport, TransportClosed
from .discovery import DEFAULT_HOSTS, DEFAULT_PORTS, list_serial_ports, tcp_candidates
from .registry import create, parse_target, register
from .serial_port import SerialTransport
from .tcp import TcpTransport

__all__ = [
    "Transport", "TransportClosed", "TcpTransport", "SerialTransport",
    "DEFAULT_HOSTS", "DEFAULT_PORTS", "list_serial_ports", "tcp_candidates",
    "create", "parse_target", "register",
]
