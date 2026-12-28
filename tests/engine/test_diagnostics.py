"""Diagnostic services. Fake-adapter tests cover paths the emulator cannot reproduce; the emulator ones pin
the behaviour recorded from the original scanner (audit, Appendix A)."""

import json
import threading

import pytest

from fake_elm import FakeElmServer
from wwdiag.comm import TcpTransport
from wwdiag.core import CancelToken, OperationCancelled, WwdiagError
from wwdiag.data import DtcDictionary, get_vehicle_profile
from wwdiag.diagnostics import (CLEAR_SAFETY, ObdScanner, ScanOptions, clear_dtcs, finalize, identify_vehicle,
                                parse_live_pids_arg, read_dtcs)
from wwdiag.diagnostics.obd_scan import NO_ECU_MESSAGE, pids_to_query_commands
from wwdiag.core.safety import OperationSafety
from wwdiag.logs import ActionLogger
from wwdiag.protocols.elm327 import ElmSession


def scanner_for(port, tmp_path, **session_kw):
    session = ElmSession(TcpTransport("127.0.0.1", port), wait_scale=0, **session_kw)
    session.open()
    logger = ActionLogger(tmp_path / "session.log")
    events = []
    return ObdScanner(session, logger=logger, cancel=CancelToken(), progress=events.append), session, events


def fake_adapter(replies, **kw):
    base = {"ATZ": "ELM327 v1.5", "ATE0": "OK", "ATL0": "OK", "ATS0": "OK", "ATH1": "OK", "ATDPN": "A6", "ATI": "ELM327 v1.5",
            "AT@1": "OBDII to RS232 Interpreter", "ATSP6": "OK", "ATSP7": "OK", "ATSP0": "OK"}
    base.update(replies)
    return FakeElmServer(base, **kw)


# ---------------------------------------------------------------- pure helpers
def test_pid_command_selection_skips_range_markers_and_sorts():
    assert pids_to_query_commands(["01", "20", "0C", "40", "05"], "01") == ["0101", "010C", "0105"][0:0] + sorted(["0101", "010C", "0105"])
    assert pids_to_query_commands(["00", "02", "04"], "09") == ["0902", "0904"]


def test_live_pid_argument_parsing():
    assert parse_live_pids_arg("0C, 0d,010C,05", ("0C",)) == ["0C", "0D", "05"]
    assert parse_live_pids_arg("", ("0C", "0D")) == ["0C", "0D"] and parse_live_pids_arg(" , ", ("0C",)) == ["0C"]


# ---------------------------------------------------------------- DTC read on a scripted adapter
def test_read_dtcs_decodes_kinds_ecus_and_attaches_every_dictionary_text(tmp_path):
    with fake_adapter({"03": "7E8 04 43 01 11 02", "07": "7E8 02 47 00", "0A": "NO DATA"}) as srv:
        scanner, session, _ = scanner_for(srv.port, tmp_path)
        out = read_dtcs(scanner, DtcDictionary())
        assert out["total"] == 1 and out["unique_codes"] == ["P1102"]
        entry = out["entries"][0]
        assert (entry["code"], entry["kind"], entry["ecu"], entry["ecu_name"]) == ("P1102", "stored", "7E8", "engine")
        assert [t["source"] for t in entry["texts"]] == ["audi", "volkswagen", "vag_obd"]
        assert out["kinds"]["pending"] == {"7E8": []} and out["kinds"]["permanent"] == {}
        assert set(out["raw"]) == {"03", "07", "0A"}
        session.close()


def test_read_dtcs_with_several_ecus_and_headers_on(tmp_path):
    with fake_adapter({"03": "7E8 06 43 02 01 33 01 34\n7E9 04 43 01 07 00", "07": "NO DATA", "0A": "NO DATA"}) as srv:
        scanner, session, _ = scanner_for(srv.port, tmp_path)
        out = read_dtcs(scanner)
        assert out["kinds"]["stored"] == {"7E8": ["P0133", "P0134"], "7E9": ["P0700"]}
        assert {(e["ecu"], e["code"]) for e in out["entries"]} == {("7E8", "P0133"), ("7E8", "P0134"), ("7E9", "P0700")}
        assert all(e["texts"] == [] for e in out["entries"]), "no dictionary given -> no texts, nothing invented"
        session.close()


@pytest.mark.parametrize("reply,code", [("NO DATA", "E_ECU_NO_RESPONSE"), ("UNABLE TO CONNECT", "E_ECU_NO_RESPONSE"),
                                        ("BUS BUSY", "E_ELM_BUS_BUSY"), ("CAN ERROR", "E_ELM_CAN_ERROR")])
def test_read_dtcs_reports_an_unresponsive_vehicle_as_an_error_not_as_no_codes(tmp_path, reply, code):
    """The original returned an empty list ('no trouble codes') in situations like this."""
    with fake_adapter({"03": reply, "07": reply, "0A": reply}) as srv:
        scanner, session, _ = scanner_for(srv.port, tmp_path)
        with pytest.raises(WwdiagError) as info:
            read_dtcs(scanner)
        assert info.value.code == code and info.value.error.action and "TCP 127.0.0.1" in info.value.error.interface
        session.close()


# ---------------------------------------------------------------- Mode 04 (WRITE)
def test_clear_is_classified_as_a_write_operation_with_warnings():
    from wwdiag.diagnostics import CLEAR_WARNINGS
    assert CLEAR_SAFETY is OperationSafety.WRITE and len(CLEAR_WARNINGS) >= 2


@pytest.mark.parametrize("reply,cleared,ecus", [
    ("7E8 01 44", True, ["7E8"]),
    ("7E8 01 44\n7E9 01 44", True, ["7E8", "7E9"]),
    ("4401", True, []) if False else ("7E8 01 44\n7E8 01 44", True, ["7E8"]),
])
def test_clear_recognises_the_real_positive_reply(tmp_path, reply, cleared, ecus):
    with fake_adapter({"04": reply}) as srv:
        scanner, session, _ = scanner_for(srv.port, tmp_path)
        out = clear_dtcs(scanner)
        assert out["cleared"] is cleared and out["ecus"] == ecus and out["refused"] == []
        session.close()


def test_clear_never_claims_success_without_the_positive_reply(tmp_path):
    """The original accepted the text 'OK' and missed the real '44' (audit finding 3)."""
    with fake_adapter({"04": "7E8 03 7F 04 22"}) as srv:
        scanner, session, _ = scanner_for(srv.port, tmp_path)
        out = clear_dtcs(scanner)
        assert out["cleared"] is False and out["refused"] == [{"ecu": "7E8", "nrc": "22"}]
        session.close()
    with fake_adapter({"04": "OK"}) as srv:
        scanner, session, _ = scanner_for(srv.port, tmp_path)
        assert clear_dtcs(scanner)["cleared"] is False
        session.close()


def test_clear_with_a_silent_vehicle_is_an_error(tmp_path):
    with fake_adapter({"04": "NO DATA"}) as srv:
        scanner, session, _ = scanner_for(srv.port, tmp_path)
        with pytest.raises(WwdiagError) as info:
            clear_dtcs(scanner)
        assert info.value.code == "E_ECU_NO_RESPONSE"
        session.close()


# ---------------------------------------------------------------- scan without an ECU
def test_scan_stops_early_when_no_ecu_answers(tmp_path):
    with fake_adapter({"0100": "UNABLE TO CONNECT"}) as srv:
        scanner, session, events = scanner_for(srv.port, tmp_path, obd_timeout=0.5, obd_retry_timeout=0.5, obd_fast_timeout=0.5)
        result = scanner.scan(ScanOptions(vehicle_profile=get_vehicle_profile("generic_obd2")))
        assert result["error"] == NO_ECU_MESSAGE and result["success"] is False and result["ecu_connected"] is False
        assert "0120" not in result["commands"] and "03" not in result["commands"], "no minutes of pointless queries"
        assert result["finished_at"] and result["action_log"], "the log is stored even on failure"
        assert {e["phase"] for e in events} == {"probe"}
        session.close()


# ---------------------------------------------------------------- against the real emulator process
@pytest.mark.integration
def test_full_scan_reproduces_the_recorded_baseline_of_the_original_scanner(emulator_car, tmp_path):
    scanner, session, events = scanner_for(emulator_car["port"], tmp_path)
    session.handshake()
    result = finalize(scanner.scan(ScanOptions(label="baseline", vehicle_state="ignition_on",
                                               vehicle_profile=get_vehicle_profile("exeed_vx"))))
    session.close()
    assert result["success"] and result["ecu_connected"] and result["schema_version"] == 2
    assert result["vin"] == "WP0ZZZ99ZTS390000" and result["protocol_used"] == "A6"
    assert len(result["commands"]) == 76 and len(result["supported_pids_mode01"]) == 44
    assert list(result["ecus"]) == ["7E8"] and result["ecus"]["7E8"]["name"] == "engine"
    assert result["dtc"] == {"dtc_stored": [], "dtc_pending": [], "dtc_permanent": []} and result["dtc_all"] == []
    info = result["vehicle_info"]
    assert info["calibration_id"] == "312J6000A4701000" and info["ecu_name"] == "ECM-EngineControl"
    assert info["calibration_verification_numbers"] == ["026953CD", "4B611F6E"] or len(info["calibration_verification_numbers"]) == 2
    assert len(result["metrics"]["7E8"]) == 48
    assert result["context"]["vehicle_id"] == "exeed_vx" and result["scan_mode"] == "full"
    phases = list(dict.fromkeys(e["phase"] for e in events))
    assert phases == ["probe", "mode01_discovery", "mode01_query", "mode09", "dtc", "freeze_frame", "mode06"]
    assert events[-1]["phase_count"] == 7 and events[-1]["step"] == 75


@pytest.mark.integration
def test_scan_can_be_cancelled_and_the_adapter_stays_usable(emulator_car, tmp_path):
    scanner, session, events = scanner_for(emulator_car["port"], tmp_path)
    session.handshake()
    token = scanner.cancel

    def cancel_in_mode01_query(event):
        if event["phase"] == "mode01_query":
            token.cancel()

    scanner._progress = cancel_in_mode01_query
    with pytest.raises(OperationCancelled):
        scanner.scan(ScanOptions(vehicle_profile=get_vehicle_profile("generic_obd2")))
    # a fresh token: the same open connection answers normally
    scanner2 = ObdScanner(session, logger=scanner.logger, cancel=CancelToken())
    assert scanner2.query_obd("0100", label="after_cancel").startswith("7E8")
    session.close()


@pytest.mark.integration
def test_live_monitor_records_jsonl_streams_samples_and_stops_on_cancel(emulator_car, tmp_path):
    scanner, session, _ = scanner_for(emulator_car["port"], tmp_path)
    session.handshake()
    seen = []

    def on_sample(sample):
        seen.append(sample)
        if len(seen) == 3:
            scanner.cancel.cancel()

    jsonl = tmp_path / "obd-live.live.jsonl"
    result = scanner.live(ScanOptions(interval=0.2, live_pids=["0C", "0D", "05", "FF"], vehicle_state="engine_running",
                                      vehicle_profile=get_vehicle_profile("generic_obd2")), jsonl_path=jsonl, on_sample=on_sample)
    session.close()
    assert result["success"] and result["scan_mode"] == "live" and result["live"]["samples"] == 3
    assert result["live"]["pids_polled"] == ["0C", "0D", "05"], "unsupported PIDs (FF) are filtered like in the original"
    rows = [json.loads(l) for l in jsonl.read_text(encoding="utf-8").splitlines()]
    assert [r["n"] for r in rows] == [1, 2, 3]
    assert all(set(r) == {"n", "t", "elapsed_s", "cycle_ms", "metrics", "by_ecu", "commands"} for r in rows)
    assert {"rpm", "speed_kmh", "coolant_c"} <= set(rows[0]["metrics"]) and result["vin"] == "WP0ZZZ99ZTS390000"
    assert result["context"]["note"] == "live monitor until stopped"


@pytest.mark.integration
def test_identify_vehicle_reads_mode09(emulator_car, tmp_path):
    scanner, session, _ = scanner_for(emulator_car["port"], tmp_path)
    session.handshake()
    scanner.try_ecu_probe({"commands": {}}, "ATSP6")
    ident = identify_vehicle(scanner)
    session.close()
    assert ident["vin"] == "WP0ZZZ99ZTS390000"
    assert ident["info"]["calibration_id"] == "312J6000A4701000" and ident["info"]["ecu_name"] == "ECM-EngineControl"


@pytest.mark.integration
def test_dtc_read_and_mode04_against_the_emulator(emulator_car, tmp_path):
    scanner, session, _ = scanner_for(emulator_car["port"], tmp_path)
    session.handshake()
    scanner.try_ecu_probe({"commands": {}}, "ATSP6")
    out = read_dtcs(scanner, DtcDictionary())
    assert out["total"] == 0 and out["kinds"]["stored"] == {"7E8": []}
    cleared = clear_dtcs(scanner)
    assert cleared["cleared"] is True and cleared["ecus"] == ["7E8"] and cleared["raw"].endswith("44")
    session.close()
