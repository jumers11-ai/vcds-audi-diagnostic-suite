"""``python -m wwdiag <command>`` — engine entry point."""

from __future__ import annotations

import argparse
import sys


def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    parser = argparse.ArgumentParser(prog="wwdiag", description="WWDIAG diagnostic engine")
    sub = parser.add_subparsers(dest="cmd", required=True)
    sub.add_parser("serve", help="JSON-RPC worker over stdio (used by the desktop app)")
    sub.add_parser("scan", help="OBD-II scan / live monitor (same flags as the original obd_scan.py)", add_help=False)
    sub.add_parser("sessions", help="list / compare / backfill sessions (same as the original obd-sessions.py)", add_help=False)
    sub.add_parser("emulator", help="run the bundled ELM327 emulator in the foreground", add_help=False)
    sub.add_parser("info", help="print engine and data information")
    if not argv:
        parser.print_help()
        return 2
    cmd, rest = argv[0], argv[1:]
    if cmd == "serve":
        from wwdiag.rpc import RpcServer
        if hasattr(sys.stdin, "reconfigure"):
            sys.stdin.reconfigure(encoding="utf-8")
            sys.stdout.reconfigure(encoding="utf-8")
        return RpcServer().serve()
    if cmd == "scan":
        from wwdiag.cli.obd_scan import main as scan_main
        return scan_main(rest)
    if cmd == "sessions":
        from wwdiag.cli.obd_sessions import main as sessions_main
        return sessions_main(rest)
    if cmd == "emulator":
        from wwdiag.emulator.host import main as host_main
        return host_main(["--no-stdin-watch", *rest])
    if cmd == "info":
        import json
        from wwdiag import __version__
        from wwdiag.data import DtcDictionary, EcuAddressBook
        print(json.dumps({"version": __version__, "dtc_sources": DtcDictionary().stats(), "ecu_address_rows": len(EcuAddressBook().rows)},
                         indent=2, ensure_ascii=False))
        return 0
    parser.parse_args(argv)
    return 2


if __name__ == "__main__":
    sys.exit(main())
