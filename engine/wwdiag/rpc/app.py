"""The engine application: services + the RPC method table.

Every method returns plain JSON-serialisable data or raises :class:`~wwdiag.core.WwdiagError`.
Long operations return ``{"op_id", "kind"}`` immediately and finish through an ``operation.finished`` event.
WRITE/DANGEROUS operations are refused without a valid confirmation token (see :class:`SafetyGate`).
"""

from __future__ import annotations

import json
import platform
import sys
from datetime import datetime
from pathlib import Path
from typing import Any, Callable

from .. import PROTOCOL_VERSION, __version__
from ..comm import DEFAULT_HOSTS, DEFAULT_PORTS, create, list_serial_ports
from ..core.errors import WwdiagError
from ..core.events import EventBus
from ..core.safety import AuditLog, OperationSafety, SafetyGate
from ..data import (NEUTRAL_VEHICLE_ID, VEHICLE_PROFILES, DtcDictionary, EcuAddressBook, get_vehicle_profile)
from ..data import paths
from ..diagnostics import (CLEAR_SAFETY, CLEAR_WARNINGS, ObdScanner, ScanOptions, clear_dtcs, finalize,
                           identify_vehicle, parse_live_pids_arg, read_dtcs)
from ..emulator.service import EmulatorService
from ..files.sessions import SessionStore, compare_sessions, read_live_samples
from ..logs import ActionLogger, DiagnosticLog
from ..protocols.elm327 import ElmSession, PROTOCOL_MAP
from .connection import ConnectionManager
from .operations import Operation, OperationManager

Handler = Callable[[dict[str, Any]], dict[str, Any]]


def _require(params: dict[str, Any], key: str, kind: type = str) -> Any:
    value = params.get(key)
    if value is None or (kind is str and not str(value).strip()):
        raise WwdiagError("E_INVALID_PARAMS", what=f"The parameter '{key}' is required.")
    try:
        return kind(value)
    except (TypeError, ValueError) as exc:
        raise WwdiagError("E_INVALID_PARAMS", what=f"The parameter '{key}' has an invalid value.", details=str(exc)) from exc


class EngineApp:
    def __init__(self, home: Path | None = None, emit: Callable[[dict[str, Any]], None] | None = None) -> None:
        self.home = Path(home) if home else paths.user_home()
        self.events = EventBus()
        self._emit = emit or self.events.publish
        self.log = DiagnosticLog()
        try:
            self.log.attach_jsonl(self.home / "logs" / "engine.log.jsonl")
        except OSError:
            pass  # a read-only home must not stop the engine
        self.log.add_sink(lambda entry: self._emit({"type": "log", **entry}))
        self.audit = AuditLog(self.home / "audit.jsonl")
        self.gate = SafetyGate(audit=self.audit)
        self.store = SessionStore(paths.dumps_root(None) if not self.home else self.home / "obd-dumps")
        self.dictionary = DtcDictionary()
        self.address_book = EcuAddressBook()
        self.emulator = EmulatorService(log=self.log, workdir=self.home / "emulator")
        self.connections = ConnectionManager(self.log, self.emulator, self._emit)
        self.ops = OperationManager(self._emit, self.log, on_error=lambda op, err: self.connections.note_transport_failure(err))
        self.methods: dict[str, Handler] = {
            "system.hello": self.m_hello, "system.capabilities": self.m_capabilities,
            "adapters.serial_ports": self.m_serial_ports, "adapters.defaults": self.m_adapter_defaults, "adapters.probe": self.m_probe,
            "emulator.scenarios": self.m_emu_scenarios, "emulator.start": self.m_emu_start, "emulator.stop": self.m_emu_stop,
            "emulator.status": self.m_emu_status,
            "connection.open": self.m_conn_open, "connection.close": self.m_conn_close, "connection.status": self.m_conn_status,
            "obd.identify": self.m_identify, "obd.scan.start": self.m_scan, "obd.live.start": self.m_live,
            "obd.dtc.read": self.m_dtc_read, "obd.dtc.clear": self.m_dtc_clear,
            "safety.request": self.m_safety_request,
            "operation.cancel": self.m_op_cancel, "operation.get": self.m_op_get, "operation.list": self.m_op_list,
            "sessions.list": self.m_sessions_list, "sessions.get": self.m_sessions_get, "sessions.compare": self.m_sessions_compare,
            "sessions.backfill": self.m_sessions_backfill, "sessions.live_samples": self.m_sessions_live,
            "data.dtc.lookup": self.m_dtc_lookup, "data.dtc.kwp": self.m_dtc_kwp, "data.dtc.search": self.m_dtc_search,
            "data.dtc.stats": self.m_dtc_stats, "data.ecus": self.m_ecus, "data.profiles": self.m_profiles,
            "logs.tail": self.m_logs_tail,
        }

    # ------------------------------------------------------------------ lifecycle
    def shutdown(self) -> None:
        self.ops.cancel_all()
        self.connections.close()
        self.emulator.stop()

    # ------------------------------------------------------------------ system
    def m_hello(self, p: dict) -> dict:
        return {"name": "wwdiag-engine", "version": __version__, "protocol_version": PROTOCOL_VERSION,
                "python": sys.version.split()[0], "platform": platform.platform(), "home": str(self.home),
                "sessions_dir": str(self.store.root), "methods": sorted(self.methods)}

    def m_capabilities(self, p: dict) -> dict:
        path = paths.repo_root() / "docs" / "wwdiag" / "capabilities.json"
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            raise WwdiagError("E_DATA_UNAVAILABLE", what="The capability registry could not be read.", details=f"{path}: {exc}") from exc

    # ------------------------------------------------------------------ adapters
    def m_serial_ports(self, p: dict) -> dict:
        return {"ports": list_serial_ports()}

    def m_adapter_defaults(self, p: dict) -> dict:
        return {"hosts": list(DEFAULT_HOSTS), "ports": list(DEFAULT_PORTS), "baud": 38400, "protocols": sorted(PROTOCOL_MAP)}

    def m_probe(self, p: dict) -> dict:
        from .connection import target_url
        transport = create(target_url(p))
        session = ElmSession(transport, at_timeout=float(p.get("timeout", 3.0)))
        try:
            session.open()
            reply = session.handshake()
        finally:
            session.close()
        return {"reachable": True, "target": transport.description, "reply": reply}

    # ------------------------------------------------------------------ emulator
    def m_emu_scenarios(self, p: dict) -> dict:
        return {"scenarios": [s for s in self.emulator.scenarios() if s != "AT"]}

    def m_emu_start(self, p: dict) -> dict:
        status = self.emulator.start(str(p.get("scenario", "car")), int(p.get("port", 0)))
        self._emit({"type": "emulator.changed", **self.emulator.status()})
        return status

    def m_emu_stop(self, p: dict) -> dict:
        if self.connections.status().get("simulator"):
            self.ops.cancel_all()
            self.connections.close()
        status = self.emulator.stop()
        self._emit({"type": "emulator.changed", **status})
        return status

    def m_emu_status(self, p: dict) -> dict:
        return self.emulator.status()

    # ------------------------------------------------------------------ connection
    def m_conn_open(self, p: dict) -> dict:
        self.ops.cancel_all()
        return self.ops.start("connection.open", OperationSafety.READ, lambda op: self.connections.open(p, op.token, op.progress))

    def m_conn_close(self, p: dict) -> dict:
        self.ops.cancel_all()
        return self.connections.close()

    def m_conn_status(self, p: dict) -> dict:
        return self.connections.status()

    # ------------------------------------------------------------------ operations (READ)
    def _scanner(self, conn: Any, op: Operation) -> ObdScanner:
        logger = ActionLogger(None, parent=self.log, announce=False)
        return ObdScanner(conn.session, logger=logger, cancel=op.token, progress=op.progress)

    def _release(self, conn: Any) -> None:
        conn.session.cancel = None

    def m_identify(self, p: dict) -> dict:
        conn = self.connections.current()

        def run(op: Operation) -> dict:
            try:
                scanner = self._scanner(conn, op)
                if not conn.session.obd_ready:
                    scanner.try_ecu_probe({"commands": {}}, PROTOCOL_MAP["auto"])
                out = identify_vehicle(scanner)
                out["simulator"] = conn.info.simulator
                return out
            finally:
                self._release(conn)

        return self.ops.start("obd.identify", OperationSafety.READ, run)

    def _prepare_output(self, profile: Any) -> tuple[Path, str]:
        stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
        directory = profile.dumps_dir(self.store.root)
        directory.mkdir(parents=True, exist_ok=True)
        return directory / f"obd-{stamp}", stamp

    def _options(self, p: dict, conn: Any, profile: Any) -> ScanOptions:
        protocol = str(p.get("protocol", "auto"))
        if protocol not in PROTOCOL_MAP:
            raise WwdiagError("E_INVALID_PARAMS", what=f"Unknown protocol '{protocol}'.")
        adapter: dict[str, Any] = {"kind": conn.info.kind, "target": conn.url, "simulator": conn.info.simulator}
        if conn.url.startswith("tcp://"):
            host, _, port = conn.url[len("tcp://"):].rpartition(":")
            adapter.update(host=host, port=int(port))
        note = str(p.get("note", ""))
        if conn.info.simulator:
            note = (note + " [SIMULATOR]").strip()
        return ScanOptions(label=str(p.get("label", "unspecified")), vehicle_state=str(p.get("state", "unknown")), note=note,
                           protocol=protocol, vehicle_profile=profile, abort_if_no_ecu=True, adapter=adapter,
                           hosts_tried=(adapter.get("host"),) if adapter.get("host") else (), ports_tried=(adapter["port"],) if "port" in adapter else ())

    def _profile(self, p: dict) -> Any:
        vehicle = str(p.get("vehicle") or NEUTRAL_VEHICLE_ID)
        if vehicle not in VEHICLE_PROFILES:
            raise WwdiagError("E_INVALID_PARAMS", what=f"Unknown vehicle profile '{vehicle}'.", reason=f"Known: {', '.join(VEHICLE_PROFILES)}.")
        return get_vehicle_profile(vehicle)

    def _summarise(self, result: dict, files: dict[str, str], simulator: bool) -> dict:
        out = {
            "session_id": result["session_id"], "success": bool(result.get("success")), "ecu_connected": bool(result.get("ecu_connected")),
            "protocol_used": result.get("protocol_used"), "vin": result.get("vin"), "vehicle_info": result.get("vehicle_info", {}),
            "dtc_all": result.get("dtc_all", []), "summary": result.get("summary", {}), "error": result.get("error"),
            "supported_pids_mode01": len(result.get("supported_pids_mode01") or []), "commands": len(result.get("commands") or {}),
            "files": files, "simulator": simulator,
        }
        if not out["success"] and result.get("error"):
            out["problem"] = WwdiagError("E_ECU_NO_RESPONSE", what="The operation finished without vehicle data.",
                                         reason=str(result["error"])).to_dict()
        return out

    def m_scan(self, p: dict) -> dict:
        conn = self.connections.current()
        profile = self._profile(p)

        def run(op: Operation) -> dict:
            output, stamp = self._prepare_output(profile)
            logger = ActionLogger(output.with_suffix(".log"), parent=self.log)
            scanner = ObdScanner(conn.session, logger=logger, cancel=op.token, progress=op.progress)
            try:
                options = self._options(p, conn, profile)
                options.session_id = stamp
                result = finalize(scanner.scan(options))
                json_path, txt_path, log_path = self.store.write_outputs(result, output, logger=logger)
                files = {"json": str(json_path), "txt": str(txt_path), "log": str(log_path), "done": str(output.with_suffix(".done"))}
                return self._summarise(result, files, conn.info.simulator)
            finally:
                self._release(conn)

        return self.ops.start("obd.scan", OperationSafety.READ, run)

    def m_live(self, p: dict) -> dict:
        conn = self.connections.current()
        profile = self._profile(p)
        pids = p.get("pids")
        pid_list = parse_live_pids_arg(",".join(pids) if isinstance(pids, list) else str(pids or ""), profile.live_pids)

        def run(op: Operation) -> dict:
            output, stamp = self._prepare_output(profile)
            logger = ActionLogger(output.with_suffix(".log"), parent=self.log)
            scanner = ObdScanner(conn.session, logger=logger, cancel=op.token, progress=op.progress)
            options = self._options({**p, "state": p.get("state", "engine_running"), "label": p.get("label", "live")}, conn, profile)
            options.session_id = stamp
            options.interval = float(p.get("interval", 1.0))
            options.live_pids = pid_list
            jsonl = output.with_suffix(".live.jsonl")
            try:
                result = finalize(scanner.live(options, jsonl_path=jsonl, on_sample=op.sample))
                json_path, txt_path, log_path = self.store.write_outputs(result, output, logger=logger)
                files = {"json": str(json_path), "txt": str(txt_path), "log": str(log_path), "done": str(output.with_suffix(".done")),
                         "live_jsonl": str(jsonl)}
                out = self._summarise(result, files, conn.info.simulator)
                out["samples"] = (result.get("live") or {}).get("samples", 0)
                return out
            finally:
                self._release(conn)

        return self.ops.start("obd.live", OperationSafety.READ, run)

    def m_dtc_read(self, p: dict) -> dict:
        conn = self.connections.current()

        def run(op: Operation) -> dict:
            try:
                scanner = self._scanner(conn, op)
                if not conn.session.obd_ready:
                    scanner.try_ecu_probe({"commands": {}}, PROTOCOL_MAP["auto"])
                out = read_dtcs(scanner, self.dictionary, brands=p.get("brands"))
                out["simulator"] = conn.info.simulator
                return out
            finally:
                self._release(conn)

        return self.ops.start("obd.dtc.read", OperationSafety.READ, run)

    # ------------------------------------------------------------------ WRITE (confirmation-gated)
    def m_safety_request(self, p: dict) -> dict:
        operation = _require(p, "operation")
        if operation == "obd.dtc.clear":
            conn = self.connections.current()
            where = conn.session.description + (" — SIMULATOR" if conn.info.simulator else "")
            confirmation = self.gate.request(operation, {"connection_id": conn.info.connection_id}, safety=CLEAR_SAFETY,
                                             summary=f"Clear diagnostic trouble codes (OBD-II Mode 04) via {where}",
                                             warnings=CLEAR_WARNINGS)
            return confirmation.to_dict()
        raise WwdiagError("E_INVALID_PARAMS", what=f"'{operation}' has no confirmation flow.",
                          reason="Only operations that change vehicle data need one; read operations run directly.")

    def m_dtc_clear(self, p: dict) -> dict:
        conn = self.connections.current()
        params = {"connection_id": conn.info.connection_id}
        self.gate.consume(p.get("confirmation_token"), "obd.dtc.clear", params)  # raises E_CONFIRMATION_*

        def run(op: Operation) -> dict:
            try:
                scanner = self._scanner(conn, op)
                out = clear_dtcs(scanner)
                out["simulator"] = conn.info.simulator
                self.audit.record("obd.dtc.clear", CLEAR_SAFETY, params, "cleared" if out["cleared"] else "not_cleared",
                                  f"ecus={out['ecus']} refused={out['refused']}")
                return out
            except BaseException as exc:
                self.audit.record("obd.dtc.clear", CLEAR_SAFETY, params, "failed", f"{type(exc).__name__}: {exc}")
                raise
            finally:
                self._release(conn)

        return self.ops.start("obd.dtc.clear", CLEAR_SAFETY, run)

    # ------------------------------------------------------------------ operations control
    def m_op_cancel(self, p: dict) -> dict:
        return {"cancelled": self.ops.cancel(_require(p, "op_id"))}

    def m_op_get(self, p: dict) -> dict:
        op = self.ops.get(_require(p, "op_id"))
        if op is None:
            raise WwdiagError("E_INVALID_PARAMS", what="Unknown operation id.")
        return op.to_dict()

    def m_op_list(self, p: dict) -> dict:
        return {"active": [o.to_dict() for o in self.ops.active()]}

    # ------------------------------------------------------------------ sessions
    def m_sessions_list(self, p: dict) -> dict:
        return {"sessions": self.store.summaries(vehicle_id=p.get("vehicle_id")), "directory": str(self.store.root)}

    def m_sessions_get(self, p: dict) -> dict:
        data = self.store.read(_require(p, "session_id"), vehicle_id=p.get("vehicle_id"))
        if not p.get("full"):
            data = {k: v for k, v in data.items() if k not in ("commands", "action_log")}
        return data

    def m_sessions_compare(self, p: dict) -> dict:
        return compare_sessions(self.store.read(_require(p, "left")), self.store.read(_require(p, "right")))

    def m_sessions_backfill(self, p: dict) -> dict:
        return {"added": self.store.backfill(rebuild=bool(p.get("rebuild")), vehicle_id=p.get("vehicle_id"))}

    def m_sessions_live(self, p: dict) -> dict:
        path = self.store.resolve_session(_require(p, "session_id"))
        if path is None:
            raise WwdiagError("E_SESSION_NOT_FOUND", what="No unique session matches.")
        jsonl = path.with_suffix(".live.jsonl")
        if not jsonl.exists():
            return {"samples": []}
        return {"samples": read_live_samples(jsonl, int(p.get("limit", 500)))}

    # ------------------------------------------------------------------ reference data
    def m_dtc_lookup(self, p: dict) -> dict:
        return {"code": _require(p, "code"), "texts": [t.to_dict() for t in self.dictionary.lookup(_require(p, "code"), p.get("brands"))]}

    def m_dtc_kwp(self, p: dict) -> dict:
        found = self.dictionary.lookup_kwp(_require(p, "code", int))
        return {"text": found.to_dict() if found else None}

    def m_dtc_search(self, p: dict) -> dict:
        hits = self.dictionary.search(_require(p, "query"), p.get("source"), int(p.get("limit", 100)))
        return {"results": [h.to_dict() for h in hits]}

    def m_dtc_stats(self, p: dict) -> dict:
        return {"sources": self.dictionary.stats()}

    def m_ecus(self, p: dict) -> dict:
        return {"ecus": [r.to_dict() for r in self.address_book.search(str(p.get("query", "")))]}

    def m_profiles(self, p: dict) -> dict:
        return {"default": NEUTRAL_VEHICLE_ID, "profiles": [
            {"id": v.id, "display_name": v.display_name, "make": v.make, "model": v.model, "year": v.year,
             "live_pids": list(v.live_pids), "expected_ecus": list(v.expected_ecus), "notes": list(v.preflight_notes)}
            for v in VEHICLE_PROFILES.values()]}

    def m_logs_tail(self, p: dict) -> dict:
        return {"entries": self.log.tail(int(p.get("n", 200)), int(p.get("min_seq", 0)))}
