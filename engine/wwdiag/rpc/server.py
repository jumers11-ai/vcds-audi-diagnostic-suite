"""NDJSON JSON-RPC 2.0 server over stdio.

* one JSON object per line, UTF-8; stdout carries **only** protocol messages (stray prints are redirected to stderr);
* requests run on worker threads, notifications are serialised by one writer lock;
* engine errors become ``{"code": -32000, "message": <title>, "data": <StructuredError>}``.
"""

from __future__ import annotations

import json
import sys
import threading
import traceback
from concurrent.futures import ThreadPoolExecutor
from typing import Any, TextIO

from ..core.errors import WwdiagError, from_exception
from .app import EngineApp

ENGINE_ERROR = -32000


class RpcServer:
    def __init__(self, app: EngineApp | None = None, stdin: TextIO | None = None, stdout: TextIO | None = None) -> None:
        self._in = stdin or sys.stdin
        self._out = stdout or sys.stdout
        self._write_lock = threading.Lock()
        self._stop = threading.Event()
        self.app = app or EngineApp(emit=self._notify_event)
        if app is not None:
            app._emit = self._notify_event  # type: ignore[attr-defined]
        self._pool = ThreadPoolExecutor(max_workers=8, thread_name_prefix="rpc")

    # ------------------------------------------------------------------ writing
    def _send(self, message: dict[str, Any]) -> None:
        line = json.dumps(message, ensure_ascii=False, default=str)
        with self._write_lock:
            try:
                self._out.write(line + "\n")
                self._out.flush()
            except (OSError, ValueError):
                self._stop.set()

    def _notify_event(self, event: dict[str, Any]) -> None:
        self._send({"jsonrpc": "2.0", "method": "event", "params": event})

    def _error_response(self, msg_id: Any, err: WwdiagError) -> dict[str, Any]:
        return {"jsonrpc": "2.0", "id": msg_id, "error": {"code": ENGINE_ERROR, "message": err.error.title, "data": err.to_dict()}}

    # ------------------------------------------------------------------ handling
    def _handle(self, msg: dict[str, Any]) -> None:
        msg_id = msg.get("id")
        method = msg.get("method")
        params = msg.get("params") or {}
        try:
            if not isinstance(method, str) or not isinstance(params, dict):
                raise WwdiagError("E_INVALID_PARAMS", what="A request needs a string 'method' and object 'params'.")
            if method == "system.shutdown":
                if msg_id is not None:
                    self._send({"jsonrpc": "2.0", "id": msg_id, "result": {"bye": True}})
                self._stop.set()
                return
            handler = self.app.methods.get(method)
            if handler is None:
                raise WwdiagError("E_UNKNOWN_METHOD", what=f"The engine has no method '{method}'.")
            result = handler(params)
            if msg_id is not None:
                self._send({"jsonrpc": "2.0", "id": msg_id, "result": result})
        except BaseException as exc:  # noqa: BLE001 - never let a handler kill the server; report a structured error
            err = from_exception(exc, what=f"The request '{method}' failed.")
            if err.code == "E_INTERNAL":
                self.app.log.error("internal_error", f"{method}: {type(exc).__name__}: {exc}", traceback=traceback.format_exc())
            if msg_id is not None:
                self._send(self._error_response(msg_id, err))

    def serve(self) -> int:
        real_stdout, sys.stdout = sys.stdout, sys.stderr  # protocol channel protection
        try:
            for line in self._in:
                if self._stop.is_set():
                    break
                line = line.strip()
                if not line:
                    continue
                try:
                    msg = json.loads(line)
                    if not isinstance(msg, dict):
                        raise ValueError("not an object")
                except ValueError as exc:
                    self._send({"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": "Parse error", "data": WwdiagError(
                        "E_INVALID_PARAMS", what="The request is not valid JSON.", details=str(exc)).to_dict()}})
                    continue
                self._pool.submit(self._handle, msg)
        finally:
            self.app.shutdown()
            self._pool.shutdown(wait=False)
            sys.stdout = real_stdout
        return 0
