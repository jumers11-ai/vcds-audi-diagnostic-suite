"""Serial transport (USB ELM327, Bluetooth ELM327 exposed as a COM/rfcomm port)."""

from __future__ import annotations

import time

from ..core.errors import WwdiagError, from_exception
from .base import Transport, TransportClosed


class SerialTransport(Transport):
    scheme = "serial"

    def __init__(self, port: str, baudrate: int = 38400, *, settle: float = 0.0) -> None:
        super().__init__()
        self.port = port
        self.baudrate = int(baudrate)
        self.settle = settle
        self._ser = None

    @property
    def description(self) -> str:
        return f"Serial {self.port} @ {self.baudrate} baud"

    def open(self) -> None:
        try:
            import serial  # pyserial, imported lazily so TCP-only use does not need it
        except ImportError as exc:
            raise WwdiagError("E_TRANSPORT_IO", what="Serial support is not installed.", interface=self.description,
                              reason="The 'pyserial' package is missing.", details=str(exc),
                              action="Install the engine requirements: pip install pyserial") from exc
        try:
            self._ser = serial.Serial(self.port, baudrate=self.baudrate, timeout=0.05, write_timeout=2.0)
        except Exception as exc:
            raise from_exception(exc, what="Could not open the serial port.", interface=self.description) from exc
        self._open = True
        if self.settle:
            time.sleep(self.settle)
        try:
            self._ser.reset_input_buffer()
        except Exception:
            pass

    def close(self) -> None:
        ser, self._ser = self._ser, None
        self._open = False
        if ser is not None:
            try:
                ser.close()
            except Exception:
                pass

    def write(self, data: bytes) -> None:
        if self._ser is None:
            raise TransportClosed(self.description)
        try:
            self._ser.write(data)
            self._ser.flush()
        except Exception as exc:
            raise from_exception(exc, what="Could not write to the serial port.", interface=self.description) from exc

    def read_some(self, timeout: float) -> bytes:
        if self._ser is None:
            raise TransportClosed(self.description)
        try:
            self._ser.timeout = max(timeout, 0.001)
            data = self._ser.read(1)
            if data:
                waiting = self._ser.in_waiting
                if waiting:
                    data += self._ser.read(waiting)
            return data
        except Exception as exc:
            self._open = False
            raise from_exception(exc, what="Could not read from the serial port.", interface=self.description) from exc
