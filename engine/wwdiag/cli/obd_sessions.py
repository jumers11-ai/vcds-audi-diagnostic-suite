#!/usr/bin/env python3
"""Index, list and compare OBD scan sessions — command-line front end (same output as the original obd-sessions.py)."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from ..data import paths
from ..files.sessions import SessionStore, compare_sessions, load_json
from ..protocols.obd2.decode import enrich_scan_result


def print_list(store: SessionStore, vehicle_id: str | None) -> None:
    rows = store.list(vehicle_id=vehicle_id)
    if not rows:
        print("index.jsonl пуст. Запустите: python -m wwdiag sessions backfill")
        return
    print(f"{'session_id':<18} {'vehicle':<18} {'state':<16} {'label':<20} {'ecu':<5} {'dtc':<4} rpm  coolant")
    print("-" * 108)
    for row in rows:
        summary = row.get("summary") or {}
        engine = summary.get("engine") or {}
        ctx = row.get("context") or {}
        vehicle = (ctx.get("vehicle_display") or (row.get("vehicle_profile") or {}).get("display_name") or ctx.get("vehicle_id") or "—")
        print(f"{row.get('session_id','?'):<18} {str(vehicle)[:18]:<18} "
              f"{ctx.get('vehicle_state', summary.get('vehicle_state', '?')):<16} "
              f"{ctx.get('label', summary.get('label', '?')):<20} "
              f"{str(row.get('ecu_connected')):<5} {summary.get('dtc_count', 0):<4} "
              f"{engine.get('rpm', '—'):>4} {engine.get('coolant_c', '—'):>7}")


def print_compare(diff: dict) -> None:
    print(f"Сравнение: {diff['left']}  →  {diff['right']}")
    print("")
    print(f"vehicle: {diff['vehicle'][0] or '—'} → {diff['vehicle'][1] or '—'}")
    print(f"state:  {diff['state'][0]} → {diff['state'][1]}")
    print(f"label:  {diff['label'][0]} → {diff['label'][1]}")
    print("")
    for ecu_id, changes in diff["ecus"].items():
        print(f"[{ecu_id}]")
        for key, c in changes.items():
            if not c["changed"]:
                print(f"  {key}: {c['left']}")
            else:
                delta = f" ({c['delta']:+.1f})" if c["delta"] is not None else ""
                print(f"  {key}: {c['left']} → {c['right']}{delta}")
        print("")
    dtc = diff["dtc"]
    if not dtc["unchanged"]:
        print("DTC:")
        print(f"  только в {diff['left']}: {', '.join(dtc['only_left']) or '—'}")
        print(f"  только в {diff['right']}: {', '.join(dtc['only_right']) or '—'}")
    else:
        print(f"DTC: без изменений ({dtc['count']})")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="wwdiag sessions", description="OBD sessions index / compare")
    parser.add_argument("--dumps", type=Path, default=paths.repo_root() / "obd-dumps")
    parser.add_argument("--vehicle", default="", help="Фильтр по профилю авто: exeed_vx, honda_civic_2013, generic_obd2 (пусто = все)")
    sub = parser.add_subparsers(dest="cmd", required=True)
    sub.add_parser("backfill", help="Пересобрать index.jsonl и обогатить старые JSON")
    sub.add_parser("rebuild", help="Полностью пересобрать index.jsonl")
    sub.add_parser("list", help="Список сессий из index.jsonl")
    compare = sub.add_parser("compare", help="Сравнить две сессии")
    compare.add_argument("left", help="session_id или фрагмент имени файла")
    compare.add_argument("right", help="session_id или фрагмент имени файла")
    args = parser.parse_args(argv)

    store = SessionStore(args.dumps.expanduser().resolve())
    vehicle_id = args.vehicle.strip() or None
    if args.cmd == "backfill":
        added = store.backfill(vehicle_id=vehicle_id)
        print(f"index.jsonl: +{added} сессий, всего {len(store.load_index())}")
        return 0
    if args.cmd == "rebuild":
        added = store.backfill(rebuild=True, vehicle_id=vehicle_id)
        print(f"index.jsonl: пересобран, {added} сессий")
        return 0
    if args.cmd == "list":
        print_list(store, vehicle_id)
        return 0
    if args.cmd == "compare":
        left = store.resolve_session(args.left, vehicle_id=vehicle_id)
        right = store.resolve_session(args.right, vehicle_id=vehicle_id)
        if left is None or right is None:
            print("Не найдена сессия:", args.left if left is None else args.right)
            return 2
        print_compare(compare_sessions(enrich_scan_result(load_json(left)), enrich_scan_result(load_json(right))))
        return 0
    return 2


if __name__ == "__main__":
    sys.exit(main())
