"""Trouble codes: read (Mode 03/07/0A, READ) and clear (Mode 04, WRITE).

Reading uses the correct decoder of the original repository (``obd_decode.parse_dtcs``: headers,
several ECUs, ISO-TP, count byte).  The GUI path of the original (``DTCHandler``) returned an empty
list when headers were on and could not recognise the positive reply of Mode 04 — see audit findings
1-3.  Clearing here recognises the real positive reply ``44`` per ECU and never claims success without it.

``clear`` is a WRITE operation: the RPC layer requires a confirmation token before it is called.
"""

from __future__ import annotations

from typing import Any

from ..core.errors import WwdiagError
from ..core.safety import OperationSafety
from ..data.dtc_dictionary import DtcDictionary
from ..protocols.elm327 import is_failed_obd_response
from ..protocols.elm327.status import classify_status, status_error
from ..protocols.obd2.decode import ECU_NAMES, parse_dtcs
from ..protocols.obd2.pids import _parse_response_frames as parse_frames, strip_isotp
from .obd_scan import DTC_COMMANDS, ObdScanner

KIND_BY_CMD = {"03": "stored", "07": "pending", "0A": "permanent"}

CLEAR_WARNINGS = (
    "Erases the stored, pending and permanent-status DTC information the ECU allows to clear, and the freeze-frame data.",
    "Resets the emission readiness monitors — an emissions inspection may fail until the vehicle completes its drive cycles.",
    "Cleared codes return if the fault is still present. Read and save the codes first (a scan does this).",
)
CLEAR_SAFETY = OperationSafety.WRITE


def _raise_if_all_failed(responses: dict[str, str], interface: str) -> None:
    if all(is_failed_obd_response(r) for r in responses.values()):
        status = next((s for s in (classify_status(r) for r in responses.values()) if s and s != "NO_DATA"), None)
        if status:
            raise status_error(status, interface=interface)
        raise WwdiagError("E_ECU_NO_RESPONSE", what="No ECU answered the DTC requests.", interface=interface,
                          reason="All of 03/07/0A returned no data.")


def read_dtcs(scanner: ObdScanner, dictionary: DtcDictionary | None = None, *, brands: list[str] | None = None) -> dict[str, Any]:
    """Read stored (03), pending (07) and permanent (0A) DTCs from every responding ECU."""
    raw: dict[str, str] = {}
    kinds: dict[str, dict[str, list[str]]] = {}
    for cmd, label in DTC_COMMANDS:
        scanner.step += 1
        scanner._msg(f"[{scanner.step}] {cmd} ({label})")
        response = scanner.query_obd(cmd, label=label)
        raw[cmd] = response
        kinds[KIND_BY_CMD[cmd]] = parse_dtcs(response)
    _raise_if_all_failed(raw, scanner.session.description)

    entries: list[dict[str, Any]] = []
    for kind, per_ecu in kinds.items():
        for ecu, codes in per_ecu.items():
            for code in codes:
                texts = [t.to_dict() for t in dictionary.lookup(code, brands)] if dictionary else []
                entries.append({"code": code, "kind": kind, "ecu": ecu, "ecu_name": ECU_NAMES.get(ecu), "texts": texts})
    return {
        "kinds": kinds,
        "entries": entries,
        "total": len(entries),
        "unique_codes": sorted({e["code"] for e in entries}),
        "raw": raw,
    }


def clear_dtcs(scanner: ObdScanner) -> dict[str, Any]:
    """Mode 04. WRITE operation — call only after :class:`~wwdiag.core.safety.SafetyGate` consumed a token."""
    scanner.step += 1
    scanner._msg(f"[{scanner.step}] 04 (clear DTCs)")
    response = scanner.query_obd("04", label="dtc_clear")
    if is_failed_obd_response(response):
        status = classify_status(response)
        raise status_error(status or "NO_DATA", command="04", interface=scanner.session.description)
    cleared: list[str] = []
    refused: list[dict[str, Any]] = []
    for ecu, frames in parse_frames(response).items():
        for frame in frames:
            payload = strip_isotp(frame)
            if payload[:1] == [0x44]:
                if ecu not in cleared:
                    cleared.append(ecu)
            elif payload[:2] == [0x7F, 0x04]:
                refused.append({"ecu": ecu, "nrc": f"{payload[2]:02X}" if len(payload) > 2 else None})
    if scanner.logger is not None:
        scanner.logger.info("dtc_clear", "cleared" if cleared else "not confirmed", cleared=cleared, refused=refused)
    return {"cleared": bool(cleared), "ecus": cleared, "refused": refused, "raw": response}
