import json
import socket
import threading
import time

import pytest

from wwdiag.core import (CancelToken, EventBus, OperationCancelled, OperationSafety, SafetyGate, StructuredError,
                         WwdiagError, classify_kwp1281, classify_obd, classify_uds, from_exception)
from wwdiag.core.errors import CATALOG
from wwdiag.core.safety import AuditLog, KWP1281_FUNCTIONS


# ---------------------------------------------------------------- errors
def test_structured_error_has_every_field_the_ui_needs():
    err = WwdiagError("E_TRANSPORT_CONNECT", what="Could not open the TCP connection.", interface="TCP 192.168.0.10:35000",
                      reason="Timed out", details="TimeoutError: x")
    d = err.to_dict()
    assert set(d) == {"code", "title", "what", "interface", "reason", "details", "action", "recoverable"}
    assert d["title"] == CATALOG["E_TRANSPORT_CONNECT"][0]
    assert d["action"], "every error carries a suggested action"
    assert "TCP 192.168.0.10:35000" in err.error.user_message() or d["interface"]


def test_every_catalog_entry_has_title_and_action():
    for code, (title, action) in CATALOG.items():
        assert code.startswith("E_") and title and action, code


@pytest.mark.parametrize("exc,code", [
    (ConnectionRefusedError("refused"), "E_TRANSPORT_CONNECT"),
    (socket.gaierror("no such host"), "E_TRANSPORT_CONNECT"),
    (socket.timeout("timed out"), "E_TRANSPORT_TIMEOUT"),
    (ConnectionResetError("reset"), "E_TRANSPORT_CLOSED"),
    (PermissionError("denied"), "E_TRANSPORT_IO"),
    (FileNotFoundError("COM99"), "E_TRANSPORT_IO"),
    (RuntimeError("boom"), "E_INTERNAL"),
])
def test_exceptions_map_to_user_safe_codes(exc, code):
    err = from_exception(exc, what="doing x", interface="TCP host:1")
    assert err.code == code
    assert err.error.details.startswith(type(exc).__name__), "technical detail is kept for the log"
    assert "Traceback" not in json.dumps(err.to_dict())


def test_from_exception_is_idempotent():
    err = WwdiagError("E_BUSY", what="x")
    assert from_exception(err) is err


# ---------------------------------------------------------------- cancellation / events
def test_cancel_token_raises_structured_cancellation():
    token = CancelToken()
    token.raise_if_cancelled()
    token.cancel()
    with pytest.raises(OperationCancelled) as info:
        token.raise_if_cancelled()
    assert info.value.code == "E_CANCELLED"
    assert token.wait(0.01) is True


def test_event_bus_isolates_broken_subscribers():
    bus, seen = EventBus(), []
    bus.subscribe(lambda e: 1 / 0)
    unsubscribe = bus.subscribe(seen.append)
    bus.publish({"type": "a"})
    unsubscribe()
    bus.publish({"type": "b"})
    assert seen == [{"type": "a"}]


# ---------------------------------------------------------------- safety classification
R, W, D = OperationSafety.READ, OperationSafety.WRITE, OperationSafety.DANGEROUS


@pytest.mark.parametrize("cmd,expected", [
    ("0100", R), ("0105", R), ("02 00", R), ("03", R), ("04", W), ("06 00", R), ("07", R), ("08 01", D),
    ("0902", R), ("0A", R), ("ATZ", R), ("ATE0", R), ("ATPP 0C SV 62", W),
    ("22F190", R), ("1001", R), ("1003", W), ("1002", W), ("1101", W), ("14FFFFFF", W), ("2701", D), ("2702AABB", D),
    ("2EF19031", D), ("2F0101", D), ("3101FF00", D), ("3E00", R), ("8501", W), ("8701", D),
    ("zzz", D), ("FF", D),
])
def test_obd_and_uds_classification(cmd, expected):
    assert classify_obd(cmd) is expected


def test_uds_subfunction_sensitive_rules():
    assert classify_uds(0x10, 0x01) is R and classify_uds(0x10, 0x03) is W
    assert classify_uds(0x83, 0x01) is R and classify_uds(0x83, 0x04) is W
    assert classify_uds(0x10, 0x81) is R, "suppress-positive-response bit is ignored"


def test_unknown_services_fail_safe_to_dangerous():
    assert classify_uds(0x7F) is D and classify_kwp1281("does_not_exist") is D


def test_kwp1281_table_matches_audit():
    for fn in ("login", "recode", "adapt", "test_adaptation", "basic_setting", "output_tests"):
        assert KWP1281_FUNCTIONS[fn] is D
    assert KWP1281_FUNCTIONS["clear_faults"] is W
    assert all(KWP1281_FUNCTIONS[f] is R for f in ("read_faults", "read_group", "read_rom", "read_adaptation", "read_identification"))


# ---------------------------------------------------------------- confirmation gate
class Clock:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t


def test_gate_requires_a_token():
    gate = SafetyGate()
    with pytest.raises(WwdiagError) as info:
        gate.consume(None, "obd.dtc.clear", {"connection_id": "c1"})
    assert info.value.code == "E_CONFIRMATION_REQUIRED"


def test_gate_token_is_single_use_and_bound_to_parameters():
    gate = SafetyGate()
    params = {"connection_id": "c1"}
    conf = gate.request("obd.dtc.clear", params, safety=W, summary="Clear DTCs", warnings=["Erases freeze frame"])
    assert conf.to_dict()["safety"] == "write" and conf.warnings == ["Erases freeze frame"]
    # different parameters -> rejected (and the token is burnt)
    with pytest.raises(WwdiagError) as info:
        gate.consume(conf.token, "obd.dtc.clear", {"connection_id": "OTHER"})
    assert info.value.code == "E_CONFIRMATION_INVALID"
    with pytest.raises(WwdiagError):
        gate.consume(conf.token, "obd.dtc.clear", params)  # burnt

    conf2 = gate.request("obd.dtc.clear", params, safety=W, summary="s")
    assert gate.consume(conf2.token, "obd.dtc.clear", dict(params, confirmation_token=conf2.token)) is W
    with pytest.raises(WwdiagError):
        gate.consume(conf2.token, "obd.dtc.clear", params)  # single use


def test_gate_token_expires_and_is_bound_to_operation():
    clock = Clock()
    gate = SafetyGate(ttl=60, clock=clock)
    conf = gate.request("obd.dtc.clear", {}, safety=W, summary="s")
    clock.t += 61
    with pytest.raises(WwdiagError) as info:
        gate.consume(conf.token, "obd.dtc.clear", {})
    assert info.value.code == "E_CONFIRMATION_INVALID"
    conf = gate.request("obd.dtc.clear", {}, safety=W, summary="s")
    with pytest.raises(WwdiagError):
        gate.consume(conf.token, "uds.write", {})


def test_gate_refuses_confirmation_for_read_operations():
    with pytest.raises(WwdiagError):
        SafetyGate().request("obd.scan.start", {}, safety=R, summary="s")


def test_every_confirmation_step_is_audited(tmp_path):
    audit = AuditLog(tmp_path / "audit.jsonl")
    gate = SafetyGate(audit=audit)
    conf = gate.request("obd.dtc.clear", {"a": 1}, safety=W, summary="Clear DTCs")
    gate.consume(conf.token, "obd.dtc.clear", {"a": 1})
    outcomes = [e["outcome"] for e in audit.entries]
    assert outcomes == ["confirmation_requested", "confirmed"]
    lines = (tmp_path / "audit.jsonl").read_text().splitlines()
    assert [json.loads(l)["outcome"] for l in lines] == outcomes
    assert all("confirmation_token" not in json.loads(l)["params"] for l in lines)
