"""Start/stop the ELM327 emulator as a child process (virtual adapter for simulation and tests)."""

from __future__ import annotations

import json
import os
import queue
import subprocess
import sys
import tempfile
import threading
from collections import deque
from pathlib import Path
from typing import Any

from ..core.errors import WwdiagError

_ENGINE_DIR = Path(__file__).resolve().parents[2]


class EmulatorService:
    def __init__(self, log: Any = None, workdir: Path | None = None) -> None:
        self._log = log
        self._workdir = workdir
        self._proc: subprocess.Popen | None = None
        self._info: dict[str, Any] = {}
        self._stderr: deque[str] = deque(maxlen=40)
        self._lock = threading.Lock()
        self._scenarios: list[str] | None = None

    # ------------------------------------------------------------------ helpers
    @staticmethod
    def _env() -> dict[str, str]:
        env = dict(os.environ)
        env["PYTHONPATH"] = os.pathsep.join(p for p in (str(_ENGINE_DIR), env.get("PYTHONPATH", "")) if p)
        env["PYTHONIOENCODING"] = "utf-8"
        return env

    def _cmd(self, *extra: str) -> list[str]:
        return [sys.executable, "-m", "wwdiag.emulator.host", *extra]

    @staticmethod
    def _hint(stderr_text: str) -> str:
        if "No module named 'yaml'" in stderr_text or "No module named 'serial'" in stderr_text:
            return "Install the engine requirements: pip install pyyaml pyserial"
        return "Open the Logs page for the emulator's error output."

    # ------------------------------------------------------------------ API
    def scenarios(self) -> list[str]:
        if self._scenarios is None:
            proc = subprocess.run(self._cmd("--list-scenarios"), capture_output=True, text=True, env=self._env(), timeout=30,
                                  creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            if proc.returncode != 0:
                raise WwdiagError("E_EMULATOR_START", what="The simulator's scenarios could not be listed.",
                                  reason="The emulator failed to import.", details=proc.stderr.strip()[-400:], action=self._hint(proc.stderr))
            self._scenarios = json.loads(proc.stdout.strip().splitlines()[-1])["scenarios"]
        return list(self._scenarios)

    def status(self) -> dict[str, Any]:
        with self._lock:
            running = self._proc is not None and self._proc.poll() is None
            return {"running": running, **(self._info if running else {})}

    @property
    def port(self) -> int | None:
        st = self.status()
        return st.get("port") if st["running"] else None

    def start(self, scenario: str = "car", port: int = 0) -> dict[str, Any]:
        with self._lock:
            if self._proc is not None and self._proc.poll() is None:
                return {"running": True, **self._info, "already_running": True}
        workdir = Path(self._workdir) if self._workdir else Path(tempfile.gettempdir()) / "wwdiag-emulator"
        workdir.mkdir(parents=True, exist_ok=True)  # the emulator writes elm.log / reads mmap files relative to its cwd
        proc = subprocess.Popen(self._cmd("--scenario", scenario, "--port", str(port)), stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                stderr=subprocess.PIPE, text=True, bufsize=1, env=self._env(), cwd=str(workdir),
                                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        self._stderr.clear()
        threading.Thread(target=self._pump_stderr, args=(proc,), daemon=True).start()
        first: "queue.Queue[str]" = queue.Queue()
        threading.Thread(target=lambda: first.put(proc.stdout.readline()), daemon=True).start()
        try:
            line = first.get(timeout=20)
        except queue.Empty:
            line = ""
        try:
            info = json.loads(line) if line.strip() else {}
        except ValueError:
            info = {}
        if not info.get("ready"):
            stderr_text = "\n".join(self._stderr)
            self._kill(proc)
            raise WwdiagError("E_EMULATOR_START", what="The simulator did not start.", interface=f"scenario '{scenario}'",
                              reason=(stderr_text.strip().splitlines() or ["It did not report readiness."])[-1],
                              details=stderr_text[-600:], action=self._hint(stderr_text))
        with self._lock:
            self._proc = proc
            self._info = {"port": info["port"], "host": info["host"], "scenario": info["scenario"], "pid": info["pid"]}
        if self._log is not None:
            self._log.info("emulator_start", f"{info['host']}:{info['port']} scenario={info['scenario']}")
        return {"running": True, **self._info}

    def _pump_stderr(self, proc: subprocess.Popen) -> None:
        for line in proc.stderr:
            self._stderr.append(line.rstrip())

    @staticmethod
    def _kill(proc: subprocess.Popen) -> None:
        try:
            proc.kill()
            proc.wait(timeout=3)
        except Exception:
            pass

    def stop(self) -> dict[str, Any]:
        with self._lock:
            proc, self._proc, self._info = self._proc, None, {}
        if proc is None or proc.poll() is not None:
            return {"running": False}
        try:
            proc.stdin.close()  # EOF on stdin tells the host to exit cleanly
            proc.wait(timeout=4)
        except Exception:
            proc.terminate()
            try:
                proc.wait(timeout=3)
            except Exception:
                self._kill(proc)
        if self._log is not None:
            self._log.info("emulator_stop", "stopped")
        return {"running": False}
