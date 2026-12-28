"""Child-process host for the vendored ELM327 emulator.

Runs in its own process because the emulator is CC-BY-NC-SA-4.0 code (kept behind a process boundary),
calls ``os._exit`` in places and reconfigures global logging.  Protocol with the parent (stdout is the
protocol channel; everything else goes to stderr):

    -> one JSON line  {"ready": true, "port": N, "host": "...", "scenario": "...", "pid": P}
    <- the parent keeps stdin open; EOF on stdin (parent gone) or SIGTERM ends the host.

Binds to loopback only (the upstream default binds every interface).
"""

from __future__ import annotations

import argparse
import json
import logging
import os
import signal
import sys
import threading
import time
from pathlib import Path


def _free_port(host: str) -> int:
    """The vendored emulator treats ``net_port=0`` as 'no TCP', so a concrete free port is chosen here."""
    import socket
    with socket.socket() as probe:
        probe.bind((host, 0))
        return probe.getsockname()[1]


def _fail(message: str, code: int) -> int:
    print(message, file=sys.stderr, flush=True)
    return code


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="WWDIAG ELM327 emulator host")
    ap.add_argument("--scenario", default="car")
    ap.add_argument("--port", type=int, default=0, help="0 = pick a free port")
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--list-scenarios", action="store_true")
    ap.add_argument("--no-stdin-watch", action="store_true", help="keep running when stdin is closed (manual runs)")
    args = ap.parse_args(argv)

    proto_out = sys.stdout
    sys.stdout = sys.stderr  # stray prints from the emulator must not corrupt the protocol
    sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "vendor"))
    logging.disable(logging.CRITICAL)
    try:
        import elm.elm as elm_mod
        from elm import Elm
        from elm.obd_message import ObdMessage
    except ImportError as exc:
        return _fail(f"cannot import the emulator: {exc}", 2)

    if args.list_scenarios:
        proto_out.write(json.dumps({"scenarios": list(ObdMessage.keys())}) + "\n")
        proto_out.flush()
        return 0
    if args.scenario not in ObdMessage:
        return _fail(f"unknown scenario {args.scenario!r}; available: {', '.join(ObdMessage)}", 3)

    elm_mod.NETWORK_INTERFACES = args.host
    wanted_port = args.port or _free_port(args.host)
    emulator = Elm(net_port=wanted_port, batch_mode=True)
    emulator.__enter__()
    deadline = time.monotonic() + 8
    while emulator.threadState == emulator.THREAD.STARTING and time.monotonic() < deadline:
        time.sleep(0.05)
    port = None
    while time.monotonic() < deadline and port is None:
        sock = getattr(emulator, "sock_inet", None)
        if sock is not None:
            try:
                port = sock.getsockname()[1]
            except OSError:
                port = None
        time.sleep(0.05)
    if emulator.threadState == emulator.THREAD.TERMINATED or port is None:
        return _fail(f"the emulator could not listen on {args.host}:{wanted_port}", 4)
    emulator.set_sorted_obd_msg(args.scenario)

    stop = threading.Event()
    for sig in (signal.SIGTERM, signal.SIGINT):
        try:
            signal.signal(sig, lambda *_: stop.set())
        except (ValueError, OSError):
            pass
    if not args.no_stdin_watch:
        def watch() -> None:
            try:
                while sys.stdin.readline():
                    pass
            except Exception:
                pass
            stop.set()
        threading.Thread(target=watch, daemon=True).start()

    proto_out.write(json.dumps({"ready": True, "port": port, "host": args.host, "scenario": args.scenario, "pid": os.getpid()}) + "\n")
    proto_out.flush()
    stop.wait()
    try:
        emulator.terminate()
    except Exception:
        pass
    return 0


if __name__ == "__main__":
    sys.exit(main())
