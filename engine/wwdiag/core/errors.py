"""Structured, user-friendly errors.

Every failure that reaches a user interface is a :class:`WwdiagError` that can be turned into a
:class:`StructuredError` payload: *what failed, on which interface, why, technical details and what
to do next*.  Raw exceptions and tracebacks never leave the engine; technical detail goes to the
diagnostic log.
"""

from __future__ import annotations

import errno
import socket
from dataclasses import asdict, dataclass
from typing import Any

# code -> (title, default suggested action)
CATALOG: dict[str, tuple[str, str]] = {
    "E_INVALID_PARAMS": ("Invalid request", "Check the values you entered and try again."),
    "E_UNKNOWN_METHOD": ("Unknown engine method", "Update the desktop app and the engine so their versions match."),
    "E_INTERNAL": ("Unexpected engine error", "Open the Logs page for technical details and retry. If it keeps happening, export the log."),
    "E_BUSY": ("The adapter is busy", "Wait for the running operation to finish, or cancel it."),
    "E_NOT_CONNECTED": ("Not connected", "Open a connection on the Connection page first."),
    "E_CANCELLED": ("Operation cancelled", "Nothing was changed. Start the operation again when ready."),
    "E_CONFIRMATION_REQUIRED": ("Confirmation required", "This operation changes data in the vehicle. Review the summary and confirm explicitly."),
    "E_CONFIRMATION_INVALID": ("Confirmation expired or does not match", "Request a new confirmation and confirm again."),
    "E_TRANSPORT_CONNECT": ("Could not reach the adapter", "Join the adapter's Wi-Fi network (turn VPN/proxy off), check the address and port, then retry."),
    "E_TRANSPORT_TIMEOUT": ("The adapter did not answer in time", "Check power and range of the adapter, then retry. Slow adapters may need a longer timeout."),
    "E_TRANSPORT_CLOSED": ("The connection to the adapter was closed", "Reconnect. If it repeats, re-plug the adapter or restart it."),
    "E_TRANSPORT_IO": ("Communication port error", "Check the port name, that no other program is using it, and that you may access it."),
    "E_ADAPTER_NO_RESPONSE": ("The adapter is reachable but silent", "The port is open but no ELM327 answered. Check the port/baud rate and that the device is an ELM327-compatible adapter."),
    "E_ECU_NO_RESPONSE": ("No ECU answered", "Switch the ignition ON, check the OBD-II connector and that the car uses CAN/OBD-II. Some alarms block the OBD port."),
    "E_ELM_BUS_BUSY": ("Vehicle bus is busy", "Wait a moment (or switch the ignition off and on) and retry."),
    "E_ELM_CAN_ERROR": ("CAN bus error", "Check the ignition and the protocol setting; try protocol 'auto'."),
    "E_ELM_BUFFER_FULL": ("Adapter buffer overflow", "Retry with a shorter request or a slower polling interval."),
    "E_ELM_DATA_ERROR": ("Corrupted reply from the vehicle", "Retry. Repeated errors point to a poor connection or a faulty adapter."),
    "E_ELM_LOW_VOLTAGE": ("Adapter reset: low supply voltage", "Check the vehicle battery and the OBD-II connector, then reconnect."),
    "E_ELM_UNKNOWN_COMMAND": ("The adapter did not understand the command", "The adapter may be a limited clone. Use the standard OBD-II functions only."),
    "E_EMULATOR_START": ("The simulator could not start", "Install the engine requirements (pyyaml, pyserial) and check the Logs page."),
    "E_EMULATOR_NOT_RUNNING": ("The simulator is not running", "Start it on the Simulator page."),
    "E_SESSION_NOT_FOUND": ("Session not found", "Refresh the sessions list."),
    "E_DATA_UNAVAILABLE": ("Reference data is not available", "Check that the data folder of the installation is intact."),
    "E_UNSUPPORTED": ("Not supported", "This function is not implemented yet; see the Roadmap page."),
}


@dataclass
class StructuredError:
    code: str
    title: str
    what: str
    interface: str
    reason: str
    details: str
    action: str
    recoverable: bool = True

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "StructuredError":
        return cls(
            code=str(data.get("code", "E_INTERNAL")),
            title=str(data.get("title", "")),
            what=str(data.get("what", "")),
            interface=str(data.get("interface", "")),
            reason=str(data.get("reason", "")),
            details=str(data.get("details", "")),
            action=str(data.get("action", "")),
            recoverable=bool(data.get("recoverable", True)),
        )

    def user_message(self) -> str:
        parts = [self.title]
        if self.what:
            parts.append(self.what)
        if self.reason:
            parts.append(f"Reason: {self.reason}")
        if self.action:
            parts.append(f"What to do: {self.action}")
        return "\n".join(parts)


class WwdiagError(Exception):
    """An error that is safe to show to a user."""

    def __init__(
        self,
        code: str,
        *,
        what: str = "",
        interface: str = "",
        reason: str = "",
        details: str = "",
        action: str | None = None,
        recoverable: bool = True,
        title: str | None = None,
    ) -> None:
        default_title, default_action = CATALOG.get(code, CATALOG["E_INTERNAL"])
        self.error = StructuredError(
            code=code,
            title=title or default_title,
            what=what,
            interface=interface,
            reason=reason,
            details=details,
            action=action if action is not None else default_action,
            recoverable=recoverable,
        )
        super().__init__(f"{self.error.title}: {what}" if what else self.error.title)

    @property
    def code(self) -> str:
        return self.error.code

    def to_dict(self) -> dict[str, Any]:
        return self.error.to_dict()


def from_exception(exc: BaseException, *, what: str = "", interface: str = "") -> WwdiagError:
    """Translate an arbitrary exception into a user-safe :class:`WwdiagError`."""
    if isinstance(exc, WwdiagError):
        return exc
    technical = f"{type(exc).__name__}: {exc}"
    if isinstance(exc, ConnectionRefusedError):
        return WwdiagError("E_TRANSPORT_CONNECT", what=what, interface=interface,
                           reason="The device refused the connection (nothing is listening on that port).", details=technical)
    if isinstance(exc, socket.gaierror):
        return WwdiagError("E_TRANSPORT_CONNECT", what=what, interface=interface,
                           reason="The host name or address could not be resolved.", details=technical)
    if isinstance(exc, (socket.timeout, TimeoutError)):
        return WwdiagError("E_TRANSPORT_TIMEOUT", what=what, interface=interface,
                           reason="No answer within the timeout.", details=technical)
    if isinstance(exc, (ConnectionResetError, BrokenPipeError, ConnectionAbortedError)):
        return WwdiagError("E_TRANSPORT_CLOSED", what=what, interface=interface,
                           reason="The other side closed the connection.", details=technical)
    if isinstance(exc, PermissionError):
        return WwdiagError("E_TRANSPORT_IO", what=what, interface=interface,
                           reason="Access to the port was denied.", details=technical)
    if isinstance(exc, FileNotFoundError):
        return WwdiagError("E_TRANSPORT_IO", what=what, interface=interface,
                           reason="The port does not exist.", details=technical)
    if type(exc).__name__ == "SerialException":
        return WwdiagError("E_TRANSPORT_IO", what=what, interface=interface,
                           reason="The serial port could not be used.", details=technical)
    if isinstance(exc, OSError):
        unreachable = {errno.ENETUNREACH, errno.EHOSTUNREACH, errno.ENETDOWN, 10051, 10065}
        if exc.errno in unreachable or getattr(exc, "winerror", None) in unreachable:
            return WwdiagError("E_TRANSPORT_CONNECT", what=what, interface=interface,
                               reason="The network is unreachable.", details=technical)
        return WwdiagError("E_TRANSPORT_IO", what=what, interface=interface,
                           reason="An input/output error occurred.", details=technical)
    return WwdiagError("E_INTERNAL", what=what or "An unexpected error occurred.", interface=interface,
                       reason="The engine hit a condition it does not handle.", details=technical, recoverable=False)
