"""ELM327 status lines -> structured errors with suggested actions."""

from __future__ import annotations

import re

from ...core.errors import WwdiagError

# (regex on an upper-cased line, canonical status, error code)
_RULES: list[tuple[str, str, str]] = [
    (r"^UNABLE TO CONNECT", "UNABLE_TO_CONNECT", "E_ECU_NO_RESPONSE"),
    (r"^BUS INIT", "BUS_INIT_ERROR", "E_ECU_NO_RESPONSE"),
    (r"^STOPPED$", "STOPPED", "E_ECU_NO_RESPONSE"),
    (r"^BUS BUSY", "BUS_BUSY", "E_ELM_BUS_BUSY"),
    (r"^(BUS|CAN|FB) ERROR", "BUS_ERROR", "E_ELM_CAN_ERROR"),
    (r"^BUFFER FULL", "BUFFER_FULL", "E_ELM_BUFFER_FULL"),
    (r"^<?DATA ERROR", "DATA_ERROR", "E_ELM_DATA_ERROR"),
    (r"^LV RESET", "LOW_VOLTAGE_RESET", "E_ELM_LOW_VOLTAGE"),
    (r"^\?$", "UNKNOWN_COMMAND", "E_ELM_UNKNOWN_COMMAND"),
    (r"^NO DATA", "NO_DATA", "E_ECU_NO_RESPONSE"),
]

_REASONS = {
    "UNABLE_TO_CONNECT": "The adapter could not find a supported protocol on the vehicle bus.",
    "BUS_INIT_ERROR": "The adapter could not initialise communication with the vehicle.",
    "STOPPED": "The request was interrupted before an ECU answered.",
    "BUS_BUSY": "The vehicle bus is too busy or not idle.",
    "BUS_ERROR": "The adapter detected an electrical/protocol error on the bus.",
    "BUFFER_FULL": "The adapter's internal buffer overflowed.",
    "DATA_ERROR": "The reply from the vehicle was corrupted.",
    "LOW_VOLTAGE_RESET": "The adapter restarted because its supply voltage dropped.",
    "UNKNOWN_COMMAND": "The adapter answered '?' — it does not understand the command.",
    "NO_DATA": "The vehicle did not answer this request.",
}


def classify_status(response: str) -> str | None:
    """Return the canonical ELM327 status contained in *response*, or ``None``."""
    for line in response.upper().splitlines():
        line = line.strip()
        for pattern, status, _ in _RULES:
            if re.search(pattern, line):
                return status
    return None


def status_error(status: str, *, command: str = "", interface: str = "") -> WwdiagError:
    code = next((c for _, s, c in _RULES if s == status), "E_INTERNAL")
    what = f"The request '{command}' failed." if command else "The request failed."
    return WwdiagError(code, what=what, interface=interface, reason=_REASONS.get(status, status), details=f"ELM327 status: {status}")
