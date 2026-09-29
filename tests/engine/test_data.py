import re

import pytest

from wwdiag.core import WwdiagError
from wwdiag.data import (DEFAULT_VEHICLE_ID, NEUTRAL_VEHICLE_ID, DtcDictionary, EcuAddressBook, code_to_int,
                         get_vehicle_profile, int_to_code, vehicle_profile_ids)
from wwdiag.data import c_header_tables as ch
from wwdiag.data.uds_ids import parse_table


# ---------------------------------------------------------------- C-header table reader
def test_c_literals_are_concatenated_and_cp1252_escapes_decoded():
    src = r'''
const char A[] PROGMEM = "32" "\xB0" "F (0" "\xB0" "C) Warning";
const char B[] PROGMEM = "Driver" "\x92" "s Door";
const char C[] PROGMEM = "Range \x96 low";
const char D[] PROGMEM = "Passenger\'s \"B\" bus";
const char E[] PROGMEM = "plain";
const struct keyed_struct T[] PROGMEM = { {0x0001, A}, {0x0002, B}, {0x00FF, E}, {0x0003, MISSING} };
'''
    strings = ch.parse_strings(src)
    assert strings["A"] == "32°F (0°C) Warning"
    assert strings["B"] == "Driver’s Door"
    assert strings["C"] == "Range – low"
    assert strings["D"] == "Passenger's \"B\" bus"
    assert ch.parse_code_table(src, strings) == {1: "32°F (0°C) Warning", 2: "Driver’s Door", 0xFF: "plain"}


def test_hex_escape_does_not_swallow_following_letters():
    # "\xB0" "F" is two literals; a lone "\xB0F" would be a different byte in C — the reader must follow the split
    assert ch.parse_strings('const char A[] PROGMEM = "\\xB0" "F";')["A"] == "°F"


# ---------------------------------------------------------------- dictionary over the repository's real tables
@pytest.fixture(scope="module")
def dictionary():
    return DtcDictionary().load()


def test_entry_counts_match_the_audit(dictionary):
    s = dictionary.stats()
    assert {k: v["entries"] for k, v in s.items()} == {
        "audi": 539, "volkswagen": 191, "vag_obd": 4571, "generic": 38, "vag_kwp": 4825, "elaboration": 83}
    assert not dictionary.unavailable and all(v["available"] for v in s.values())


def test_kwp_spot_checks_against_the_header_text(dictionary):
    assert dictionary.lookup_kwp(0x0000).text == "End of output"
    assert dictionary.lookup_kwp(0x0001).text == "Brake Control Unit"
    assert dictionary.lookup_kwp(0xFFFF).text == "Internal Control Module Memory Error"
    assert dictionary.lookup_kwp(0x043C).text == "32°F (0°C) Temperature Warning Light (K107)"
    assert dictionary.lookup_kwp(0x0B0F).text == "Control Module for Driver’s Door Closing Assistance (J760)"
    assert dictionary.lookup_kwp(0x043C).code == "01084", "KWP1281 codes are shown as 5-digit decimals"
    assert dictionary.lookup_kwp(0xFFFE + 5) is None


def test_no_decoding_artifacts_in_any_kwp_text(dictionary):
    bad = [t for t in dictionary.search("\ufffd", source="vag_kwp")] + [t for t in dictionary.search("\\x", source="vag_kwp")]
    assert bad == []


def test_elaboration_texts(dictionary):
    assert dictionary.elaboration(0) == "-" and dictionary.elaboration(1) == "Signal Shorted to Plus"
    assert dictionary.elaboration(0x52) == "Activated" and dictionary.elaboration(0x53) is None


def test_lookup_returns_every_candidate_with_its_source(dictionary):
    found = dictionary.lookup("P1102")
    assert [t.source for t in found] == ["audi", "volkswagen", "vag_obd"]
    assert len({t.text for t in found}) == 3, "the three tables word this code differently — none is hidden"
    assert [t.source for t in dictionary.lookup("P1102", brands=["audi"])] == ["audi", "vag_obd"]
    assert [t.source for t in dictionary.lookup("p1102", brands=["volkswagen"])] == ["volkswagen", "vag_obd"]


def test_generic_table_is_partial_and_lookup_falls_through(dictionary):
    srcs = [t.source for t in dictionary.lookup("P0001")]
    assert "generic" in srcs and "vag_obd" in srcs
    assert dictionary.lookup("P0133")[0].source == "vag_obd"
    assert dictionary.lookup("P9999") == []


def test_audi_and_volkswagen_disagree_on_182_of_190_shared_codes(dictionary):
    audi, vw = dictionary._obd["audi"], dictionary._obd["volkswagen"]
    shared = set(audi) & set(vw)
    assert len(shared) == 190 and sum(audi[c] != vw[c] for c in shared) == 182


def test_code_conversion_roundtrips_for_every_vag_obd_code(dictionary):
    for code in dictionary._obd["vag_obd"]:
        assert re.fullmatch(r"[PCBU][0-3][0-9A-F]{3}", code), code
        assert int_to_code(code_to_int(code)) == code
    assert code_to_int("P0133") == 0x0133 and code_to_int("U0100") == 0xC100 and code_to_int("C0100") == 0x4100
    assert code_to_int("B0123") == 0x8123 and code_to_int("nonsense") is None


def test_search_by_text_and_code(dictionary):
    hits = dictionary.search("brake", source="vag_kwp", limit=10)
    assert len(hits) == 10 and all("brake" in h.text.lower() for h in hits)
    assert dictionary.search("p1102", source="audi")[0].code == "P1102"
    assert dictionary.search("") == []


def test_missing_data_degrades_instead_of_crashing(tmp_path):
    d = DtcDictionary(json_dir=tmp_path, kwp_dir=tmp_path).load()
    assert d.lookup("P1102") == [] and d.lookup_kwp(1) is None
    assert set(d.unavailable) >= {"audi", "volkswagen", "generic", "vag_obd", "vag_kwp"}
    assert not d.stats()["audi"]["available"]


# ---------------------------------------------------------------- ECU address book
def test_address_book_has_the_90_rows_of_the_markdown_table():
    book = EcuAddressBook()
    assert len(book.rows) == 90
    engine = book.by_response_id(0x7E8)
    assert [r.name for r in engine] == ["LL_EnginContrModul1UDS"] and engine[0].request_ids == (0x7E0,)
    multi = [r for r in book.rows if len(r.request_ids) > 1]
    assert len(multi) == 2 and all(len(r.request_ids) == len(r.response_ids) for r in multi)
    assert book.by_request_id(0x7E1)[0].response_ids == (0x7E9,)
    assert book.search("transcontr")[0].name.startswith("LL_TransContr")


def test_address_table_parser_ignores_header_and_prose():
    text = "# T\n\nintro\n| Component | Request CAN ID(s) | Response CAN ID(s) |\n|---|---|---|\n| LL_X | 0x700/0x701 | 0x708/0x709 |\n"
    rows = parse_table(text)
    assert len(rows) == 1 and rows[0].to_dict() == {"name": "LL_X", "request_ids": ["0x700", "0x701"], "response_ids": ["0x708", "0x709"]}


# ---------------------------------------------------------------- vehicle profiles
def test_profiles_keep_the_originals_and_add_one_neutral_default():
    assert set(vehicle_profile_ids()) == {"exeed_vx", "honda_civic_2013", "generic_obd2"}
    assert DEFAULT_VEHICLE_ID == "exeed_vx", "legacy CLI default is preserved so old dump folders do not move"
    assert NEUTRAL_VEHICLE_ID == "generic_obd2"
    exeed = get_vehicle_profile("exeed_vx")
    assert exeed.dumps_subdir == "" and exeed.expected_ecus == ("7E8", "7E9") and "0C" in exeed.live_pids
    honda = get_vehicle_profile("Honda_Civic_2013")
    assert honda.dumps_subdir == "honda-civic-2013" and honda.year == 2013
    ctx = get_vehicle_profile("generic_obd2").to_context()
    assert isinstance(ctx["live_pids"], list) and ctx["dumps_subdir"] == "generic"


def test_unknown_profile_is_rejected():
    with pytest.raises(ValueError):
        get_vehicle_profile("does-not-exist")
