"""ELM327 adapter protocol: AT handshake, prompt-aware reading, response classification."""

from .constants import (
    DEFAULT_AT_TIMEOUT, DEFAULT_OBD_FAST_TIMEOUT, DEFAULT_OBD_RETRY_TIMEOUT, DEFAULT_OBD_TIMEOUT,
    INIT_COMMANDS_BASE, INIT_COMMANDS_TAIL, PROTOCOL_FALLBACKS, PROTOCOL_MAP,
    build_init_commands, protocols_to_try,
)
from .session import ElmSession, clean_elm, has_ecu_hex, is_failed_obd_response, prompt_seen, recv_complete
from .status import classify_status, status_error

__all__ = [
    "ElmSession", "clean_elm", "has_ecu_hex", "is_failed_obd_response", "prompt_seen", "recv_complete",
    "classify_status", "status_error", "build_init_commands", "protocols_to_try",
    "DEFAULT_AT_TIMEOUT", "DEFAULT_OBD_TIMEOUT", "DEFAULT_OBD_FAST_TIMEOUT", "DEFAULT_OBD_RETRY_TIMEOUT",
    "INIT_COMMANDS_BASE", "INIT_COMMANDS_TAIL", "PROTOCOL_MAP", "PROTOCOL_FALLBACKS",
]
