"""The single adapter connection of the engine: open (handshake + ECU probe), status, close."""

from __future__ import annotations

import itertools
import threading
from typing import Any
from urllib.parse import quote

from ..comm import create
from ..core.cancel import CancelToken
from ..core.context import ConnectionInfo
from ..core.errors import WwdiagError
from ..diagnostics import ObdScanner
from ..logs import ActionLogger
from ..protocols.elm327 import PROTOCOL_MAP, ElmSession, is_failed_obd_response

LOOPBACK = {"127.0.0.1", "localhost", "::1"}


def target_url(params: dict[str, Any]) -> str:
    if params.get("url"):
        return str(params["url"])
    kind = params.get("kind")
    if kind == "tcp":
        host, port = params.get("host"), params.get("port")
        if not host or not port:
            raise WwdiagError("E_INVALID_PARAMS", what="A TCP connection needs 'host' and 'port'.")
        return f"tcp://{host}:{int(port)}"
    if kind == "serial":
        port = params.get("port")
        if not port:
            raise WwdiagError("E_INVALID_PARAMS", what="A serial connection needs 'port' (e.g. COM3 or /dev/rfcomm0).")
        return f"serial://{quote(str(port), safe='/:')}?baud={int(params.get('baud', 38400))}"
    raise WwdiagError("E_INVALID_PARAMS", what="Give either 'url' or 'kind' (tcp|serial) with its parameters.")


class Connection:
    def __init__(self, info: ConnectionInfo, session: ElmSession, url: str) -> None:
        self.info = info
        self.session = session
        self.url = url


class ConnectionManager:
    def __init__(self, log: Any, emulator: Any, emit: Any) -> None:
        self._log = log
        self._emulator = emulator
        self._emit = emit
        self._conn: Connection | None = None
        self._lock = threading.Lock()
        self._ids = itertools.count(1)

    # ------------------------------------------------------------------ queries
    def current(self) -> Connection:
        with self._lock:
            if self._conn is None or not self._conn.session.transport.is_open:
                raise WwdiagError("E_NOT_CONNECTED", what="There is no open adapter connection.")
            return self._conn

    def status(self) -> dict[str, Any]:
        with self._lock:
            conn = self._conn
        if conn is None:
            return {"connected": False}
        return {"connected": conn.session.transport.is_open, **conn.info.to_dict()}

    # ------------------------------------------------------------------ open / close
    def open(self, params: dict[str, Any], cancel: CancelToken, progress: Any = None) -> dict[str, Any]:
        url = target_url(params)
        protocol = str(params.get("protocol", "auto"))
        if protocol not in PROTOCOL_MAP:
            raise WwdiagError("E_INVALID_PARAMS", what=f"Unknown protocol '{protocol}'.", reason=f"Use one of: {', '.join(sorted(PROTOCOL_MAP))}.")
        self.close()
        transport = create(url)
        timeouts = params.get("timeouts") or {}
        session = ElmSession(transport, **{k: float(v) for k, v in timeouts.items()
                                           if k in ("at_timeout", "obd_timeout", "obd_fast_timeout", "obd_retry_timeout", "wait_scale")})
        session.cancel = cancel
        logger = ActionLogger(None, parent=self._log, announce=False)
        session.logger = logger
        note = (lambda text: progress({"phase": "connect", "message": text, "step": 0, "phase_index": 1, "phase_count": 2})) if progress else (lambda t: None)
        try:
            note(f"Opening {transport.description}")
            session.open()
            logger.info("connect_tcp" if url.startswith("tcp") else "connect_serial", transport.description)
            note("Adapter handshake (ATZ)")
            reply = session.handshake()
            logger.info("connect_ok", f"{transport.description}: {reply.splitlines()[-1] if reply else ''}")
            info = ConnectionInfo(connection_id=f"c{next(self._ids)}", kind=transport.scheme, target=url,
                                  adapter_reply=reply, simulator=self._is_simulator(url))
            if params.get("probe_ecu", True):
                note("Probing the vehicle (protocol auto-detection)")
                scanner = ObdScanner(session, logger=logger, cancel=cancel,
                                     progress=(lambda e: progress({**e, "phase": "probe", "phase_index": 2, "phase_count": 2})) if progress else None)
                result = {"commands": {}}
                info.protocol_used, response = scanner.try_ecu_probe(result, PROTOCOL_MAP[protocol])
                info.ecu_connected = not is_failed_obd_response(response)
                if not info.ecu_connected:
                    info.warnings.append("The adapter is connected but no ECU answered. Switch the ignition ON and retry; "
                                         "an alarm may be blocking the OBD-II port.")
        except BaseException:
            session.close()
            raise
        finally:
            session.cancel = None
        with self._lock:
            self._conn = Connection(info, session, url)
        self._emit({"type": "connection.changed", **self.status()})
        return info.to_dict()

    def _is_simulator(self, url: str) -> bool:
        if not url.startswith("tcp://"):
            return False
        host_port = url[len("tcp://"):]
        host, _, port = host_port.rpartition(":")
        return host in LOOPBACK and self._emulator is not None and str(self._emulator.port or "") == port

    def close(self) -> dict[str, Any]:
        with self._lock:
            conn, self._conn = self._conn, None
        if conn is not None:
            conn.session.close()
            self._log.info("connection_closed", conn.session.description)
            self._emit({"type": "connection.changed", "connected": False})
        return {"connected": False}

    def note_transport_failure(self, error: WwdiagError) -> None:
        """Called when an operation failed because the adapter link died: drop the dead connection."""
        if error.code in ("E_TRANSPORT_CLOSED", "E_TRANSPORT_IO", "E_TRANSPORT_TIMEOUT") and self._conn is not None:
            if not self._conn.session.transport.is_open:
                self.close()
