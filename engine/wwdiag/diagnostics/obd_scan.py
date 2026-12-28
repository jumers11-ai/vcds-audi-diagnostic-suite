"""OBD-II scan and live monitor.

Ported function-by-function from the original ``obd_scan.py`` (probe with protocol fallback, Mode 01
discovery/query, Mode 09, DTC 03/07/0A, Mode 02 freeze frame, Mode 06 discovery, live monitor).  The
logic is unchanged; what changed is the frame around it:

* no module globals / ``print`` — a logger, a cancel token and a progress callback are injected;
* the session is provided (opened by the connection manager or the CLI), not created here;
* the scan can stop early when no ECU answers (``abort_if_no_ecu``; the original continued for minutes);
* live mode stops on the cancel token (the original only on Ctrl+C) and reports samples through a callback.

All requests are READ operations (Modes 01/02/03/06/07/09/0A).
"""

from __future__ import annotations

import json
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable

from ..core.cancel import CancelToken
from ..core.errors import WwdiagError
from ..data.vehicle_profiles import VehicleProfile, get_vehicle_profile
from ..protocols.elm327 import (PROTOCOL_MAP, ElmSession, build_init_commands, is_failed_obd_response, protocols_to_try)
from ..protocols.elm327.status import classify_status, status_error
from ..protocols.obd2.decode import (decode_command, decode_vin, enrich_scan_result, merge_dtc_lists, parse_dtcs)
from ..protocols.obd2.pids import (MODE01_DISCOVERY_COMMANDS, MODE09_DISCOVERY_COMMANDS, MODE09_INFO_COMMANDS,
                                   PID_01_NAMES, parse_supported_pids, parse_supported_pids_from_response,
                                   _parse_response_frames as parse_frames, strip_isotp)

MODE01_RANGE_MARKERS = frozenset({"00", "20", "40", "60", "80", "A0", "C0"})
MODE09_STATIC_COMMANDS = tuple(MODE09_INFO_COMMANDS)
DTC_COMMANDS = (("03", "dtc_stored"), ("07", "dtc_pending"), ("0A", "dtc_permanent"))
# Mode 02 freeze-frame snapshot — same PID set as Mode 01 when the DTC was set
MODE02_CORE_COMMANDS = ("0200", "0202", "0204", "0205", "020C", "020D", "0211")
# Mode 06: on-board monitor test results (CAN: request supported MIDs, then dump)
MODE06_DISCOVERY_COMMANDS = ("0600", "0620", "0640", "0660", "0680", "06A0", "06C0")
SLOW_LIVE_PIDS = frozenset({"A6"})  # odometer: polled on the first and every 10th cycle

SCAN_PHASES = ("probe", "mode01_discovery", "mode01_query", "mode09", "dtc", "freeze_frame", "mode06")
LIVE_PHASES = ("probe", "discovery", "live")

NO_ECU_MESSAGE = ("The adapter answered, but no ECU responded (SEARCHING/STOPPED). Switch the ignition ON and check the "
                  "OBD-II connector, an alarm that blocks the OBD port, and that the car uses CAN.")


# ---------------------------------------------------------------------------------------------- helpers
def normalize_pid_hex(pid: str) -> str:
    pid = pid.upper()
    if len(pid) == 4 and pid.startswith(("01", "09")):
        return pid[2:]
    return pid


def pid01_name(cmd: str) -> str:
    suffix = cmd[2:] if len(cmd) == 4 and cmd.startswith("01") else cmd
    return PID_01_NAMES.get(cmd) or PID_01_NAMES.get(suffix, "")


def discovery_block_supported(supported: list[str], disc_cmd: str) -> bool:
    if disc_cmd.endswith("00"):
        return True
    marker = disc_cmd[2:4].upper()
    return marker in {normalize_pid_hex(p) for p in supported}


def pids_to_query_commands(supported: list[str], mode: str) -> list[str]:
    markers = MODE01_RANGE_MARKERS if mode == "01" else frozenset({"00"})
    cmds: list[str] = []
    seen: set[str] = set()
    for pid in supported:
        suffix = normalize_pid_hex(pid)
        if suffix in markers:
            continue
        cmd = pid if len(pid) == 4 else f"{mode}{suffix}"
        if cmd not in seen:
            seen.add(cmd)
            cmds.append(cmd)
    return sorted(cmds)


def parse_live_pids_arg(raw: str, default: tuple[str, ...]) -> list[str]:
    if not raw.strip():
        return list(default)
    out: list[str] = []
    seen: set[str] = set()
    for part in raw.replace(" ", "").split(","):
        if not part:
            continue
        pid = part.upper()
        if pid.startswith("01") and len(pid) == 4:
            pid = pid[2:]
        pid = normalize_pid_hex(pid)
        if pid not in seen:
            seen.add(pid)
            out.append(pid)
    return out or list(default)


def format_live_line(n: int, elapsed_s: float, metrics: dict[str, Any], cycle_ms: int) -> str:
    keys = (("rpm", "RPM"), ("speed_kmh", "V"), ("coolant_c", "ECT"), ("calculated_engine_load", "LOAD"),
            ("throttle_pct", "TPS"), ("intake_manifold_absolute_pressure", "MAP"), ("fuel_rail_gauge_pressure", "RAIL"),
            ("control_module_voltage_v", "VBAT"), ("short_term_fuel_trim_bank_1", "STFT"),
            ("long_term_fuel_trim_bank_1", "LTFT"), ("timing_advance", "SA"))
    parts = [f"#{n:<4}", f"{elapsed_s:6.1f}s", f"{cycle_ms:4}ms"]
    for key, label in keys:
        if key not in metrics:
            continue
        val = metrics[key]
        if isinstance(val, float):
            parts.append(f"{label}={val:.1f}" if abs(val) < 1000 else f"{label}={val:.0f}")
        else:
            parts.append(f"{label}={val}")
    return "  ".join(parts)


@dataclass
class ScanOptions:
    label: str = "unspecified"
    vehicle_state: str = "unknown"
    note: str = ""
    protocol: str = "auto"                       # key of PROTOCOL_MAP
    vehicle_profile: VehicleProfile | None = None
    abort_if_no_ecu: bool = True                 # False = original behaviour (keep querying an unresponsive vehicle)
    session_id: str | None = None                # normally the output file stamp; default: start time of the scan
    # live monitor
    interval: float = 1.0
    live_pids: list[str] | None = None
    # environment facts supplied by the caller (the CLI fills them on macOS; the engine leaves them empty)
    environment: dict[str, Any] = field(default_factory=dict)
    adapter: dict[str, Any] | None = None
    hosts_tried: tuple[str, ...] = ()
    ports_tried: tuple[int, ...] = ()


class ObdScanner:
    """Runs OBD-II operations on an already-open :class:`ElmSession`."""

    def __init__(self, session: ElmSession, *, logger: Any = None, cancel: CancelToken | None = None,
                 progress: Callable[[dict[str, Any]], None] | None = None) -> None:
        self.session = session
        self.logger = logger
        self.cancel = cancel
        self._progress = progress
        self.step = 0
        self.phase = ""
        self._phases: tuple[str, ...] = SCAN_PHASES
        session.logger = logger
        session.cancel = cancel

    # -- reporting ---------------------------------------------------------------------------
    def _info(self, action: str, detail: str = "", **data: Any) -> None:
        if self.logger is not None:
            self.logger.info(action, detail, **data)

    def _warn(self, action: str, detail: str = "", **data: Any) -> None:
        if self.logger is not None:
            self.logger.warn(action, detail, **data)

    def _error(self, action: str, detail: str = "", **data: Any) -> None:
        if self.logger is not None:
            self.logger.error(action, detail, **data)

    def _enter_phase(self, name: str) -> None:
        self.phase = name
        self._emit(f"phase: {name}")

    def _emit(self, message: str) -> None:
        if self._progress is not None:
            index = self._phases.index(self.phase) + 1 if self.phase in self._phases else 0
            self._progress({"type": "progress", "phase": self.phase, "phase_index": index,
                            "phase_count": len(self._phases), "step": self.step, "message": message})

    def _msg(self, text: str) -> None:
        self._info("message", text)
        self._emit(text)

    def _next(self, text: str) -> None:
        self.step += 1
        self._msg(f"[{self.step}] {text}")

    # -- low level ---------------------------------------------------------------------------
    def query_obd(self, cmd: str, *, label: str, retry_probe: bool = False, quiet: bool = False) -> str:
        s = self.session
        timeout = s.obd_fast_timeout if s.obd_ready else s.obd_timeout
        wait = 0.25 if cmd.startswith("09") else (0.05 if s.obd_ready else 0.12)
        response = s.send(cmd, wait=wait, label=label, obd=True, timeout=timeout, quiet=quiet)
        if retry_probe and is_failed_obd_response(response):
            self._warn("obd_retry", f"{cmd} returned nothing, retrying with a {s.obd_retry_timeout:g}s timeout")
            self._msg(f"{cmd} returned no data — retrying with a {int(s.obd_retry_timeout)} s timeout...")
            response = s.send(cmd, wait=0.2, label=f"{label}_retry", obd=True, timeout=s.obd_retry_timeout, quiet=quiet)
        if not is_failed_obd_response(response):
            s.obd_ready = True
        return response

    def run_init(self, atsp_cmd: str, result: dict, *, include_atz: bool = True) -> str:
        protocol_used = ""
        for cmd in build_init_commands(atsp_cmd, include_atz=include_atz):
            self._next(cmd)
            wait = 0.35 if cmd == "ATZ" else 0.08
            response = self.session.send(cmd, wait=wait, label="init")
            result["commands"][cmd] = response
            if cmd == "ATDPN":
                protocol_used = response.strip().splitlines()[-1] if response else ""
        return protocol_used

    def try_ecu_probe(self, result: dict, atsp_cmd: str) -> tuple[str, str]:
        response = ""
        protocol_used = ""
        for idx, proto in enumerate(protocols_to_try(atsp_cmd)):
            if idx > 0:
                self._msg(f"trying protocol {proto}...")
                self._info("protocol_try", proto)
            self.session.obd_ready = False
            # ATZ was already sent by the handshake — skip it on the first protocol attempt
            protocol_used = self.run_init(proto, result, include_atz=(idx > 0))
            response = self.query_obd("0100", label=f"probe_0100_{proto}", retry_probe=True)
            result["commands"]["0100"] = response
            if not is_failed_obd_response(response):
                return protocol_used, response
        return protocol_used, response

    # -- discovery ---------------------------------------------------------------------------
    def discover_mode01_pids(self, result: dict, *, skip_first: bool = False) -> list[str]:
        supported: list[str] = []
        seen_pids: set[str] = set()
        for disc_cmd in MODE01_DISCOVERY_COMMANDS:
            if not discovery_block_supported(supported, disc_cmd):
                break
            if skip_first and disc_cmd == "0100":
                response = result["commands"].get("0100", "")
                skip_first = False
            else:
                self._next(f"{disc_cmd} (mode01 discovery)")
                response = self.query_obd(disc_cmd, label=f"discover_{disc_cmd}")
                result["commands"][disc_cmd] = response
            if is_failed_obd_response(response):
                break
            result["ecu_connected"] = True
            for pid in parse_supported_pids_from_response(disc_cmd, response):
                norm = normalize_pid_hex(pid)
                if norm not in seen_pids:
                    seen_pids.add(norm)
                    supported.append(norm)
        self._msg(f"discovered {len(supported)} mode01 PIDs")
        self._info("mode01_discovered", count=len(supported), pids=supported)
        return supported

    def discover_mode09_pids(self, result: dict) -> list[str]:
        """Only 0900 is a bitmap. VIN/CALID/ECU name are queried later via MODE09_STATIC_COMMANDS."""
        supported: list[str] = []
        seen_pids: set[str] = set()
        for disc_cmd in MODE09_DISCOVERY_COMMANDS:
            self._next(f"{disc_cmd} (mode09 discovery)")
            response = self.query_obd(disc_cmd, label=f"discover_{disc_cmd}")
            result["commands"][disc_cmd] = response
            if is_failed_obd_response(response):
                continue  # many ECUs leave Mode 09 sparse — still try VIN/CALID later
            result["ecu_connected"] = True
            for pid in parse_supported_pids_from_response(disc_cmd, response):
                norm = normalize_pid_hex(pid)
                if norm not in seen_pids:
                    seen_pids.add(norm)
                    supported.append(norm)
        self._msg(f"discovered {len(supported)} mode09 PIDs")
        self._info("mode09_discovered", count=len(supported), pids=supported)
        return supported

    # -- queries -----------------------------------------------------------------------------
    def query_mode01_pids(self, result: dict, supported: list[str]) -> None:
        for cmd in pids_to_query_commands(supported, "01"):
            if cmd in result["commands"]:
                continue
            name = pid01_name(cmd)
            self._next(f"querying {cmd} {'(' + name + ')' if name else ''}".rstrip())
            response = self.query_obd(cmd, label=name or cmd)
            result["commands"][cmd] = response
            if not is_failed_obd_response(response):
                result["ecu_connected"] = True

    def query_mode09_commands(self, result: dict, supported: list[str]) -> None:
        cmds = set(pids_to_query_commands(supported, "09"))
        cmds.update(MODE09_STATIC_COMMANDS)
        for cmd in sorted(cmds):
            if cmd in result["commands"]:
                continue
            self._next(f"querying {cmd} (mode09)")
            response = self.query_obd(cmd, label=cmd)
            result["commands"][cmd] = response
            if not is_failed_obd_response(response):
                result["ecu_connected"] = True
            if cmd == "0902":
                result["vin"] = decode_vin(response)
                self._info("vin_parsed", result["vin"] or "not received")

    def query_dtc_commands(self, result: dict) -> None:
        for cmd, label in DTC_COMMANDS:
            self._next(f"{cmd} ({label})")
            response = self.query_obd(cmd, label=label)
            result["commands"][cmd] = response
            if not is_failed_obd_response(response):
                result["ecu_connected"] = True
            result["dtc"][label] = merge_dtc_lists([parse_dtcs(response)])
            self._info("dtc_parsed", label, codes=result["dtc"][label])

    def query_mode02_freeze_frame(self, result: dict) -> None:
        """Mode 02 — sensor snapshot at the moment a DTC was stored (raw capture; not decoded)."""
        for cmd in MODE02_CORE_COMMANDS:
            if cmd in result["commands"]:
                continue
            self._next(f"{cmd} (freeze_frame)")
            response = self.query_obd(cmd, label=f"freeze_{cmd}")
            result["commands"][cmd] = response
            if not is_failed_obd_response(response):
                result["ecu_connected"] = True

    @staticmethod
    def parse_mode06_supported(response: str, disc_cmd: str) -> list[str]:
        """Mode 06 CAN supported-MID bitmap (service 0x46)."""
        if not response or len(disc_cmd) < 4:
            return []
        disc_val = int(disc_cmd[2:4], 16)
        base = 0 if disc_val == 0 else disc_val
        found: list[str] = []
        seen: set[str] = set()
        for frames in parse_frames(response).values():
            for frame in frames:
                payload = strip_isotp(frame)
                if len(payload) < 6 or payload[0] != 0x46 or payload[1] != disc_val:
                    continue
                for mid in parse_supported_pids(base, payload):
                    if mid not in seen:
                        seen.add(mid)
                        found.append(mid)
        return found

    def query_mode06_tests(self, result: dict) -> list[str]:
        """Mode 06 — on-board monitor test results (raw MID dumps)."""
        supported: list[str] = []
        seen: set[str] = set()
        for disc_cmd in MODE06_DISCOVERY_COMMANDS:
            self._next(f"{disc_cmd} (mode06 discovery)")
            response = self.query_obd(disc_cmd, label=f"discover_{disc_cmd}")
            result["commands"][disc_cmd] = response
            if is_failed_obd_response(response):
                break
            result["ecu_connected"] = True
            for mid in self.parse_mode06_supported(response, disc_cmd):
                if mid not in seen:
                    seen.add(mid)
                    supported.append(mid)
        for mid in supported:
            if mid in MODE01_RANGE_MARKERS:
                continue
            cmd = f"06{mid}"
            if cmd in result["commands"]:
                continue
            self._next(f"querying {cmd} (mode06)")
            result["commands"][cmd] = self.query_obd(cmd, label=f"mode06_{mid}")
        self._msg(f"discovered {len(supported)} mode06 MIDs")
        self._info("mode06_discovered", count=len(supported), mids=supported)
        result["supported_mids_mode06"] = supported
        return supported

    # -- result skeleton ---------------------------------------------------------------------
    @staticmethod
    def _new_result(options: ScanOptions, profile: VehicleProfile, scan_mode: str) -> dict:
        env = options.environment or {}
        return {
            "schema_version": 2,
            "session_id": options.session_id or datetime.now().strftime("%Y%m%d-%H%M%S"),
            "started_at": datetime.now(timezone.utc).isoformat(),
            "vehicle_profile": profile.to_context(),
            "context": {
                "label": options.label,
                "vehicle_state": options.vehicle_state,
                "note": options.note,
                "vehicle_id": profile.id,
                "vehicle_display": profile.display_name,
            },
            "hosts_tried": list(options.hosts_tried),
            "ports_tried": list(options.ports_tried),
            "wifi_ssid": env.get("wifi_ssid"),
            "local_ip": env.get("local_ip"),
            "warnings": list(env.get("warnings") or []),
            "adapter": options.adapter,
            "commands": {},
            "dtc": {},
            "vin": None,
            "supported_pids_mode01": [],
            "supported_pids_mode09": [],
            "supported_mids_mode06": [],
            "protocol_used": None,
            "scan_mode": scan_mode,
            "ecu_connected": False,
            "success": False,
            "error": None,
            "action_log": [],
        }

    def _finish(self, result: dict) -> None:
        result["finished_at"] = datetime.now(timezone.utc).isoformat()
        if self.logger is not None:
            result["action_log"] = self.logger.entries
            self.logger.info("session", "log finished")

    # -- full scan ---------------------------------------------------------------------------
    def scan(self, options: ScanOptions | None = None) -> dict:
        """Full OBD-II scan. Returns the (not yet enriched) result dict; raises OperationCancelled on cancel."""
        options = options or ScanOptions()
        profile = options.vehicle_profile or get_vehicle_profile(None)
        atsp_cmd = PROTOCOL_MAP[options.protocol]
        self._phases = SCAN_PHASES
        result = self._new_result(options, profile, "full")
        try:
            self._enter_phase("probe")
            protocol_used, probe_response = self.try_ecu_probe(result, atsp_cmd)
            result["protocol_used"] = protocol_used
            probe_ok = not is_failed_obd_response(probe_response)
            if probe_ok:
                result["ecu_connected"] = True
            elif options.abort_if_no_ecu:
                result["error"] = NO_ECU_MESSAGE
                self._error("scan_incomplete", NO_ECU_MESSAGE)
                return result

            self._enter_phase("mode01_discovery")
            supported_mode01 = self.discover_mode01_pids(result, skip_first=probe_ok)
            self._enter_phase("mode01_query")
            self.query_mode01_pids(result, supported_mode01)
            self._enter_phase("mode09")
            supported_mode09 = self.discover_mode09_pids(result)
            self.query_mode09_commands(result, supported_mode09)
            self._enter_phase("dtc")
            self.query_dtc_commands(result)
            self._enter_phase("freeze_frame")
            self.query_mode02_freeze_frame(result)
            self._enter_phase("mode06")
            self.query_mode06_tests(result)

            result["supported_pids_mode01"] = [normalize_pid_hex(p) for p in supported_mode01]
            result["supported_pids_mode09"] = [normalize_pid_hex(p) for p in supported_mode09]
            result["success"] = result["ecu_connected"]
            if not result["success"]:
                result["error"] = NO_ECU_MESSAGE
                self._error("scan_incomplete", NO_ECU_MESSAGE)
            else:
                self._info("scan_ok", "OBD data received")
            return result
        finally:
            self._finish(result)

    # -- live monitor ------------------------------------------------------------------------
    def live(self, options: ScanOptions | None = None, *, jsonl_path: Path | None = None,
             on_sample: Callable[[dict[str, Any]], None] | None = None) -> dict:
        """Poll dynamic Mode 01 PIDs until the cancel token is set (or Ctrl+C in the CLI)."""
        options = options or ScanOptions(vehicle_state="engine_running")
        profile = options.vehicle_profile or get_vehicle_profile(None)
        atsp_cmd = PROTOCOL_MAP[options.protocol]
        interval = max(0.2, options.interval)
        wanted = [normalize_pid_hex(p) for p in (options.live_pids or list(profile.live_pids))]
        self._phases = LIVE_PHASES
        result = self._new_result(options, profile, "live")
        result["context"]["note"] = options.note or "live monitor until stopped"
        result["metrics"] = {}
        result["live"] = {"interval_s": interval, "pids_wanted": wanted, "pids_polled": [], "samples": 0,
                          "jsonl": str(jsonl_path) if jsonl_path else None}
        try:
            self._enter_phase("probe")
            protocol_used, probe_response = self.try_ecu_probe(result, atsp_cmd)
            result["protocol_used"] = protocol_used
            if is_failed_obd_response(probe_response):
                result["error"] = NO_ECU_MESSAGE
                return result
            result["ecu_connected"] = True

            self._enter_phase("discovery")
            supported = self.discover_mode01_pids(result, skip_first=True)
            result["supported_pids_mode01"] = [normalize_pid_hex(p) for p in supported]
            supported_set = set(result["supported_pids_mode01"])
            poll_pids = [p for p in wanted if p in supported_set]
            fast_pids = [p for p in poll_pids if p not in SLOW_LIVE_PIDS]
            slow_list = [p for p in poll_pids if p in SLOW_LIVE_PIDS]
            result["live"]["pids_polled"] = poll_pids
            if not fast_pids:
                result["error"] = "None of the requested live PIDs is supported by the vehicle."
                return result

            self._next("0902 (VIN, once)")
            vin_resp = self.query_obd("0902", label="vin_once")
            result["commands"]["0902"] = vin_resp
            result["vin"] = decode_vin(vin_resp)

            self._enter_phase("live")
            self._msg(f"LIVE: polling {len(poll_pids)} PIDs every {interval:g}s ({', '.join('01' + p for p in poll_pids)})")
            t0 = time.monotonic()
            n = 0
            fh = None
            if jsonl_path is not None:
                jsonl_path.parent.mkdir(parents=True, exist_ok=True)
                fh = jsonl_path.open("w", encoding="utf-8")
            try:
                while not (self.cancel and self.cancel.is_cancelled):
                    n += 1
                    cycle_cmds = list(fast_pids)
                    if slow_list and (n == 1 or n % 10 == 0):
                        cycle_cmds.extend(slow_list)
                    cycle_raw: dict[str, str] = {}
                    metrics: dict[str, Any] = {}
                    t_cycle = time.perf_counter()
                    for pid in cycle_cmds:
                        cmd = f"01{pid}"
                        response = self.query_obd(cmd, label=f"live_{pid}", quiet=True)
                        cycle_raw[cmd] = response
                        result["commands"][cmd] = response
                        for ecu_id, values in decode_command(cmd, response).items():
                            if ecu_id == "vehicle":
                                continue
                            bucket = metrics.setdefault(ecu_id, {})
                            for k, v in values.items():
                                if k != "dtc":
                                    bucket[k] = v
                    cycle_ms = int((time.perf_counter() - t_cycle) * 1000)
                    engine = metrics.get("7E8") or next(iter(metrics.values()), {})
                    sample = {
                        "n": n,
                        "t": datetime.now(timezone.utc).isoformat(),
                        "elapsed_s": round(time.monotonic() - t0, 3),
                        "cycle_ms": cycle_ms,
                        "metrics": engine,
                        "by_ecu": metrics,
                        "commands": cycle_raw,
                    }
                    if fh is not None:
                        fh.write(json.dumps(sample, ensure_ascii=False) + "\n")
                        fh.flush()
                    result["live"]["samples"] = n
                    result["metrics"] = metrics
                    if on_sample is not None:
                        on_sample(sample)
                    spent = time.perf_counter() - t_cycle
                    remaining = interval - spent
                    if remaining > 0:  # simple pacing, no catch-up backlog (as in the original)
                        if self.cancel is not None:
                            self.cancel.wait(remaining)
                        else:
                            time.sleep(remaining)
            except KeyboardInterrupt:  # CLI Ctrl+C (the original's only way to stop)
                pass
            finally:
                if fh is not None:
                    fh.close()
            self._info("live_stop", f"samples={result['live']['samples']}")
            return result
        finally:
            self._finish(result)
            if result["ecu_connected"] and result.get("live", {}).get("samples", 0) > 0:
                result["success"] = True


def finalize(result: dict) -> dict:
    """Add schema fields, per-ECU metrics, DTC list and summary (identical to the original ``enrich_scan_result``)."""
    return enrich_scan_result(result)
