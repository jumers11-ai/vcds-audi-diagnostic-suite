"""Cooperative cancellation for long-running operations."""

from __future__ import annotations

import threading

from .errors import WwdiagError


class OperationCancelled(WwdiagError):
    def __init__(self, what: str = "The operation was cancelled by the user.") -> None:
        super().__init__("E_CANCELLED", what=what, recoverable=True)


class CancelToken:
    """Checked at every adapter command boundary; never interrupts a command mid-flight."""

    def __init__(self) -> None:
        self._event = threading.Event()

    def cancel(self) -> None:
        self._event.set()

    @property
    def is_cancelled(self) -> bool:
        return self._event.is_set()

    def raise_if_cancelled(self) -> None:
        if self._event.is_set():
            raise OperationCancelled()

    def wait(self, timeout: float) -> bool:
        """Sleep up to *timeout* seconds; return True if cancelled meanwhile."""
        return self._event.wait(timeout)
