"""ELM327 constants carried over unchanged from the original scanner (obd_scan.py)."""

from __future__ import annotations

DEFAULT_AT_TIMEOUT = 4.0
DEFAULT_OBD_TIMEOUT = 12.0
DEFAULT_OBD_FAST_TIMEOUT = 6.0
DEFAULT_OBD_RETRY_TIMEOUT = 20.0

# Lines that mean "no usable data". The original set plus the other well-known ELM327 status lines.
OBD_FAIL_MARKERS = frozenset({
    "SEARCHING...", "SEARCHING", "STOPPED", "NO DATA", "UNABLE TO CONNECT", "ERROR", "?", "",
    "BUS BUSY", "BUS ERROR", "CAN ERROR", "BUFFER FULL", "DATA ERROR", "<DATA ERROR", "FB ERROR", "LV RESET",
})

INIT_COMMANDS_BASE = ("ATZ", "ATE0", "ATL0", "ATS0", "ATH1")
INIT_COMMANDS_TAIL = ("ATDPN", "ATI", "AT@1")

PROTOCOL_MAP = {
    "auto": "ATSP0",
    "0": "ATSP0",
    "6": "ATSP6",
    "7": "ATSP7",
    "3": "ATSP3",
}
PROTOCOL_FALLBACKS = ("ATSP6", "ATSP7", "ATSP0")


def protocols_to_try(atsp_cmd: str) -> tuple[str, ...]:
    """Prefer fixed CAN first — ATSP0 auto-search costs 10–30 s on many adapters."""
    if atsp_cmd == "ATSP0":
        return PROTOCOL_FALLBACKS
    return (atsp_cmd,)


def build_init_commands(atsp: str, *, include_atz: bool = True) -> tuple[str, ...]:
    base = INIT_COMMANDS_BASE if include_atz else INIT_COMMANDS_BASE[1:]
    return base + (atsp,) + INIT_COMMANDS_TAIL
