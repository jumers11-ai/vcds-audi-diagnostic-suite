"""A scripted ELM327 adapter on a loopback TCP port, for deterministic transport/session tests."""

from __future__ import annotations

import socket
import threading
import time
from typing import Callable, Union

Responder = Union[dict, Callable[[str], Union[str, None]]]


class FakeElmServer:
    def __init__(self, responses: Responder, *, prompt: bool = True, delay: float = 0.0, close_after: int | None = None,
                 silent: bool = False) -> None:
        self.responses = responses
        self.prompt = prompt
        self.delay = delay
        self.close_after = close_after
        self.silent = silent
        self.received: list[str] = []
        self.port = 0
        self._srv = socket.socket()
        self._srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self._srv.bind(("127.0.0.1", 0))
        self._srv.listen(1)
        self.port = self._srv.getsockname()[1]
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._run, daemon=True)

    def start(self) -> "FakeElmServer":
        self._thread.start()
        return self

    def stop(self) -> None:
        self._stop.set()
        try:
            self._srv.close()
        except OSError:
            pass

    def __enter__(self) -> "FakeElmServer":
        return self.start()

    def __exit__(self, *exc: object) -> None:
        self.stop()

    def _reply(self, cmd: str) -> str | None:
        if callable(self.responses):
            return self.responses(cmd)
        return self.responses.get(cmd.upper().replace(" ", ""), "?")

    def _run(self) -> None:
        try:
            conn, _ = self._srv.accept()
        except OSError:
            return
        conn.settimeout(0.2)
        buf = b""
        handled = 0
        with conn:
            while not self._stop.is_set():
                try:
                    data = conn.recv(1024)
                except socket.timeout:
                    continue
                except OSError:
                    return
                if not data:
                    return
                buf += data
                while b"\r" in buf:
                    line, buf = buf.split(b"\r", 1)
                    cmd = line.decode("ascii", "ignore").strip()
                    if not cmd:
                        continue
                    self.received.append(cmd)
                    handled += 1
                    if self.close_after is not None and handled > self.close_after:
                        return
                    if self.silent:
                        continue
                    if self.delay:
                        time.sleep(self.delay)
                    resp = self._reply(cmd)
                    if resp is None:
                        continue
                    text = resp.replace("\n", "\r") + ("\r\r>" if self.prompt else "\r")
                    try:
                        conn.sendall(text.encode("ascii"))
                    except OSError:
                        return
