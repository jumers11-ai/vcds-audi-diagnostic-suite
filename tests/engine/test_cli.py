"""The original command-line tools, now thin front ends over the WWDIAG services (same flags, messages, files)."""

import json
import os
import signal
import socket
import subprocess
import sys
import time
from pathlib import Path

import pytest

from rpc_client import ENGINE

ENV = dict(os.environ, PYTHONPATH=str(ENGINE), PYTHONDONTWRITEBYTECODE="1", PYTHONIOENCODING="utf-8")


def wwdiag(*args, timeout=180):
    return subprocess.run([sys.executable, "-m", "wwdiag", *args], capture_output=True, text=True, encoding="utf-8", env=ENV, timeout=timeout)


def test_no_arguments_prints_usage():
    assert wwdiag().returncode == 2


def test_info_command_reports_data_sets():
    out = json.loads(wwdiag("info").stdout)
    assert out["ecu_address_rows"] == 90 and out["dtc_sources"]["vag_kwp"]["entries"] == 4825


def test_scan_failure_path_still_writes_the_session_like_the_original(tmp_path):
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    p = wwdiag("scan", "--host", "127.0.0.1", "--port", str(port), "--dumps", str(tmp_path), "--vehicle", "generic_obd2")
    assert p.returncode == 2 and "СБОЙ" in p.stdout
    data = json.loads(next(tmp_path.rglob("obd-*.json")).read_text(encoding="utf-8"))
    assert data["success"] is False and data["error"] and data["schema_version"] == 2
    assert (tmp_path / "index.jsonl").exists()


def test_bad_arguments_are_rejected_like_before():
    p = wwdiag("scan", "--vehicle", "no-such-car")
    assert p.returncode == 2 and "no-such-car" in p.stderr


@pytest.mark.integration
def test_scan_live_and_sessions_tools_against_the_emulator(emulator_car, tmp_path):
    port = str(emulator_car["port"])
    common = ["--host", "127.0.0.1", "--port", port, "--dumps", str(tmp_path), "--vehicle", "exeed_vx",
              "--obd-timeout", "3", "--obd-fast-timeout", "2", "--obd-retry-timeout", "3"]
    full = wwdiag("scan", *common, "--label", "cli_full", "--state", "ignition_on")
    assert full.returncode == 0 and "ГОТОВО (ECU ответил)" in full.stdout, full.stdout[-600:]
    jsons = sorted(tmp_path.glob("obd-*.json"))
    assert len(jsons) == 1 and len(list(tmp_path.glob("*/sessions/obd-*.json"))) == 1, "primary file + dated archive copy"
    data = json.loads(jsons[0].read_text(encoding="utf-8"))
    assert data["vin"] == "WP0ZZZ99ZTS390000" and data["scan_mode"] == "full" and data["adapter"] == {"host": "127.0.0.1", "port": int(port)}
    base = jsons[0].with_suffix("")
    assert {base.with_suffix(e).exists() for e in (".txt", ".log", ".done")} == {True}

    if os.name == "posix":
        proc = subprocess.Popen([sys.executable, "-m", "wwdiag", "scan", *common, "--live", "--interval", "0.3", "--pids", "0C,0D", "--label", "cli_live"],
                                stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, encoding="utf-8", env=ENV)
        deadline, lines = time.time() + 60, []
        while time.time() < deadline and sum(l.startswith("#") for l in lines) < 3:
            line = proc.stdout.readline()
            if not line:
                break
            lines.append(line)
        proc.send_signal(signal.SIGINT)  # the original's only way to stop live mode
        out, _ = proc.communicate(timeout=60)
        assert proc.returncode == 0 and "ГОТОВО (ECU ответил)" in out
        live = next(tmp_path.glob("obd-*.live.jsonl"))
        assert len(live.read_text(encoding="utf-8").splitlines()) >= 3
        listing = wwdiag("sessions", "--dumps", str(tmp_path), "list").stdout
        assert "cli_full" in listing and "cli_live" in listing and listing.splitlines()[1].startswith("-")
        ids = [r["session_id"] for r in json.loads("[" + ",".join((tmp_path / "index.jsonl").read_text(encoding="utf-8").splitlines()) + "]")]
        cmp_out = wwdiag("sessions", "--dumps", str(tmp_path), "compare", ids[0], ids[1]).stdout
        assert cmp_out.startswith(f"Сравнение: {ids[0]}") and "[7E8]" in cmp_out and "DTC: без изменений (0)" in cmp_out

    assert wwdiag("sessions", "--dumps", str(tmp_path), "backfill").stdout.startswith("index.jsonl: +0 сессий")
    assert wwdiag("sessions", "--dumps", str(tmp_path), "compare", "nope", "nada").returncode == 2
