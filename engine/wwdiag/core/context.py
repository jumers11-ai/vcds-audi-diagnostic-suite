"""Shared context model: Vehicle -> Connection -> DiagnosticSession -> ECUs -> Operations -> results.

Plain data only (serialised for the UI); no behaviour, no service-locator.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any


@dataclass
class Vehicle:
    vin: str | None = None
    profile_id: str | None = None
    display_name: str | None = None
    info: dict[str, Any] = field(default_factory=dict)  # calibration id, CVN, ECU name, ...

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class Ecu:
    ecu_id: str               # response CAN id as reported by the adapter, e.g. "7E8"
    name: str | None = None   # known role (engine/transmission) or ASAM name from the address book
    request_id: str | None = None
    metrics: dict[str, Any] = field(default_factory=dict)
    dtc: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class ConnectionInfo:
    connection_id: str
    kind: str                  # "tcp" | "serial"
    target: str                # human readable, e.g. "tcp://127.0.0.1:35000"
    adapter_reply: str = ""
    protocol_used: str | None = None
    ecu_connected: bool = False
    simulator: bool = False
    warnings: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class DiagnosticSession:
    session_id: str
    label: str = "unspecified"
    vehicle_state: str = "unknown"
    note: str = ""
    vehicle: Vehicle = field(default_factory=Vehicle)
    ecus: list[Ecu] = field(default_factory=list)
    files: dict[str, str] = field(default_factory=dict)  # json/txt/log/done/live_jsonl paths

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class OperationRecord:
    op_id: str
    kind: str
    safety: str
    status: str = "running"    # running | finished | failed | cancelled
    error: dict[str, Any] | None = None
    result: dict[str, Any] | None = None

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)
