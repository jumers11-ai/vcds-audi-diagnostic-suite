"""ELM327 session over any :class:`~wwdiag.comm.Transport`.

Behaviour is carried over from the original ``ElmSession`` of ``obd_scan.py`` (response cleaning,
failure detection, completion heuristics, retry timeouts).  Changes, each covered by tests:

* works over TCP **and** serial through the transport abstraction;
* stops reading as soon as the ELM327 prompt ``>`` arrives (the original always waited ≥ 0.25 s
  for trailing frames); the original heuristic is kept as fallback for adapters that do not send
  the prompt promptly;
* cooperative cancellation at every command and every 0.25 s while waiting;
* transport failures surface as structured errors instead of bare socket exceptions.
"""

from __future__ import annotations

import re
import time

from ...comm.base import Transport, TransportClosed
from ...core.cancel import CancelToken
from ...core.errors import WwdiagError
from .constants import (
    DEFAULT_AT_TIMEOUT, DEFAULT_OBD_FAST_TIMEOUT, DEFAULT_OBD_RETRY_TIMEOUT, DEFAULT_OBD_TIMEOUT, OBD_FAIL_MARKERS,
)


def clean_elm(text: str) -> str:
    text = text.replace("\r", "\n")
    lines = []
    for line in text.splitlines():
        line = line.strip()
        if not line or line == ">":
            continue
        lines.append(line)
    return "\n".join(lines)


def has_ecu_hex(response: str) -> bool:
    """Detect OBD service response bytes (41/43/47/49/4A) inside ATH1 frames."""
    cleaned = clean_elm(response).upper().replace(" ", "")
    # With headers: 7E8064100… / without: 4100…
    return bool(
        re.search(r"(?:^|\n)(?:7[0-9A-F]{2})?(?:0[0-9A-F])?(4[01379A])", cleaned)
        or re.search(r"(?:^|\n)4[01379A][0-9A-F]", cleaned)
    )


def is_failed_obd_response(response: str) -> bool:
    cleaned = clean_elm(response).upper()
    if not cleaned:
        return True
    if has_ecu_hex(response):
        return False
    lines = [line.strip() for line in cleaned.splitlines() if line.strip()]
    return all(line in OBD_FAIL_MARKERS or line.startswith(("SEARCHING", "BUS INIT")) for line in lines)


def prompt_seen(raw: str) -> bool:
    """True when the ELM327 ready prompt ``>`` terminates the text."""
    return raw.rstrip().endswith(">")


def recv_complete(raw: str, *, obd: bool) -> bool:
    cleaned = clean_elm(raw)
    if not obd:
        if not cleaned:
            return ">" in raw
        lines = cleaned.splitlines()
        last = lines[-1]
        if last == "OK" or last.startswith("ELM327") or "ERROR" in cleaned:
            return True
        return ">" in raw and bool(cleaned)

    upper = cleaned.upper()
    if has_ecu_hex(cleaned):
        return True
    if "NO DATA" in upper or "UNABLE TO CONNECT" in upper:
        return True
    if "SEARCHING" in upper:
        return False
    if "STOPPED" in upper or "ERROR" in upper:
        return True
    return ">" in raw and bool(cleaned)


class ElmSession:
    def __init__(
        self,
        transport: Transport,
        *,
        at_timeout: float = DEFAULT_AT_TIMEOUT,
        obd_timeout: float = DEFAULT_OBD_TIMEOUT,
        obd_fast_timeout: float = DEFAULT_OBD_FAST_TIMEOUT,
        obd_retry_timeout: float = DEFAULT_OBD_RETRY_TIMEOUT,
        wait_scale: float = 1.0,
    ) -> None:
        self.transport = transport
        self.at_timeout = at_timeout
        self.obd_timeout = obd_timeout
        self.obd_fast_timeout = obd_fast_timeout
        self.obd_retry_timeout = obd_retry_timeout
        self.wait_scale = wait_scale       # multiplies the pacing sleeps (0 in fast tests)
        self.obd_ready = False
        self.logger = None                 # ActionLogger-compatible: .command(cmd, response, elapsed_ms, label)
        self.cancel: CancelToken | None = None

    # -- lifecycle ---------------------------------------------------------------------------
    @property
    def description(self) -> str:
        return self.transport.description

    def open(self) -> None:
        self.transport.open()
        self._sleep(0.15)
        self.transport.drain(0.3)

    def close(self) -> None:
        self.transport.close()
        self.obd_ready = False

    def handshake(self) -> str:
        """``ATZ`` probe. Raises ``E_ADAPTER_NO_RESPONSE`` if the port is open but silent."""
        reply = self.send("ATZ", wait=0.35, label="probe")
        if not reply:
            raise WwdiagError("E_ADAPTER_NO_RESPONSE", what="The adapter did not answer the reset command (ATZ).",
                              interface=self.description, reason="The port is open but no ELM327 replied.")
        return reply

    # -- I/O ---------------------------------------------------------------------------------
    def _sleep(self, seconds: float) -> None:
        pause = seconds * self.wait_scale
        if pause <= 0:
            return
        if self.cancel is not None:
            self.cancel.wait(pause)
        else:
            time.sleep(pause)

    def send(self, cmd: str, wait: float = 0.35, label: str = "", *, obd: bool = False,
             timeout: float | None = None, quiet: bool = False) -> str:
        if self.cancel is not None:
            self.cancel.raise_if_cancelled()
        started = time.perf_counter()
        read_timeout = timeout if timeout is not None else (self.obd_timeout if obd else self.at_timeout)
        payload = cmd if cmd.endswith("\r") else f"{cmd}\r"
        self.transport.write(payload.encode("ascii", errors="ignore"))
        self._sleep(wait)

        chunks: list[bytes] = []
        text = ""
        deadline = time.monotonic() + read_timeout
        while True:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                break
            if self.cancel is not None:
                self.cancel.raise_if_cancelled()
            try:
                data = self.transport.read_some(min(0.25, remaining))
            except TransportClosed:
                if not chunks:
                    raise
                break
            if not data:
                if chunks and recv_complete(text, obd=obd):
                    break
                continue
            chunks.append(data)
            text = b"".join(chunks).decode("ascii", errors="replace")
            if prompt_seen(text):
                break
            if recv_complete(text, obd=obd):
                # Adapter has not sent the prompt yet: give trailing frames a moment (original heuristic).
                self._sleep(0.08 if cmd.startswith("09") else 0.02)
                try:
                    extra = self.transport.read_some(0.25)
                except TransportClosed:
                    extra = b""
                if extra:
                    chunks.append(extra)
                break

        raw = b"".join(chunks).decode("ascii", errors="replace")
        response = clean_elm(raw)
        elapsed_ms = int((time.perf_counter() - started) * 1000)
        if self.logger is not None and not quiet:
            self.logger.command(cmd, response, elapsed_ms, label=label)
        return response
