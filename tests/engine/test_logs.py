import io
import json

from wwdiag.logs import ActionLogger, DiagnosticLog, format_line


def test_action_logger_keeps_the_original_line_format(tmp_path):
    path = tmp_path / "s" / "obd-1.log"
    log = ActionLogger(path)
    log.info("connect_ok", "127.0.0.1:35000")
    log.command("0100", "7E8064100BE3FA813", 12, label="probe")
    lines = path.read_text(encoding="utf-8").splitlines()
    assert lines[0].endswith("[INFO] session | log started")
    assert lines[1].endswith("[INFO] connect_ok | 127.0.0.1:35000")
    assert "[CMD] elm | cmd=0100 label=probe elapsed=12ms response=7E8064100BE3FA813" in lines[2]
    assert [e["action"] for e in log.entries] == ["session", "connect_ok", "elm"]
    assert log.entries[2]["data"]["cmd"] == "0100"


def test_command_preview_is_truncated_but_data_is_complete(tmp_path):
    log = ActionLogger(tmp_path / "a.log")
    long_response = "7E8" + "AB" * 200
    log.command("0902", long_response, 5)
    assert log.entries[-1]["detail"].endswith("...")
    assert log.entries[-1]["data"]["response"] == long_response


def test_action_logger_never_writes_to_stdout_unless_asked(tmp_path, capsys):
    ActionLogger(tmp_path / "a.log").info("x", "y")
    assert capsys.readouterr().out == ""
    buf = io.StringIO()
    ActionLogger(tmp_path / "b.log", echo=buf).info("x", "y")
    assert "[INFO] x | y" in buf.getvalue()


def test_session_log_is_forwarded_to_the_shared_log(tmp_path):
    shared = DiagnosticLog()
    received = []
    shared.add_sink(received.append)
    ActionLogger(tmp_path / "a.log", parent=shared).warn("preflight", "VPN detected")
    assert [e["action"] for e in shared.tail()] == ["session", "preflight"]
    assert received[-1]["level"] == "WARN"
    assert shared.tail(min_seq=1)[0]["action"] == "preflight"


def test_shared_log_ring_buffer_and_jsonl_sink(tmp_path):
    log = DiagnosticLog(capacity=3)
    remove = log.attach_jsonl(tmp_path / "engine.log.jsonl")
    for i in range(5):
        log.info("evt", str(i), n=i)
    remove()
    log.info("after-detach")
    assert [e.get("detail") for e in log.tail()][:2] == ["3", "4"]
    rows = [json.loads(l) for l in (tmp_path / "engine.log.jsonl").read_text().splitlines()]
    assert [r["data"]["n"] for r in rows] == [0, 1, 2, 3, 4] and all("seq" in r for r in rows)


def test_broken_sink_does_not_break_logging():
    log = DiagnosticLog()
    log.add_sink(lambda e: 1 / 0)
    assert log.info("still works")["action"] == "still works"
    assert format_line(log.tail()[-1]).endswith("[INFO] still works")
