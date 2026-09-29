"""Vehicle identification through Mode 09 (READ): VIN, calibration ID, CVN, ECU name."""

from __future__ import annotations

from typing import Any

from ..protocols.elm327 import is_failed_obd_response
from ..protocols.obd2.decode import decode_vin
from ..protocols.obd2.pids import MODE09_INFO_COMMANDS, decode_mode09
from .obd_scan import ObdScanner


def identify_vehicle(scanner: ObdScanner) -> dict[str, Any]:
    info: dict[str, Any] = {}
    raw: dict[str, str] = {}
    vin = None
    for cmd in MODE09_INFO_COMMANDS:
        scanner.step += 1
        scanner._msg(f"[{scanner.step}] {cmd} (identification)")
        response = scanner.query_obd(cmd, label=cmd)
        raw[cmd] = response
        if is_failed_obd_response(response):
            continue
        if cmd == "0902":
            vin = decode_vin(response)
        info.update({k: v for k, v in decode_mode09(cmd, response).items() if k != "raw_hex"})
    if vin:
        info["vin"] = vin
    return {"vin": vin or info.get("vehicle_identification_number"), "info": info, "raw": raw}
