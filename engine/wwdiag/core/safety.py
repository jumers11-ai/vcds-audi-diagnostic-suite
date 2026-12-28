"""Operation safety classes and the confirmation gate.

Classes follow the WWDIAG rule:

* **READ**       – reads only.
* **WRITE**      – changes ECU state (clear DTCs, reset, session/timing changes).
* **DANGEROUS**  – coding, adaptation, security access, actuator control, basic settings,
                   write/programming.

The tables are derived from the operations that exist in the repository (`udsoncan/client.py`,
`KLineKWP1281Lib.h`, the OBD scanner).  Anything unknown is classified DANGEROUS (fail-safe).
The :class:`SafetyGate` makes it impossible to run WRITE/DANGEROUS operations without an explicit,
single-use, expiring confirmation that is bound to the operation and its parameters.
"""

from __future__ import annotations

import hashlib
import json
import secrets
import threading
import time
from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path
from typing import Any, Callable, Iterable

from .errors import WwdiagError


class OperationSafety(str, Enum):
    READ = "read"
    WRITE = "write"
    DANGEROUS = "dangerous"

    @property
    def needs_confirmation(self) -> bool:
        return self is not OperationSafety.READ


R, W, D = OperationSafety.READ, OperationSafety.WRITE, OperationSafety.DANGEROUS

# ---------------------------------------------------------------------------------------------
# OBD-II (SAE J1979) modes
# ---------------------------------------------------------------------------------------------
_OBD_MODES: dict[int, OperationSafety] = {
    0x01: R,  # current data
    0x02: R,  # freeze frame
    0x03: R,  # stored DTCs
    0x04: W,  # clear DTCs, freeze frame and readiness monitors
    0x05: R,  # O2 sensor monitoring test results
    0x06: R,  # on-board monitor test results
    0x07: R,  # pending DTCs
    0x08: D,  # control of on-board system (actuation)
    0x09: R,  # vehicle information
    0x0A: R,  # permanent DTCs
}

# ---------------------------------------------------------------------------------------------
# UDS (ISO 14229) / KWP2000 services by SID
# ---------------------------------------------------------------------------------------------
_UDS_SERVICES: dict[int, OperationSafety] = {
    0x10: W,   # DiagnosticSessionControl (default session handled separately)
    0x11: W,   # ECUReset
    0x14: W,   # ClearDiagnosticInformation
    0x19: R,   # ReadDTCInformation
    0x22: R,   # ReadDataByIdentifier
    0x23: R,   # ReadMemoryByAddress
    0x24: R,   # ReadScalingDataByIdentifier
    0x27: D,   # SecurityAccess
    0x28: W,   # CommunicationControl
    0x29: D,   # Authentication
    0x2A: R,   # ReadDataByPeriodicIdentifier
    0x2C: D,   # DynamicallyDefineDataIdentifier
    0x2E: D,   # WriteDataByIdentifier
    0x2F: D,   # InputOutputControlByIdentifier (actuators)
    0x31: D,   # RoutineControl
    0x34: D,   # RequestDownload
    0x35: D,   # RequestUpload
    0x36: D,   # TransferData
    0x37: D,   # RequestTransferExit
    0x38: D,   # RequestFileTransfer
    0x3D: D,   # WriteMemoryByAddress
    0x3E: R,   # TesterPresent
    0x83: W,   # AccessTimingParameter (read sub-functions handled separately)
    0x84: D,   # SecuredDataTransmission
    0x85: W,   # ControlDTCSetting
    0x86: W,   # ResponseOnEvent
    0x87: D,   # LinkControl (changes baud rate)
    # KWP2000 (ISO 14230) equivalents
    0x13: R, 0x18: R, 0x1A: R, 0x21: R,
    0x20: W, 0x81: W, 0x82: W,
    0x30: D, 0x3B: D,
}


def classify_uds(sid: int, subfunction: int | None = None) -> OperationSafety:
    """Classify a UDS/KWP2000 request. Unknown services are DANGEROUS."""
    sub = None if subfunction is None else subfunction & 0x7F
    if sid == 0x10 and sub == 0x01:
        return R  # switching to the default session is harmless
    if sid == 0x83 and sub in (0x01, 0x03):
        return R  # read extended / current timing parameters
    return _UDS_SERVICES.get(sid, D)


def classify_obd(command: str) -> OperationSafety:
    """Classify an ELM327 line: an AT command or a hex OBD/UDS request."""
    cmd = "".join(command.split()).upper()
    if not cmd:
        return R
    if cmd.startswith("AT"):
        return W if cmd.startswith("ATPP") else R  # ATPP writes adapter EEPROM parameters
    try:
        raw = bytes.fromhex(cmd if len(cmd) % 2 == 0 else cmd + "0")
    except ValueError:
        return D
    if not raw:
        return R
    mode = raw[0]
    if mode in _OBD_MODES:
        return _OBD_MODES[mode]
    return classify_uds(mode, raw[1] if len(raw) > 1 else None)


# ---------------------------------------------------------------------------------------------
# KWP1281 functions (KLineKWP1281Lib.h)
# ---------------------------------------------------------------------------------------------
KWP1281_FUNCTIONS: dict[str, OperationSafety] = {
    "connect": R, "disconnect": R, "keep_alive": R,
    "read_identification": R, "read_faults": R, "read_group": R, "read_rom": R, "read_adaptation": R,
    "clear_faults": W,
    "test_adaptation": D, "adapt": D, "login": D, "recode": D, "basic_setting": D, "output_tests": D,
}


def classify_kwp1281(function: str) -> OperationSafety:
    return KWP1281_FUNCTIONS.get(function, D)


# ---------------------------------------------------------------------------------------------
# Confirmation gate + audit log
# ---------------------------------------------------------------------------------------------
def params_hash(params: dict[str, Any]) -> str:
    clean = {k: v for k, v in params.items() if k != "confirmation_token"}
    blob = json.dumps(clean, sort_keys=True, default=str, separators=(",", ":"))
    return hashlib.sha256(blob.encode("utf-8")).hexdigest()


@dataclass
class Confirmation:
    token: str
    operation: str
    safety: OperationSafety
    summary: str
    warnings: list[str]
    expires_in: float

    def to_dict(self) -> dict[str, Any]:
        return {
            "token": self.token,
            "operation": self.operation,
            "safety": self.safety.value,
            "summary": self.summary,
            "warnings": list(self.warnings),
            "expires_in": round(self.expires_in, 1),
        }


class AuditLog:
    """Append-only record of every WRITE/DANGEROUS request (JSON lines)."""

    def __init__(self, path: Path | None = None) -> None:
        self.path = path
        self.entries: list[dict[str, Any]] = []
        self._lock = threading.Lock()

    def record(self, operation: str, safety: OperationSafety, params: dict[str, Any], outcome: str, detail: str = "") -> dict[str, Any]:
        entry = {
            "ts": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
            "operation": operation,
            "safety": safety.value,
            "params": {k: v for k, v in params.items() if k != "confirmation_token"},
            "outcome": outcome,
        }
        if detail:
            entry["detail"] = detail
        with self._lock:
            self.entries.append(entry)
            del self.entries[:-500]
            if self.path is not None:
                self.path.parent.mkdir(parents=True, exist_ok=True)
                with self.path.open("a", encoding="utf-8") as fh:
                    fh.write(json.dumps(entry, ensure_ascii=False) + "\n")
        return entry


@dataclass
class _Pending:
    operation: str
    digest: str
    safety: OperationSafety
    expires_at: float


class SafetyGate:
    """Issues and verifies single-use confirmation tokens."""

    def __init__(self, ttl: float = 60.0, clock: Callable[[], float] = time.monotonic, audit: AuditLog | None = None) -> None:
        self.ttl = ttl
        self._clock = clock
        self.audit = audit or AuditLog()
        self._pending: dict[str, _Pending] = {}
        self._lock = threading.Lock()

    def request(self, operation: str, params: dict[str, Any], *, safety: OperationSafety, summary: str,
                warnings: Iterable[str] = ()) -> Confirmation:
        if not safety.needs_confirmation:
            raise WwdiagError("E_INVALID_PARAMS", what=f"'{operation}' is a read-only operation and needs no confirmation.")
        token = secrets.token_urlsafe(16)
        now = self._clock()
        with self._lock:
            self._pending = {t: p for t, p in self._pending.items() if p.expires_at > now}
            self._pending[token] = _Pending(operation, params_hash(params), safety, now + self.ttl)
        self.audit.record(operation, safety, params, "confirmation_requested", summary)
        return Confirmation(token, operation, safety, summary, list(warnings), self.ttl)

    def consume(self, token: str | None, operation: str, params: dict[str, Any]) -> OperationSafety:
        """Validate and burn *token*. Raises ``E_CONFIRMATION_REQUIRED`` / ``E_CONFIRMATION_INVALID``."""
        if not token:
            raise WwdiagError("E_CONFIRMATION_REQUIRED", what=f"'{operation}' changes data in the vehicle and was not confirmed.")
        now = self._clock()
        with self._lock:
            pending = self._pending.pop(token, None)
        if pending is None or pending.expires_at <= now:
            self.audit.record(operation, D, params, "confirmation_rejected", "unknown or expired token")
            raise WwdiagError("E_CONFIRMATION_INVALID", what=f"The confirmation for '{operation}' is unknown or has expired.")
        if pending.operation != operation or pending.digest != params_hash(params):
            self.audit.record(operation, pending.safety, params, "confirmation_rejected", "operation or parameters changed")
            raise WwdiagError("E_CONFIRMATION_INVALID",
                              what=f"The confirmation was issued for a different operation or different parameters than '{operation}'.")
        self.audit.record(operation, pending.safety, params, "confirmed")
        return pending.safety
