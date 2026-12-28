import os
import socket
import threading
import time

import pytest

from fake_elm import FakeElmServer
from wwdiag.comm import SerialTransport, TcpTransport, create, list_serial_ports, tcp_candidates
from wwdiag.comm.discovery import DEFAULT_HOSTS, DEFAULT_PORTS
from wwdiag.core import CancelToken, OperationCancelled, WwdiagError
from wwdiag.logs import ActionLogger
from wwdiag.protocols.elm327 import (ElmSession, build_init_commands, classify_status, clean_elm, has_ecu_hex,
                                     is_failed_obd_response, protocols_to_try, recv_complete, status_error)

VIN_REPLY = "7E8 10 14 49 02 01 57 50 30\n7E8 21 5A 5A 5A 39 39 5A 54\n7E8 22 53 33 39 30 30 30 30"


def session_for(server, **kw):
    s = ElmSession(TcpTransport("127.0.0.1", server.port), wait_scale=0, **kw)
    s.open()
    return s


# ---------------------------------------------------------------- pure helpers (ported from the scanner)
def test_clean_elm_drops_prompt_and_blank_lines():
    assert clean_elm("\r7E8064100BE3FA813\r\r>") == "7E8064100BE3FA813"
    assert clean_elm("SEARCHING...\r7E80341\r\r>") == "SEARCHING...\n7E80341"


@pytest.mark.parametrize("text,expected", [
    ("7E8064100BE3FA813", True), ("7E8 06 41 00 BE 3F A8 13", True), ("4100BE3FA813", True),
    ("7E8024300", True), ("NO DATA", False), ("SEARCHING...", False), ("OK", False),
])
def test_has_ecu_hex(text, expected):
    assert has_ecu_hex(text) is expected


def test_multiframe_replies_are_completed_by_the_prompt_not_by_the_hex_heuristic():
    """A first frame (PCI 10 xx) is not 'ECU hex' for the original heuristic — the prompt ends such replies."""
    assert has_ecu_hex(VIN_REPLY) is False
    assert is_failed_obd_response(VIN_REPLY) is False
    assert recv_complete(VIN_REPLY + "\r\r>", obd=True) and not recv_complete(VIN_REPLY, obd=True)


@pytest.mark.parametrize("text,failed", [
    ("", True), ("NO DATA", True), ("UNABLE TO CONNECT", True), ("SEARCHING...\nSTOPPED", True), ("?", True),
    ("BUS BUSY", True), ("CAN ERROR", True), ("BUS INIT: ERROR", True), ("BUFFER FULL", True), ("<DATA ERROR", True),
    ("SEARCHING...\n7E8064100BE3FA813", False), ("7E8064100BE3FA813", False),
])
def test_is_failed_obd_response(text, failed):
    assert is_failed_obd_response(text) is failed


def test_recv_complete_rules():
    assert recv_complete("7E8064100BE3FA813\r", obd=True)
    assert recv_complete("NO DATA\r", obd=True)
    assert not recv_complete("SEARCHING...\r", obd=True)
    assert recv_complete("OK\r", obd=False) and recv_complete("ELM327 v1.5\r", obd=False)
    assert not recv_complete("", obd=False) and recv_complete(">", obd=False)


def test_init_sequence_and_protocol_fallback_match_the_original():
    assert build_init_commands("ATSP6") == ("ATZ", "ATE0", "ATL0", "ATS0", "ATH1", "ATSP6", "ATDPN", "ATI", "AT@1")
    assert build_init_commands("ATSP6", include_atz=False)[0] == "ATE0"
    assert protocols_to_try("ATSP0") == ("ATSP6", "ATSP7", "ATSP0")
    assert protocols_to_try("ATSP3") == ("ATSP3",)


@pytest.mark.parametrize("line,status,code", [
    ("UNABLE TO CONNECT", "UNABLE_TO_CONNECT", "E_ECU_NO_RESPONSE"),
    ("BUS INIT: ...ERROR", "BUS_INIT_ERROR", "E_ECU_NO_RESPONSE"),
    ("BUS BUSY", "BUS_BUSY", "E_ELM_BUS_BUSY"),
    ("CAN ERROR", "BUS_ERROR", "E_ELM_CAN_ERROR"),
    ("BUFFER FULL", "BUFFER_FULL", "E_ELM_BUFFER_FULL"),
    ("<DATA ERROR", "DATA_ERROR", "E_ELM_DATA_ERROR"),
    ("LV RESET", "LOW_VOLTAGE_RESET", "E_ELM_LOW_VOLTAGE"),
    ("?", "UNKNOWN_COMMAND", "E_ELM_UNKNOWN_COMMAND"),
    ("NO DATA", "NO_DATA", "E_ECU_NO_RESPONSE"),
])
def test_elm_status_lines_become_actionable_errors(line, status, code):
    assert classify_status(line) == status
    err = status_error(status, command="0100", interface="TCP x:1")
    assert err.code == code and err.error.action and err.error.interface == "TCP x:1"


def test_normal_data_has_no_status():
    assert classify_status("7E8064100BE3FA813") is None


# ---------------------------------------------------------------- ElmSession over TCP
def test_prompt_terminates_the_read_immediately():
    """The original scanner always waited >= 0.25 s per command for trailing frames."""
    with FakeElmServer({"0100": "7E8 06 41 00 BE 3F A8 13"}) as srv:
        s = session_for(srv)
        started = time.perf_counter()
        reply = s.send("0100", obd=True)
        assert time.perf_counter() - started < 0.2
        assert reply == "7E8 06 41 00 BE 3F A8 13"
        s.close()


def test_multiframe_reply_is_returned_whole():
    with FakeElmServer({"0902": VIN_REPLY}) as srv:
        s = session_for(srv)
        assert s.send("0902", obd=True).splitlines() == VIN_REPLY.splitlines()


def test_searching_banner_then_data():
    with FakeElmServer(lambda c: "SEARCHING...\n7E8064100BE3FA813" if c == "0100" else "?") as srv:
        s = session_for(srv)
        reply = s.send("0100", obd=True, timeout=2)
        assert reply.splitlines() == ["SEARCHING...", "7E8064100BE3FA813"]
        assert not is_failed_obd_response(reply)


def test_adapters_that_never_send_the_prompt_still_work():
    with FakeElmServer({"0100": "7E8064100BE3FA813"}, prompt=False) as srv:
        s = session_for(srv)
        started = time.perf_counter()
        assert s.send("0100", obd=True, timeout=3) == "7E8064100BE3FA813"
        assert time.perf_counter() - started < 1.5


def test_handshake_returns_the_adapter_banner():
    with FakeElmServer({"ATZ": "ELM327 v1.5"}) as srv:
        assert session_for(srv).handshake() == "ELM327 v1.5"


def test_silent_adapter_is_reported_as_such():
    with FakeElmServer({}, silent=True) as srv:
        s = session_for(srv, at_timeout=0.4)
        with pytest.raises(WwdiagError) as info:
            s.handshake()
        assert info.value.code == "E_ADAPTER_NO_RESPONSE"
        assert "TCP 127.0.0.1" in info.value.error.interface


def test_peer_closing_the_connection_is_a_structured_error():
    with FakeElmServer({}, close_after=0) as srv:
        s = session_for(srv)
        with pytest.raises(WwdiagError) as info:
            s.send("0100", obd=True, timeout=2)
        assert info.value.code in {"E_TRANSPORT_CLOSED"}
        assert info.value.error.action


def test_cancellation_interrupts_a_long_wait_quickly():
    with FakeElmServer({}, silent=True) as srv:
        s = session_for(srv)
        token = CancelToken()
        s.cancel = token
        threading.Timer(0.3, token.cancel).start()
        started = time.perf_counter()
        with pytest.raises(OperationCancelled):
            s.send("0100", obd=True, timeout=10)
        assert time.perf_counter() - started < 1.5


def test_commands_are_logged_unless_quiet(tmp_path):
    with FakeElmServer({"ATZ": "ELM327 v1.5", "0105": "7E8 03 41 05 44"}) as srv:
        s = session_for(srv)
        s.logger = ActionLogger(tmp_path / "a.log")
        s.send("ATZ", label="probe")
        s.send("0105", obd=True, quiet=True)
        cmds = [e["data"]["cmd"] for e in s.logger.entries if e["action"] == "elm"]
        assert cmds == ["ATZ"]


def test_connection_refused_is_structured_and_actionable():
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    with pytest.raises(WwdiagError) as info:
        TcpTransport("127.0.0.1", port, connect_timeout=1).open()
    e = info.value.error
    assert e.code == "E_TRANSPORT_CONNECT" and f"127.0.0.1:{port}" in e.interface and "refused" in e.reason and e.action


# ---------------------------------------------------------------- registry & discovery
def test_registry_builds_transports_and_rejects_bad_targets():
    assert isinstance(create("tcp://192.168.0.10:35000"), TcpTransport)
    ser = create("serial://COM3?baud=115200")
    assert isinstance(ser, SerialTransport) and ser.port == "COM3" and ser.baudrate == 115200
    for bad, code in [("nonsense", "E_INVALID_PARAMS"), ("tcp://hostonly", "E_INVALID_PARAMS"), ("kkl://x", "E_UNSUPPORTED")]:
        with pytest.raises(WwdiagError) as info:
            create(bad)
        assert info.value.code == code, bad


def test_default_candidates_are_those_of_the_original_scanner():
    assert DEFAULT_HOSTS == ("192.168.0.10", "192.168.1.1", "192.168.4.1", "192.168.0.1") and DEFAULT_PORTS == (35000, 23)
    assert len(tcp_candidates()) == 8 and tcp_candidates(["h"], [1, 2]) == [("h", 1), ("h", 2)]


def test_serial_port_listing_is_a_list_of_dicts():
    assert isinstance(list_serial_ports(), list)


# ---------------------------------------------------------------- serial transport over a pty
@pytest.mark.skipif(os.name == "nt", reason="pty is POSIX only")
def test_serial_transport_and_session_over_a_pty_adapter():
    pytest.importorskip("serial")
    import pty
    master, slave = pty.openpty()
    port = os.ttyname(slave)
    replies = {b"ATZ": b"ELM327 v1.5", b"0100": b"7E8064100BE3FA813"}
    stop = threading.Event()

    def adapter():
        buf = b""
        while not stop.is_set():
            try:
                data = os.read(master, 256)
            except OSError:
                return
            buf += data
            while b"\r" in buf:
                line, buf = buf.split(b"\r", 1)
                os.write(master, replies.get(line.strip(), b"?") + b"\r\r>")

    threading.Thread(target=adapter, daemon=True).start()
    try:
        s = ElmSession(SerialTransport(port, 38400), wait_scale=0)
        s.open()
        assert s.handshake() == "ELM327 v1.5"
        assert s.send("0100", obd=True) == "7E8064100BE3FA813"
        s.close()
    finally:
        stop.set()
        os.close(slave)
        os.close(master)


def test_serial_port_that_does_not_exist_is_a_structured_error():
    pytest.importorskip("serial")
    with pytest.raises(WwdiagError) as info:
        SerialTransport("/dev/wwdiag-no-such-port" if os.name != "nt" else "COM250").open()
    assert info.value.code == "E_TRANSPORT_IO" and info.value.error.interface.startswith("Serial ")
