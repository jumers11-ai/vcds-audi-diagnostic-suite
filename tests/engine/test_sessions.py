import json
from datetime import datetime
from pathlib import Path

import pytest

from wwdiag.core import WwdiagError
from wwdiag.data import get_vehicle_profile
from wwdiag.files.sessions import SessionStore, compare_sessions, read_live_samples, render_report
from wwdiag.protocols.obd2 import enrich_scan_result

VIN_FRAMES = "7E8 10 14 49 02 01 57 50 30\n7E8 21 5A 5A 5A 39 39 5A 54\n7E8 22 53 33 39 30 30 30 30"


def make_result(session_id="20260929-101500", vehicle="exeed_vx", coolant=0x44, dtc=None, label="baseline"):
    profile = get_vehicle_profile(vehicle)
    commands = {
        "0100": "7E8 06 41 00 BE 1F A8 13", "010C": "7E8 04 41 0C 1A F8", "010D": "7E8 03 41 0D 37",
        "0105": f"7E8 03 41 05 {coolant:02X}", "0902": VIN_FRAMES,
        "03": f"7E8 04 43 01 {dtc}" if dtc else "7E8 02 43 00", "07": "7E8 02 47 00", "0A": "NO DATA",
    }
    raw = {
        "schema_version": 2, "session_id": session_id, "started_at": "2026-09-29T10:15:00+00:00",
        "finished_at": "2026-09-29T10:16:00+00:00", "vehicle_profile": profile.to_context(),
        "context": {"label": label, "vehicle_state": "ignition_on", "note": "", "vehicle_id": profile.id,
                    "vehicle_display": profile.display_name},
        "adapter": {"host": "127.0.0.1", "port": 35000}, "commands": commands,
        "dtc": {"dtc_stored": ["P0301"] if dtc else [], "dtc_pending": [], "dtc_permanent": []},
        "protocol_used": "A6", "scan_mode": "full", "ecu_connected": True, "success": True, "warnings": [],
        "wifi_ssid": None, "local_ip": None, "action_log": [],
    }
    return enrich_scan_result(raw)


def test_write_outputs_creates_every_original_artifact(tmp_path):
    store = SessionStore(tmp_path)
    result = make_result()
    base = tmp_path / "obd-20260929-101500"
    json_path, txt_path, log_path = store.write_outputs(result, base, now=lambda: datetime(2026, 9, 29, 12, 0))
    assert json_path.name == "obd-20260929-101500.json" and log_path.suffix == ".log"
    assert json.loads(json_path.read_text(encoding="utf-8")) == json.loads(json.dumps(result))
    done = base.with_suffix(".done").read_text().splitlines()
    assert done[0] == "ok=True" and done[1].startswith("json=") and done[-1].startswith("index=")
    archive = tmp_path / "2026-09-29" / "sessions" / json_path.name
    assert archive.read_text(encoding="utf-8") == json_path.read_text(encoding="utf-8")
    rows = store.load_index()
    assert len(rows) == 1 and rows[0]["session_id"] == "20260929-101500" and rows[0]["summary"]["vin"] == "WP0ZZZ99ZTS390000"
    txt = txt_path.read_text(encoding="utf-8")
    assert txt.startswith("OBD scan\nsession_id: 20260929-101500") and "VIN:\n  WP0ZZZ99ZTS390000" in txt
    assert "metrics (engine 7E8):" in txt and "--- 010C ---" in txt and "coolant_c: 28" in txt


def test_report_layout_is_stable(tmp_path):
    text = render_report(make_result(dtc="03 01"), tmp_path / "x.log")
    assert "DTC:\n  P0301" in text
    text = render_report(make_result(), tmp_path / "x.log")
    assert "  dtc_stored: нет" in text, "the original report wording is preserved"


def test_list_and_summaries(tmp_path):
    store = SessionStore(tmp_path)
    for sid, coolant in (("20260929-101500", 0x44), ("20260929-111500", 0x5A)):
        store.write_outputs(make_result(sid, coolant=coolant), tmp_path / f"obd-{sid}")
    assert [r["session_id"] for r in store.list()] == ["20260929-101500", "20260929-111500"]
    s = store.summaries()
    assert [r["session_id"] for r in s] == ["20260929-111500", "20260929-101500"], "newest first"
    assert s[0]["coolant_c"] == 0x5A - 40 and s[0]["vin"] == "WP0ZZZ99ZTS390000" and s[0]["vehicle"] == "EXEED VX"
    assert store.list(vehicle_id="honda_civic_2013") == []


def test_compare_reports_deltas_and_dtc_differences(tmp_path):
    a = make_result("20260929-101500", coolant=0x44)
    b = make_result("20260929-111500", coolant=0x5A, dtc="03 01", label="after")
    diff = compare_sessions(a, b)
    coolant = diff["ecus"]["7E8"]["coolant_c"]
    assert coolant == {"left": 28, "right": 50, "delta": 22, "changed": True}
    assert diff["ecus"]["7E8"]["speed_kmh"]["changed"] is False
    assert diff["dtc"] == {"unchanged": False, "count": 0, "only_left": [], "only_right": ["P0301"]}
    assert diff["label"] == ["baseline", "after"] and diff["vehicle"] == ["EXEED VX", "EXEED VX"]
    assert compare_sessions(a, a)["dtc"]["unchanged"] is True


def test_resolve_and_read_sessions(tmp_path):
    store = SessionStore(tmp_path)
    store.write_outputs(make_result("20260929-101500"), tmp_path / "obd-20260929-101500")
    store.write_outputs(make_result("20260930-090000"), tmp_path / "obd-20260930-090000")
    assert store.resolve_session("20260929-101500").name == "obd-20260929-101500.json"
    assert store.resolve_session("20260930").name == "obd-20260930-090000.json", "unique fragment"
    assert store.resolve_session("2026") is None, "ambiguous fragment is refused"
    assert store.read("20260929-101500")["vin"] == "WP0ZZZ99ZTS390000"
    with pytest.raises(WwdiagError) as info:
        store.read("nope")
    assert info.value.code == "E_SESSION_NOT_FOUND"


def test_backfill_and_rebuild_reindex_old_files(tmp_path):
    # legacy files without an index, one of them in the dated-archive layout
    for name, sub in (("obd-20260101-000001.json", ""), ("obd-20260102-000002.json", "2026-01-02/sessions")):
        target = tmp_path / sub if sub else tmp_path
        target.mkdir(parents=True, exist_ok=True)
        raw = make_result(name[4:-5])
        for k in ("summary", "ecus", "metrics", "dtc_all", "vehicle", "vehicle_info"):
            raw.pop(k, None)
        (target / name).write_text(json.dumps(raw), encoding="utf-8")
    store = SessionStore(tmp_path)
    assert store.backfill() == 2
    assert [r["session_id"] for r in store.load_index()] == ["20260101-000001", "20260102-000002"]
    assert store.backfill() == 0, "already indexed"
    assert store.backfill(rebuild=True) == 2
    rewritten = json.loads((tmp_path / "obd-20260101-000001.json").read_text(encoding="utf-8"))
    assert "summary" in rewritten and rewritten["vin"] == "WP0ZZZ99ZTS390000", "backfill enriches (and rewrites) the file"


def test_vehicle_filter_now_separates_profiles(tmp_path):
    """Audit fix: in the original, the profile that dumps into the root matched *every* file."""
    store = SessionStore(tmp_path)
    store.write_outputs(make_result("20260929-101500", "exeed_vx"), tmp_path / "obd-20260929-101500")
    (tmp_path / "honda-civic-2013").mkdir()
    store.write_outputs(make_result("20260929-121500", "honda_civic_2013"), tmp_path / "honda-civic-2013" / "obd-20260929-121500")
    names = lambda v: sorted({p.name for p in store.find_session_files(vehicle_id=v)})
    assert names("exeed_vx") == ["obd-20260929-101500.json"]
    assert names("honda_civic_2013") == ["obd-20260929-121500.json"]
    assert names(None) == ["obd-20260929-101500.json", "obd-20260929-121500.json"]
    assert len(store.list(vehicle_id="honda_civic_2013")) == 1


def test_live_samples_reader(tmp_path):
    p = tmp_path / "x.live.jsonl"
    p.write_text("\n".join(json.dumps({"n": i, "metrics": {"rpm": 800 + i}}) for i in range(1, 6)) + "\n", encoding="utf-8")
    assert len(read_live_samples(p)) == 5 and [r["n"] for r in read_live_samples(p, limit=2)] == [4, 5]


def test_session_id_always_equals_the_file_stem(tmp_path):
    """Original bug: id stamped at scan start, file name at program start -> `list` id could not be resolved."""
    store = SessionStore(tmp_path)
    result = make_result("20260929-101500")                       # id of the moment the scan started
    store.write_outputs(result, tmp_path / "obd-20260929-101502")  # file named 2 s earlier/later
    assert result["session_id"] == "20260929-101502"
    assert json.loads((tmp_path / "obd-20260929-101502.json").read_text(encoding="utf-8"))["session_id"] == "20260929-101502"
    listed = store.list()[0]["session_id"]
    assert listed == "20260929-101502" and store.resolve_session(listed).name == "obd-20260929-101502.json"
    # a custom --output name without the obd- prefix is left alone
    other = make_result("20260929-111500")
    store.write_outputs(other, tmp_path / "custom-name")
    assert other["session_id"] == "20260929-111500"
