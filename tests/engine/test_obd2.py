"""OBD-II decoding. Expected values are computed from the SAE J1979 formulas, independently of the code."""

import pytest

from wwdiag.protocols.obd2 import (PID_01_NAMES, ECU_NAMES, decode_command, decode_mode01_pid, decode_mode09,
                                   decode_vin, enrich_scan_result, merge_dtc_lists, parse_dtcs,
                                   parse_supported_pids, parse_supported_pids_from_response, reassemble_isotp,
                                   session_index_record, split_can_line, strip_isotp)

VIN = "WP0ZZZ99ZTS390000"
VIN_FRAMES = "7E8 10 14 49 02 01 57 50 30\n7E8 21 5A 5A 5A 39 39 5A 54\n7E8 22 53 33 39 30 30 30 30"


def test_supported_pid_bitmap_from_response():
    # 0xBE1FA813: byte-wise expansion computed by hand
    expected = ["01", "03", "04", "05", "06", "07", "0C", "0D", "0E", "0F", "10", "11", "13", "15", "1C", "1F", "20"]
    assert parse_supported_pids_from_response("0100", "7E8 06 41 00 BE 1F A8 13") == expected
    assert parse_supported_pids(0, [0x41, 0x00, 0xBE, 0x1F, 0xA8, 0x13]) == expected


def test_supported_pid_bitmap_second_range_is_offset_by_the_block_base():
    pids = parse_supported_pids_from_response("0120", "7E8 06 41 20 80 00 00 01")
    assert pids == ["21", "40"]


@pytest.mark.parametrize("pid,data,key,expected", [
    ("0C", [0x1A, 0xF8], "engine_rpm", (0x1A * 256 + 0xF8) / 4),
    ("0D", [55], "vehicle_speed", 55),
    ("05", [0x44], "engine_coolant_temperature", 0x44 - 40),
    ("0F", [0x3C], "intake_air_temperature", 0x3C - 40),
    ("04", [0x80], "calculated_engine_load", round(0x80 * 100 / 255, 2)),
    ("11", [0xFF], "throttle_position", 100.0),
    ("0E", [0x90], "timing_advance", 0x90 / 2 - 64),
    ("10", [0x01, 0x90], "maf_air_flow_rate", (256 * 1 + 0x90) / 100),
    ("42", [0x39, 0x5B], "control_module_voltage", (0x39 * 256 + 0x5B) / 1000),
    ("0A", [40], "fuel_pressure_gauge", 40 * 3),
    ("33", [97], "absolute_barometric_pressure", 97),
])
def test_mode01_formulas_match_sae_j1979(pid, data, key, expected):
    out = decode_mode01_pid(pid, data)
    assert out[key] == pytest.approx(expected), out


def test_short_term_fuel_trim_is_centred_on_128():
    assert decode_mode01_pid("06", [128])[PID_01_NAMES["06"]] == 0.0
    assert decode_mode01_pid("06", [0])[PID_01_NAMES["06"]] == -100.0


def test_mode01_monitor_status():
    out = decode_mode01_pid("01", [0x83, 0x07, 0xE5, 0x00])
    status = out[PID_01_NAMES["01"]]
    assert status["mil_on"] is True and status["dtc_count"] == 3 and status["ignition"] == "spark"


def test_unknown_pid_falls_back_to_raw_hex():
    assert decode_mode01_pid("FE", [0xAB, 0xCD]) == {"raw_hex": "ABCD"}


def test_vin_multiframe_and_mode09_decoders():
    assert decode_vin(VIN_FRAMES) == VIN
    assert decode_mode09("0902", VIN_FRAMES)["vehicle_identification_number"] == VIN
    assert decode_mode09("02", VIN_FRAMES)["vehicle_identification_number"] == VIN


def test_calibration_id_and_ecu_name_decoding():
    cal = "7E8 10 13 49 04 01 33 31 32\n7E8 21 4A 36 30 30 30 41 34\n7E8 22 37 30 31 30 30 30 00"
    assert decode_mode09("0904", cal)["calibration_id"] == "312J6000A4701000"


@pytest.mark.parametrize("text,expected", [
    ("7E8 06 43 02 01 33 01 34", {"7E8": ["P0133", "P0134"]}),
    ("7E80643020133 0134".replace(" ", ""), {"7E8": ["P0133", "P0134"]}),
    ("7E8 04 43 01 03 01\n7E9 04 43 01 07 00", {"7E8": ["P0301"], "7E9": ["P0700"]}),
    ("7E8 02 43 00", {"7E8": []}),
    ("7E8 04 47 01 03 01\n7EA 04 4A 01 03 01", {"7E8": ["P0301"], "7EA": ["P0301"]}),
    ("7E8 04 43 01 C1 00", {"7E8": ["U0100"]}),
    ("7E8 04 43 01 41 00", {"7E8": ["C0100"]}),
    ("7E8 04 43 01 81 23", {"7E8": ["B0123"]}),
    ("NO DATA", {}),
])
def test_dtc_parsing_including_letters_headers_and_multiple_ecus(text, expected):
    assert parse_dtcs(text) == expected


def test_the_two_dtc_parsers_of_the_original_repo_disagree_and_this_one_is_right():
    """Audit finding 1-3: dtc_lookup.DTCHandler returned [] for headers-on CAN replies."""
    assert parse_dtcs("7E8 06 43 02 01 33 01 34") == {"7E8": ["P0133", "P0134"]}


def test_merge_dtc_lists_deduplicates_preserving_order():
    assert merge_dtc_lists([{"7E8": ["P0133", "P0134"]}, {"7E9": ["P0134", "P0700"]}]) == ["P0133", "P0134", "P0700"]


def test_isotp_helpers():
    assert strip_isotp([0x06, 0x41, 0x00, 0xBE, 0x1F, 0xA8, 0x13]) == [0x41, 0x00, 0xBE, 0x1F, 0xA8, 0x13]
    assert strip_isotp([0x10, 0x14, 0x49]) == [0x49] and strip_isotp([0x21, 1, 2]) == [1, 2] and strip_isotp([]) == []
    frames = [[0x10, 0x0A, 1, 2, 3, 4], [0x21, 5, 6, 7, 8, 9, 10, 0xFF]]
    assert reassemble_isotp(frames) == bytes(range(1, 11)), "consecutive-frame padding beyond the length is cut"
    assert split_can_line("7E8 06 41 00 BE 3F A8 13") == ("7E8", [6, 0x41, 0, 0xBE, 0x3F, 0xA8, 0x13])
    assert split_can_line("SEARCHING...") is None and split_can_line("ZZ") is None


def test_decode_command_groups_metrics_per_ecu_and_adds_legacy_aliases():
    out = decode_command("010C", "7E8 04 41 0C 1A F8\n7E9 04 41 0C 0B B8")
    assert out["7E8"]["engine_rpm"] == 1726.0 and out["7E8"]["rpm"] == 1726.0
    assert out["7E9"]["rpm"] == 750.0


def test_enrich_scan_result_builds_summary_ecus_and_dtcs():
    raw = {
        "commands": {
            "0100": "7E8 06 41 00 BE 1F A8 13", "010C": "7E8 04 41 0C 1A F8", "0105": "7E8 03 41 05 44",
            "0902": VIN_FRAMES, "03": "7E8 04 43 01 03 01", "07": "7E8 02 47 00",
        },
        "started_at": "2026-09-29T10:00:00+00:00", "context": {"label": "t", "vehicle_state": "ignition_on", "note": ""},
    }
    r = enrich_scan_result(raw)
    assert r["schema_version"] == 2 and r["vin"] == VIN
    assert r["dtc_all"] == ["P0301"] and r["summary"]["dtc_count"] == 1
    assert r["ecus"]["7E8"]["name"] == ECU_NAMES["7E8"] == "engine"
    assert r["summary"]["engine"]["coolant_c"] == 28 and r["summary"]["engine"]["rpm"] == 1726.0
    assert "0C" in r["supported_pids_mode01"] and "20" in r["supported_pids_mode01"]
    rec = session_index_record(r, __import__("pathlib").Path("x.json"))
    assert rec["schema_version"] == 2 and rec["summary"]["vin"] == VIN
