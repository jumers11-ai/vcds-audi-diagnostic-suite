"""Synchronous test client for the engine's JSON-RPC worker (real subprocess, real stdio)."""

from __future__ import annotations

import json
import os
import queue
import subprocess
import sys
import threading
import time
from pathlib import Path

ENGINE = Path(__file__).resolve().parents[2] / "engine"


class RpcError(Exception):
    def __init__(self, error: dict) -> None:
        super().__init__(error.get("message"))
        self.error = error
        self.data = error.get("data") or {}


class EngineProcess:
    def __init__(self, home: Path) -> None:
        env = dict(os.environ, PYTHONPATH=str(ENGINE), WWDIAG_HOME=str(home), PYTHONDONTWRITEBYTECODE="1", PYTHONIOENCODING="utf-8")
        self.proc = subprocess.Popen([sys.executable, "-m", "wwdiag", "serve"], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                     stderr=subprocess.PIPE, text=True, encoding="utf-8", bufsize=1, env=env)
        self.stdout_lines: list[str] = []
        self.events: "queue.Queue[dict]" = queue.Queue()
        self.all_events: list[dict] = []
        self._responses: dict[int, dict] = {}
        self._cv = threading.Condition()
        self._next = 1
        threading.Thread(target=self._reader, daemon=True).start()
        self.stderr_lines: list[str] = []
        threading.Thread(target=lambda: [self.stderr_lines.append(l) for l in self.proc.stderr], daemon=True).start()

    def _reader(self) -> None:
        for line in self.proc.stdout:
            self.stdout_lines.append(line)
            msg = json.loads(line)  # every stdout line MUST be valid JSON (protocol purity)
            if "id" in msg:
                with self._cv:
                    self._responses[msg["id"]] = msg
                    self._cv.notify_all()
            else:
                self.all_events.append(msg["params"])
                self.events.put(msg["params"])

    def call(self, method: str, timeout: float = 30, **params):
        with self._cv:
            msg_id = self._next
            self._next += 1
        self.proc.stdin.write(json.dumps({"jsonrpc": "2.0", "id": msg_id, "method": method, "params": params}) + "\n")
        self.proc.stdin.flush()
        deadline = time.time() + timeout
        with self._cv:
            while msg_id not in self._responses:
                if not self._cv.wait(max(0.01, deadline - time.time())) and time.time() > deadline:
                    raise TimeoutError(method)
            resp = self._responses.pop(msg_id)
        if "error" in resp:
            raise RpcError(resp["error"])
        return resp["result"]

    def run_op(self, method: str, timeout: float = 60, **params) -> dict:
        """Start an operation and wait for its operation.finished event."""
        started = self.call(method, **params)
        return self.wait_finished(started["op_id"], timeout)

    def wait_finished(self, op_id: str, timeout: float = 60) -> dict:
        deadline = time.time() + timeout
        while time.time() < deadline:
            for ev in list(self.all_events):
                if ev.get("type") == "operation.finished" and ev.get("op_id") == op_id:
                    return ev
            time.sleep(0.05)
        raise TimeoutError(f"{op_id} did not finish")

    def events_of(self, kind: str, op_id: str | None = None) -> list[dict]:
        return [e for e in list(self.all_events) if e.get("type") == kind and (op_id is None or e.get("op_id") == op_id)]

    def close(self) -> None:
        try:
            self.call("system.shutdown", timeout=5)
        except Exception:
            pass
        try:
            self.proc.stdin.close()
            self.proc.wait(timeout=8)
        except Exception:
            self.proc.kill()
