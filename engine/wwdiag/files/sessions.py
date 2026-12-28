"""Session files: write, index, list, compare, backfill.

Refactored from ``obd_scan.write_outputs`` and ``obd-sessions.py`` (same on-disk formats — nothing was
dropped; CSV export does not exist in the original and is not added here):

* ``<base>.json``  session JSON, schema v2          * ``<base>.txt``   human report
* ``<base>.log``   action log (written by ActionLogger)   * ``<base>.done``  marker
* ``<dumps>/index.jsonl``  one record per session   * ``<dumps>/YYYY-MM-DD/sessions/<name>.json``  dated copy
* ``<base>.live.jsonl``    live samples (written by the live monitor)

Behavioural fix (audit): the original ``--vehicle`` filter did nothing for the profile that dumps into
the root folder; here a profile only matches sessions that belong to it.
"""

from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path
from typing import Any, Callable

from ..core.errors import WwdiagError
from ..data.vehicle_profiles import VEHICLE_PROFILES, get_vehicle_profile
from ..protocols.obd2.decode import append_index, enrich_scan_result, session_index_record

METRIC_KEYS = (
    "rpm",
    "speed_kmh",
    "coolant_c",
    "intake_air_c",
    "throttle_pct",
    "fuel_level_pct",
    "control_module_voltage_v",
)


def load_json(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


class SessionStore:
    def __init__(self, dumps_root: Path | str) -> None:
        self.root = Path(dumps_root).expanduser()

    @property
    def index_path(self) -> Path:
        return self.root / "index.jsonl"

    # ------------------------------------------------------------------ writing
    def write_outputs(self, result: dict, output: Path, *, logger: Any = None,
                      now: Callable[[], datetime] = datetime.now) -> tuple[Path, Path, Path]:
        """Write .json, .txt, .done, the index record and the dated archive copy."""
        output = Path(output)
        output.parent.mkdir(parents=True, exist_ok=True)
        # The session id must equal the file stem, otherwise `list` shows an id that `compare` cannot resolve.
        # (The original stamped the id when the scan started and the file name when the program started; with a
        # connection that takes >= 1 s they differ.)
        if output.name.startswith("obd-") and result.get("session_id") != output.name[4:]:
            result["session_id"] = output.name[4:]
        json_path = output.with_suffix(".json")
        txt_path = output.with_suffix(".txt")
        log_path = output.with_suffix(".log")
        done_path = output.with_suffix(".done")

        def note(action: str, detail: str) -> None:
            if logger is not None:
                logger.info(action, detail)

        json_path.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
        note("write_json", str(json_path))
        txt_path.write_text(render_report(result, log_path), encoding="utf-8")
        note("write_txt", str(txt_path))

        append_index(self.index_path, session_index_record(result, json_path))
        note("write_index", str(self.index_path))

        date_dir = self.root / now().strftime("%Y-%m-%d") / "sessions"
        date_dir.mkdir(parents=True, exist_ok=True)
        archive_json = date_dir / json_path.name
        if archive_json.resolve() != json_path.resolve():
            archive_json.write_text(json_path.read_text(encoding="utf-8"), encoding="utf-8")
            note("write_archive", str(archive_json))

        done_path.write_text(
            f"ok={result.get('success')}\njson={json_path}\ntxt={txt_path}\nlog={log_path}\nindex={self.index_path}\n",
            encoding="utf-8",
        )
        note("write_done", str(done_path))
        return json_path, txt_path, log_path

    # ------------------------------------------------------------------ index
    def load_index(self) -> list[dict[str, Any]]:
        if not self.index_path.exists():
            return []
        rows: list[dict[str, Any]] = []
        for line in self.index_path.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if line:
                rows.append(json.loads(line))
        return rows

    def write_index(self, rows: list[dict[str, Any]]) -> None:
        self.index_path.parent.mkdir(parents=True, exist_ok=True)
        self.index_path.write_text(
            "\n".join(json.dumps(row, ensure_ascii=False) for row in rows) + ("\n" if rows else ""),
            encoding="utf-8",
        )

    # ------------------------------------------------------------------ discovery
    def find_session_files(self, *, vehicle_id: str | None = None) -> list[Path]:
        files: list[Path] = []
        for found in (self.root.glob("obd-*.json"), self.root.glob("*/sessions/obd-*.json"), self.root.glob("*/obd-*.json")):
            files.extend(found)
        if vehicle_id:
            try:
                profile = get_vehicle_profile(vehicle_id)
            except ValueError:
                profile = None
            if profile is not None:
                files = [p for p in files if self._matches_profile(p, profile)]
        seen: set[str] = set()
        result: list[Path] = []
        for path in sorted(files, key=lambda p: p.name):
            key = str(path.resolve())
            if key not in seen:
                seen.add(key)
                result.append(path)
        return result

    def _is_dated_archive(self, path: Path) -> bool:
        return path.parent.name == "sessions" and path.parent.parent.parent == self.root

    def _matches_profile(self, path: Path, profile: Any) -> bool:
        if self._is_dated_archive(path):
            # archive copies are not separated per vehicle: only their content says whose they are
            try:
                data = load_json(path)
            except (OSError, ValueError):
                return False
            vid = (data.get("context") or {}).get("vehicle_id") or (data.get("vehicle_profile") or {}).get("id")
            return vid == profile.id
        return self._belongs_to(path, profile.dumps_subdir)

    def _belongs_to(self, path: Path, subdir: str) -> bool:
        if subdir:
            scoped = self.root / subdir
            return scoped in path.parents or path.parent == scoped
        other = {p.dumps_subdir for p in VEHICLE_PROFILES.values() if p.dumps_subdir}
        try:
            rel = path.relative_to(self.root)
        except ValueError:
            return False
        return not (rel.parts and rel.parts[0] in other)

    def resolve_session(self, token: str, *, vehicle_id: str | None = None) -> Path | None:
        direct = self.root / f"obd-{token}.json"
        if direct.exists():
            return direct
        direct2 = self.root / f"{token}.json"
        if direct2.exists():
            return direct2
        if vehicle_id:
            try:
                scoped = self.root / get_vehicle_profile(vehicle_id).dumps_subdir / f"obd-{token}.json"
                if scoped.exists():
                    return scoped
            except ValueError:
                pass
        matches = [p for p in self.find_session_files(vehicle_id=vehicle_id) if token in p.name]
        # A normal scan leaves two files per session (primary + dated archive copy): they are one session.
        # (The original treated them as an ambiguity, so a fragment never resolved.)
        names = {p.name for p in matches}
        if len(names) != 1:
            return None
        primaries = [p for p in matches if not self._is_dated_archive(p)]
        return (primaries or matches)[0]

    def read(self, token: str, *, vehicle_id: str | None = None) -> dict[str, Any]:
        path = self.resolve_session(token, vehicle_id=vehicle_id)
        if path is None:
            raise WwdiagError("E_SESSION_NOT_FOUND", what=f"No unique session matches '{token}'.")
        return enrich_scan_result(load_json(path))

    # ------------------------------------------------------------------ list / backfill
    def list(self, *, vehicle_id: str | None = None) -> list[dict[str, Any]]:
        rows = self.load_index()
        if vehicle_id:
            rows = [
                row for row in rows
                if (row.get("context") or {}).get("vehicle_id") == vehicle_id
                or (row.get("vehicle_profile") or {}).get("id") == vehicle_id
            ]
        return rows

    def summaries(self, *, vehicle_id: str | None = None) -> list[dict[str, Any]]:
        """Compact rows for a UI list (newest first)."""
        out = []
        for row in self.list(vehicle_id=vehicle_id):
            summary = row.get("summary") or {}
            ctx = row.get("context") or {}
            engine = summary.get("engine") or {}
            out.append({
                "session_id": row.get("session_id"),
                "started_at": row.get("started_at"),
                "finished_at": row.get("finished_at"),
                "vehicle": ctx.get("vehicle_display") or (row.get("vehicle_profile") or {}).get("display_name") or ctx.get("vehicle_id"),
                "vehicle_id": ctx.get("vehicle_id") or (row.get("vehicle_profile") or {}).get("id"),
                "label": ctx.get("label", summary.get("label")),
                "state": ctx.get("vehicle_state", summary.get("vehicle_state")),
                "ecu_connected": row.get("ecu_connected"),
                "success": row.get("success"),
                "vin": summary.get("vin"),
                "dtc_count": summary.get("dtc_count", 0),
                "rpm": engine.get("rpm"),
                "coolant_c": engine.get("coolant_c"),
                "path": row.get("path"),
            })
        out.sort(key=lambda r: r.get("session_id") or "", reverse=True)
        return out

    def backfill(self, *, rebuild: bool = False, vehicle_id: str | None = None) -> int:
        """Re-decode older session JSON files and (re)build the index.

        Like the original this **rewrites** each processed session JSON with the enriched version.
        """
        rows: list[dict[str, Any]] = [] if rebuild else self.load_index()
        existing_ids = {row.get("session_id") for row in rows}
        added = 0
        for path in self.find_session_files(vehicle_id=vehicle_id):
            raw = load_json(path)
            session_id = path.stem.removeprefix("obd-")
            raw["session_id"] = session_id
            enriched = enrich_scan_result(raw)
            if session_id in existing_ids and not rebuild:
                continue
            record = session_index_record(enriched, path)
            if session_id in existing_ids and rebuild:
                rows = [row for row in rows if row.get("session_id") != session_id]
            rows.append(record)
            existing_ids.add(session_id)
            added += 1
            path.write_text(json.dumps(enriched, ensure_ascii=False, indent=2), encoding="utf-8")
        rows.sort(key=lambda row: row.get("session_id") or "")
        self.write_index(rows)
        return added


# ---------------------------------------------------------------------- compare
def compare_sessions(left: dict[str, Any], right: dict[str, Any]) -> dict[str, Any]:
    """Structured difference between two enriched sessions (metrics limited to ``METRIC_KEYS``)."""
    left_ctx, right_ctx = left.get("context") or {}, right.get("context") or {}

    def vehicle(s: dict[str, Any], ctx: dict[str, Any]) -> Any:
        return ctx.get("vehicle_display") or (s.get("vehicle_profile") or {}).get("display_name")

    left_metrics, right_metrics = left.get("metrics") or {}, right.get("metrics") or {}
    ecus: dict[str, dict[str, Any]] = {}
    for ecu_id in sorted(set(left_metrics) | set(right_metrics)):
        lvals, rvals = left_metrics.get(ecu_id, {}), right_metrics.get(ecu_id, {})
        changes: dict[str, Any] = {}
        for key in sorted(set(lvals) | set(rvals)):
            if key not in METRIC_KEYS:
                continue
            lv, rv = lvals.get(key), rvals.get(key)
            delta = rv - lv if isinstance(lv, (int, float)) and isinstance(rv, (int, float)) else None
            changes[key] = {"left": lv, "right": rv, "delta": delta, "changed": lv != rv}
        ecus[ecu_id] = changes
    left_dtc, right_dtc = set(left.get("dtc_all") or []), set(right.get("dtc_all") or [])
    return {
        "left": left.get("session_id", "?"),
        "right": right.get("session_id", "?"),
        "vehicle": [vehicle(left, left_ctx), vehicle(right, right_ctx)],
        "state": [left_ctx.get("vehicle_state"), right_ctx.get("vehicle_state")],
        "label": [left_ctx.get("label"), right_ctx.get("label")],
        "ecus": ecus,
        "dtc": {
            "unchanged": left_dtc == right_dtc,
            "count": len(left_dtc),
            "only_left": sorted(left_dtc - right_dtc),
            "only_right": sorted(right_dtc - left_dtc),
        },
    }


# ---------------------------------------------------------------------- TXT report (format unchanged)
def render_report(result: dict, log_path: Path) -> str:
    summary = result.get("summary") or {}
    ctx = result.get("context") or {}
    lines = [
        "OBD scan",
        f"session_id: {result.get('session_id')}",
        f"vehicle: {ctx.get('vehicle_display') or (result.get('vehicle_profile') or {}).get('display_name')}",
        f"label: {ctx.get('label')}",
        f"vehicle_state: {ctx.get('vehicle_state')}",
        f"note: {ctx.get('note') or '—'}",
        f"started: {result.get('started_at')}",
        f"finished: {result.get('finished_at')}",
        f"wifi: {result.get('wifi_ssid')}",
        f"ip: {result.get('local_ip')}",
        f"adapter: {result.get('adapter')}",
        f"scan_mode: {result.get('scan_mode')}",
        f"protocol_used: {result.get('protocol_used')}",
        f"ecu_connected: {result.get('ecu_connected')}",
        f"success: {result.get('success')}",
        f"log: {log_path}",
        "",
    ]
    live_meta = result.get("live") or {}
    if live_meta:
        lines.extend([
            "live:",
            f"  samples: {live_meta.get('samples')}",
            f"  interval_s: {live_meta.get('interval_s')}",
            f"  pids: {', '.join(live_meta.get('pids_polled') or [])}",
            f"  jsonl: {live_meta.get('jsonl')}",
            "",
        ])
    if result.get("warnings"):
        lines.append("warnings:")
        lines.extend(f"  - {w}" for w in result["warnings"])
        lines.append("")
    vin = (result.get("vehicle") or {}).get("vin") or result.get("vin")
    if vin:
        lines.extend(["VIN:", f"  {vin}", ""])
    if summary.get("dtc"):
        lines.extend(["DTC:", f"  {', '.join(summary['dtc'])}", ""])
    elif result.get("dtc"):
        lines.append("DTC:")
        for key, codes in result["dtc"].items():
            lines.append(f"  {key}: {', '.join(codes) if codes else 'нет'}")
        lines.append("")

    lines.append("metrics (engine 7E8):")
    engine = summary.get("engine") or (result.get("metrics") or {}).get("7E8", {})
    if engine:
        for key, val in sorted(engine.items()):
            lines.append(f"  {key}: {val}")
    else:
        lines.append("  —")
    lines.append("")
    lines.append("metrics (transmission 7E9):")
    transmission = summary.get("transmission") or (result.get("metrics") or {}).get("7E9", {})
    if transmission:
        for key, val in sorted(transmission.items()):
            lines.append(f"  {key}: {val}")
    else:
        lines.append("  —")
    lines.append("")
    lines.append("raw commands:")
    for cmd, resp in result.get("commands", {}).items():
        lines.append(f"--- {cmd} ---")
        lines.append(resp or "(пусто)")
        lines.append("")
    return "\n".join(lines)


def read_live_samples(path: Path, limit: int | None = None) -> list[dict[str, Any]]:
    rows = [json.loads(line) for line in Path(path).read_text(encoding="utf-8").splitlines() if line.strip()]
    return rows[-limit:] if limit else rows
