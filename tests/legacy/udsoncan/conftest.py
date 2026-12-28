"""The imported python-udsoncan connection tests run unmodified; only environment-dependent classes are skipped."""

import socket

import pytest


def _socketcan_isotp_available() -> bool:
    if not hasattr(socket, "AF_CAN") or not hasattr(socket, "CAN_ISOTP"):
        return False  # e.g. Windows/macOS
    try:
        socket.socket(socket.AF_CAN, socket.SOCK_DGRAM, socket.CAN_ISOTP).close()
        return True
    except OSError:
        return False


def pytest_collection_modifyitems(config, items):
    if _socketcan_isotp_available():
        return
    skip = pytest.mark.skip(reason="needs Linux SocketCAN with the can-isotp kernel module and a vcan0 interface")
    for item in items:
        if "TestIsoTPSocketConnection" in item.nodeid:
            item.add_marker(skip)
