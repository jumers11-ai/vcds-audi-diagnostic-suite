"""Shared diagnostic log.

* :class:`DiagnosticLog` – the engine-wide log: ring buffer for the Logs page, subscribers for
  RPC notifications, optional JSONL sink with structured fields.
* :class:`ActionLogger` – per-session log that keeps the **original** ``.log`` line format
  (``<ts> [LEVEL] action | detail``) and the in-memory ``entries`` list stored in session JSON
  (``action_log``).  It forwards every entry to a parent :class:`DiagnosticLog`.

Nothing here ever writes to stdout unless an ``echo`` stream is passed explicitly (the CLI does;
the RPC worker does not — stdout belongs to the protocol).
"""

from __future__ import annotations

import json
import threading
from collections import deque
from datetime import datetime
from pathlib import Path
from typing import Any, Callable, TextIO

Entry = dict[str, Any]
Sink = Callable[[Entry], None]


def now_iso() -> str:
    return datetime.now().astimezone().isoformat(timespec="milliseconds")


def format_line(entry: Entry) -> str:
    line = f"{entry['ts']} [{entry['level']}] {entry['action']}"
    if entry.get("detail"):
        line += f" | {entry['detail']}"
    return line


class DiagnosticLog:
    def __init__(self, capacity: int = 5000, echo: TextIO | None = None) -> None:
        self._buffer: deque[Entry] = deque(maxlen=capacity)
        self._sinks: list[Sink] = []
        self._lock = threading.Lock()
        self._echo = echo
        self._seq = 0

    # -- sinks -------------------------------------------------------------------------------
    def add_sink(self, sink: Sink) -> Callable[[], None]:
        with self._lock:
            self._sinks.append(sink)

        def remove() -> None:
            with self._lock:
                if sink in self._sinks:
                    self._sinks.remove(sink)

        return remove

    def attach_jsonl(self, path: Path) -> Callable[[], None]:
        path.parent.mkdir(parents=True, exist_ok=True)
        lock = threading.Lock()

        def write(entry: Entry) -> None:
            with lock, path.open("a", encoding="utf-8") as fh:
                fh.write(json.dumps(entry, ensure_ascii=False) + "\n")

        return self.add_sink(write)

    # -- writing -----------------------------------------------------------------------------
    def emit(self, entry: Entry) -> Entry:
        with self._lock:
            self._seq += 1
            entry = dict(entry, seq=self._seq)
            self._buffer.append(entry)
            sinks = list(self._sinks)
        if self._echo is not None:
            print(format_line(entry), file=self._echo, flush=True)
        for sink in sinks:
            try:
                sink(entry)
            except Exception:
                pass  # logging must never break a diagnostic operation
        return entry

    def log(self, level: str, action: str, detail: str = "", data: dict[str, Any] | None = None) -> Entry:
        entry: Entry = {"ts": now_iso(), "level": level, "action": action}
        if detail:
            entry["detail"] = detail
        if data:
            entry["data"] = data
        return self.emit(entry)

    def info(self, action: str, detail: str = "", **data: Any) -> Entry:
        return self.log("INFO", action, detail, data or None)

    def warn(self, action: str, detail: str = "", **data: Any) -> Entry:
        return self.log("WARN", action, detail, data or None)

    def error(self, action: str, detail: str = "", **data: Any) -> Entry:
        return self.log("ERROR", action, detail, data or None)

    # -- reading -----------------------------------------------------------------------------
    def tail(self, n: int = 200, min_seq: int = 0) -> list[Entry]:
        with self._lock:
            items = [e for e in self._buffer if e["seq"] > min_seq]
        return items[-n:]


class ActionLogger:
    """Per-session action log, API-compatible with the original scanner's ``ActionLogger``."""

    def __init__(self, path: Path | None = None, *, echo: TextIO | None = None,
                 parent: DiagnosticLog | None = None, announce: bool = True) -> None:
        self.path = path
        self.entries: list[Entry] = []
        self._echo = echo
        self._parent = parent
        self._lock = threading.Lock()
        if path is not None:
            path.parent.mkdir(parents=True, exist_ok=True)
        if announce:
            self._write("INFO", "session", "log started", {"path": str(path)} if path else None)

    def _write(self, level: str, action: str, detail: str = "", data: dict[str, Any] | None = None) -> Entry:
        entry: Entry = {"ts": now_iso(), "level": level, "action": action}
        if detail:
            entry["detail"] = detail
        if data:
            entry["data"] = data
        with self._lock:
            self.entries.append(entry)
            line = format_line(entry)
            if self._echo is not None:
                print(line, file=self._echo, flush=True)
            if self.path is not None:
                with self.path.open("a", encoding="utf-8") as fh:
                    fh.write(line + "\n")
        if self._parent is not None:
            self._parent.emit(dict(entry))
        return entry

    def info(self, action: str, detail: str = "", **data: Any) -> None:
        self._write("INFO", action, detail, data or None)

    def warn(self, action: str, detail: str = "", **data: Any) -> None:
        self._write("WARN", action, detail, data or None)

    def error(self, action: str, detail: str = "", **data: Any) -> None:
        self._write("ERROR", action, detail, data or None)

    def command(self, cmd: str, response: str, elapsed_ms: int, label: str = "") -> None:
        preview = (response or "(empty)").replace("\n", " / ")
        if len(preview) > 180:
            preview = preview[:177] + "..."
        detail = f"cmd={cmd}"
        if label:
            detail += f" label={label}"
        detail += f" elapsed={elapsed_ms}ms response={preview}"
        self._write("CMD", "elm", detail, {"cmd": cmd, "label": label, "elapsed_ms": elapsed_ms, "response": response})
