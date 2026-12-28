"""Asynchronous operations: each runs in its own thread, can be cancelled, reports progress and one result.

Only one operation may use the adapter at a time (``E_BUSY`` otherwise) — an ELM327 handles a single
command stream.
"""

from __future__ import annotations

import itertools
import threading
import time
from dataclasses import dataclass, field
from typing import Any, Callable

from ..core.cancel import CancelToken, OperationCancelled
from ..core.errors import WwdiagError, from_exception
from ..core.safety import OperationSafety

Emit = Callable[[dict[str, Any]], None]


@dataclass
class Operation:
    op_id: str
    kind: str
    safety: OperationSafety
    token: CancelToken = field(default_factory=CancelToken)
    status: str = "running"            # running | finished | failed | cancelled
    result: dict[str, Any] | None = None
    error: dict[str, Any] | None = None
    started: float = field(default_factory=time.time)
    finished: float | None = None
    thread: threading.Thread | None = None
    _emit: Emit | None = None

    def progress(self, event: dict[str, Any]) -> None:
        if self._emit is not None:
            self._emit({**event, "type": "operation.progress", "op_id": self.op_id, "kind": self.kind})

    def sample(self, sample: dict[str, Any]) -> None:
        if self._emit is not None:
            self._emit({"type": "operation.sample", "op_id": self.op_id, "kind": self.kind, "sample": sample})

    def to_dict(self) -> dict[str, Any]:
        return {"op_id": self.op_id, "kind": self.kind, "safety": self.safety.value, "status": self.status,
                "result": self.result, "error": self.error, "started": self.started, "finished": self.finished}


class OperationManager:
    def __init__(self, emit: Emit, log: Any = None, on_error: Callable[[Operation, WwdiagError], None] | None = None) -> None:
        self._emit = emit
        self._log = log
        self._on_error = on_error
        self._ops: dict[str, Operation] = {}
        self._lock = threading.Lock()
        self._ids = itertools.count(1)

    def active(self) -> list[Operation]:
        with self._lock:
            return [o for o in self._ops.values() if o.status == "running"]

    def get(self, op_id: str) -> Operation | None:
        return self._ops.get(op_id)

    def start(self, kind: str, safety: OperationSafety, fn: Callable[[Operation], dict[str, Any]], *, exclusive: bool = True) -> dict[str, Any]:
        with self._lock:
            if exclusive:
                busy = [o for o in self._ops.values() if o.status == "running"]
                if busy:
                    raise WwdiagError("E_BUSY", what=f"'{busy[0].kind}' is still running (operation {busy[0].op_id}).",
                                      reason="The adapter handles one operation at a time.")
            op = Operation(op_id=f"op{next(self._ids)}", kind=kind, safety=safety, _emit=self._emit)
            self._ops[op.op_id] = op
            # keep the table small
            for old in [k for k, v in self._ops.items() if v.status != "running"][:-50]:
                self._ops.pop(old, None)
        op.thread = threading.Thread(target=self._run, args=(op, fn), name=op.op_id, daemon=True)
        self._emit({"type": "operation.started", "op_id": op.op_id, "kind": kind, "safety": safety.value})
        op.thread.start()
        return {"op_id": op.op_id, "kind": kind}

    def _run(self, op: Operation, fn: Callable[[Operation], dict[str, Any]]) -> None:
        try:
            op.result = fn(op)
            op.status = "finished"
        except OperationCancelled as exc:
            op.status, op.error = "cancelled", exc.to_dict()
        except BaseException as exc:  # noqa: BLE001 - every failure must become a structured, user-safe error
            err = from_exception(exc, what=f"'{op.kind}' failed.")
            if err.code == "E_INTERNAL" and self._log is not None:
                import traceback
                self._log.error("internal_error", f"{op.kind}: {type(exc).__name__}: {exc}", traceback=traceback.format_exc())
            op.status, op.error = "failed", err.to_dict()
            if self._on_error is not None:
                self._on_error(op, err)
        finally:
            op.finished = time.time()
        self._emit({"type": "operation.finished", **op.to_dict()})

    def cancel(self, op_id: str) -> bool:
        op = self._ops.get(op_id)
        if op is None or op.status != "running":
            return False
        op.token.cancel()
        return True

    def cancel_all(self, wait: float = 3.0) -> None:
        for op in self.active():
            op.token.cancel()
        deadline = time.time() + wait
        for op in self.active():
            if op.thread is not None:
                op.thread.join(max(0.0, deadline - time.time()))
