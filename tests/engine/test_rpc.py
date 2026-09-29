"""The JSON-RPC worker as the desktop app uses it: real subprocess, real stdio, real emulator process."""

import json
import socket
import time

import pytest

from rpc_client import EngineProcess, RpcError


@pytest.fixture()
def engine(tmp_path):
    pytest.importorskip("yaml", reason="the emulator needs pyyaml")
    eng = EngineProcess(tmp_path / "home")
    yield eng
    eng.close()


@pytest.fixture()
def connected(engine):
    port = engine.call("emulator.start", scenario="car")["port"]
    done = engine.run_op("connection.open", kind="tcp", host="127.0.0.1", port=port)
    assert done["status"] == "finished", done
    return engine, done["result"]


def test_hello_and_registry(engine):
    hello = engine.call("system.hello")
    assert hello["name"] == "wwdiag-engine" and hello["protocol_version"] == 1
    for m in ("connection.open", "obd.scan.start", "obd.dtc.clear", "safety.request", "sessions.compare", "data.dtc.lookup"):
        assert m in hello["methods"]
    caps = engine.call("system.capabilities")
    assert len(caps["capabilities"]) == 53 and set(caps["statuses"]) == {"EXISTING", "EXISTING_NEEDS_REFACTOR", "PARTIAL", "FUTURE", "UNKNOWN"}


def test_stdout_carries_protocol_messages_only(engine):
    engine.call("system.hello")
    engine.call("data.dtc.stats")
    assert engine.stdout_lines and all(json.loads(l) for l in engine.stdout_lines)


def test_unknown_method_and_bad_input_are_structured_errors(engine):
    with pytest.raises(RpcError) as info:
        engine.call("does.not.exist")
    assert info.value.data["code"] == "E_UNKNOWN_METHOD" and info.value.data["action"]
    with pytest.raises(RpcError) as info:
        engine.call("data.dtc.lookup")  # missing 'code'
    assert info.value.data["code"] == "E_INVALID_PARAMS" and "code" in info.value.data["what"]
    with pytest.raises(RpcError) as info:
        engine.call("obd.scan.start")  # not connected
    assert info.value.data["code"] == "E_NOT_CONNECTED"
    assert "Traceback" not in json.dumps(info.value.error)


def test_unreachable_adapter_is_reported_with_interface_reason_and_action(engine):
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    with pytest.raises(RpcError) as info:
        engine.call("adapters.probe", url=f"tcp://127.0.0.1:{port}")
    d = info.value.data
    assert d["code"] == "E_TRANSPORT_CONNECT" and f"127.0.0.1:{port}" in d["interface"] and d["reason"] and d["action"]
    done = engine.run_op("connection.open", kind="tcp", host="127.0.0.1", port=port)
    assert done["status"] == "failed" and done["error"]["code"] == "E_TRANSPORT_CONNECT"
    assert engine.call("connection.status") == {"connected": False}


def test_reference_data_methods(engine):
    texts = engine.call("data.dtc.lookup", code="P1102")["texts"]
    assert [t["source"] for t in texts] == ["audi", "volkswagen", "vag_obd"] and all(t["source_label"] for t in texts)
    assert engine.call("data.dtc.kwp", code=0x0001)["text"]["text"] == "Brake Control Unit"
    assert len(engine.call("data.dtc.search", query="brake", source="vag_kwp", limit=5)["results"]) == 5
    assert engine.call("data.dtc.stats")["sources"]["vag_kwp"]["entries"] == 4825
    ecus = engine.call("data.ecus", query="EnginContr")["ecus"]
    assert ecus and ecus[0]["request_ids"]
    profiles = engine.call("data.profiles")
    assert profiles["default"] == "generic_obd2" and {p["id"] for p in profiles["profiles"]} == {"generic_obd2", "exeed_vx", "honda_civic_2013"}
    assert engine.call("adapters.defaults")["ports"] == [35000, 23]
    assert isinstance(engine.call("adapters.serial_ports")["ports"], list)


def test_simulator_connection_scan_sessions_and_compare(connected, tmp_path):
    engine, conn = connected
    assert conn["simulator"] is True and conn["ecu_connected"] is True and conn["protocol_used"] == "A6"
    assert conn["adapter_reply"].endswith("ELM327 v1.5")
    assert engine.call("connection.status")["connected"] is True

    first = engine.run_op("obd.scan.start", label="rpc-a", state="ignition_on", note="first")
    assert first["status"] == "finished", first
    r = first["result"]
    assert r["success"] and r["vin"] == "WP0ZZZ99ZTS390000" and r["simulator"] is True and r["supported_pids_mode01"] == 44
    assert set(r["files"]) == {"json", "txt", "log", "done"} and all(__import__("pathlib").Path(p).exists() for p in r["files"].values())
    assert "generic" in r["files"]["json"], "neutral profile dumps into its own sub-folder"
    progress = engine.events_of("operation.progress", first["op_id"])
    assert [e["phase"] for e in progress][0] == "probe" and progress[-1]["phase"] == "mode06" and progress[-1]["phase_count"] == 7
    assert any(e["type"] == "log" and e["action"] == "elm" for e in engine.all_events), "commands are streamed to the log page"

    second = engine.run_op("obd.scan.start", label="rpc-b", state="engine_idle")
    assert second["status"] == "finished"
    listing = engine.call("sessions.list")["sessions"]
    assert [s["label"] for s in listing] == ["rpc-b", "rpc-a"], "newest first"
    assert listing[1]["vin"] == "WP0ZZZ99ZTS390000" and listing[1]["vehicle_id"] == "generic_obd2"
    a, b = r["session_id"], second["result"]["session_id"]
    assert a != b
    got = engine.call("sessions.get", session_id=a)
    assert got["vin"] == "WP0ZZZ99ZTS390000" and "commands" not in got and "action_log" not in got
    assert "commands" in engine.call("sessions.get", session_id=a, full=True)
    diff = engine.call("sessions.compare", left=a, right=b)
    assert diff["label"] == ["rpc-a", "rpc-b"] and diff["state"] == ["ignition_on", "engine_idle"] and "7E8" in diff["ecus"]
    assert diff["dtc"]["unchanged"] is True


def test_identify_and_dtc_read(connected):
    engine, _ = connected
    ident = engine.run_op("obd.identify")
    assert ident["status"] == "finished" and ident["result"]["vin"] == "WP0ZZZ99ZTS390000"
    assert ident["result"]["info"]["ecu_name"] == "ECM-EngineControl" and ident["result"]["simulator"] is True
    dtc = engine.run_op("obd.dtc.read")
    assert dtc["status"] == "finished" and dtc["result"]["total"] == 0 and dtc["result"]["kinds"]["stored"] == {"7E8": []}


def test_write_operation_requires_a_confirmation_token_and_is_audited(connected, tmp_path):
    engine, _ = connected
    with pytest.raises(RpcError) as info:
        engine.call("obd.dtc.clear")
    assert info.value.data["code"] == "E_CONFIRMATION_REQUIRED"
    with pytest.raises(RpcError) as info:
        engine.call("obd.dtc.clear", confirmation_token="forged")
    assert info.value.data["code"] == "E_CONFIRMATION_INVALID"

    request = engine.call("safety.request", operation="obd.dtc.clear")
    assert request["safety"] == "write" and "SIMULATOR" in request["summary"] and len(request["warnings"]) >= 2
    done = engine.run_op("obd.dtc.clear", confirmation_token=request["token"])
    assert done["status"] == "finished" and done["result"]["cleared"] is True and done["result"]["ecus"] == ["7E8"]
    assert done["safety"] == "write"
    with pytest.raises(RpcError) as info:  # single use
        engine.call("obd.dtc.clear", confirmation_token=request["token"])
    assert info.value.data["code"] == "E_CONFIRMATION_INVALID"
    with pytest.raises(RpcError) as info:  # read operations have no confirmation flow
        engine.call("safety.request", operation="obd.scan.start")
    assert info.value.data["code"] == "E_INVALID_PARAMS"

    audit = [json.loads(l) for l in (tmp_path / "home" / "audit.jsonl").read_text(encoding="utf-8").splitlines()]
    outcomes = [e["outcome"] for e in audit if e["operation"] == "obd.dtc.clear"]
    assert outcomes[:3] == ["confirmation_rejected", "confirmation_requested", "confirmed"] and "cleared" in outcomes


def test_live_stream_cancel_and_busy_adapter(connected):
    engine, _ = connected
    started = engine.call("obd.live.start", pids=["0C", "0D", "05"], interval=0.2)
    op_id = started["op_id"]
    deadline = time.time() + 30
    while len(engine.events_of("operation.sample", op_id)) < 3 and time.time() < deadline:
        time.sleep(0.05)
    samples = engine.events_of("operation.sample", op_id)
    assert len(samples) >= 3 and "rpm" in samples[0]["sample"]["metrics"]
    with pytest.raises(RpcError) as info:  # only one operation may use the adapter
        engine.call("obd.scan.start")
    assert info.value.data["code"] == "E_BUSY"
    assert engine.call("operation.cancel", op_id=op_id) == {"cancelled": True}
    done = engine.wait_finished(op_id)
    assert done["status"] == "finished" and done["result"]["success"] and done["result"]["samples"] >= 3
    assert done["result"]["files"]["live_jsonl"].endswith(".live.jsonl")
    assert engine.call("sessions.live_samples", session_id=done["result"]["session_id"], limit=2)["samples"]


def test_scan_cancellation_is_reported_as_cancelled_and_leaves_no_session_files(connected):
    engine, _ = connected
    op_id = engine.call("obd.scan.start")["op_id"]
    deadline = time.time() + 30
    while not engine.events_of("operation.progress", op_id) and time.time() < deadline:
        time.sleep(0.02)
    engine.call("operation.cancel", op_id=op_id)
    done = engine.wait_finished(op_id)
    assert done["status"] == "cancelled" and done["error"]["code"] == "E_CANCELLED"
    assert engine.call("sessions.list")["sessions"] == []
    assert engine.run_op("obd.dtc.read")["status"] == "finished", "the connection survives a cancelled operation"


def test_stopping_the_simulator_closes_the_simulated_connection(connected):
    engine, _ = connected
    assert engine.call("emulator.stop") == {"running": False}
    assert engine.call("connection.status") == {"connected": False}
    assert engine.call("emulator.status") == {"running": False}
    events = [e["type"] for e in engine.all_events]
    assert "emulator.changed" in events and "connection.changed" in events


def test_logs_tail(connected):
    engine, _ = connected
    entries = engine.call("logs.tail", n=50)["entries"]
    assert entries and all({"ts", "level", "action", "seq"} <= set(e) for e in entries)
    later = engine.call("logs.tail", min_seq=entries[-1]["seq"])["entries"]
    assert all(e["seq"] > entries[-1]["seq"] for e in later)
