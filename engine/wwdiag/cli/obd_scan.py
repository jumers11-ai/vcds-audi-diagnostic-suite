#!/usr/bin/env python3
"""Offline ELM327 Wi-Fi OBD scan (multi-vehicle) — command-line front end.

Same flags, messages and output files as the original ``obd/obd_scan.py``; the work is done by the
WWDIAG services (``ElmSession`` over ``TcpTransport``, ``ObdScanner``, ``SessionStore``).  Run it as
``python -m wwdiag scan …``.  Differences: ``--dumps`` (new, optional) and a default that is still the
repository's ``obd-dumps`` folder, and the scan keeps going without an ECU (``abort_if_no_ecu=False``)
exactly like the original.  The Wi-Fi preflight is macOS-only, as before.
"""

from __future__ import annotations

import argparse
import subprocess
import sys
from datetime import datetime
from pathlib import Path

from ..comm import DEFAULT_HOSTS, DEFAULT_PORTS, TcpTransport
from ..core.errors import WwdiagError
from ..data import paths
from ..data.vehicle_profiles import DEFAULT_VEHICLE_ID, get_vehicle_profile
from ..diagnostics import ObdScanner, ScanOptions, finalize, parse_live_pids_arg
from ..diagnostics.obd_scan import format_live_line
from ..files.sessions import SessionStore
from ..logs import ActionLogger
from ..protocols.elm327 import (DEFAULT_OBD_FAST_TIMEOUT, DEFAULT_OBD_RETRY_TIMEOUT, DEFAULT_OBD_TIMEOUT, PROTOCOL_MAP, ElmSession)
from ..protocols.obd2.decode import VEHICLE_STATES


# ---------------------------------------------------------------------------- macOS Wi-Fi preflight (unchanged)
def wifi_ssid() -> str | None:
    try:
        out = subprocess.check_output(["networksetup", "-getairportnetwork", "en0"], stderr=subprocess.STDOUT, text=True, timeout=5)
    except (subprocess.CalledProcessError, FileNotFoundError, subprocess.TimeoutExpired):
        return None
    if "not associated" in out.lower():
        return None
    if ":" in out:
        return out.split(":", 1)[1].strip()
    return out.strip() or None


def local_wifi_ip() -> str | None:
    try:
        out = subprocess.check_output(["ipconfig", "getifaddr", "en0"], text=True, timeout=5)
    except (subprocess.CalledProcessError, FileNotFoundError, subprocess.TimeoutExpired):
        return None
    return out.strip() or None


def route_interface(host: str) -> str | None:
    try:
        out = subprocess.check_output(["route", "-n", "get", host], stderr=subprocess.DEVNULL, text=True, timeout=5)
    except (subprocess.CalledProcessError, FileNotFoundError, subprocess.TimeoutExpired):
        return None
    for line in out.splitlines():
        if line.strip().startswith("interface:"):
            return line.split(":", 1)[1].strip()
    return None


def preflight(host: str, logger: ActionLogger) -> dict:
    warnings: list[str] = []
    ssid, ip, iface = wifi_ssid(), local_wifi_ip(), route_interface(host)
    logger.info("message", f"Wi-Fi SSID: {ssid or 'не подключён'}")
    logger.info("message", f"IP en0: {ip or 'нет'}")
    logger.info("message", f"Маршрут до {host}: {iface or 'неизвестно'}")
    logger.info("preflight", ssid=ssid, ip=ip, route_iface=iface, host=host)
    if ssid and "v-link" not in ssid.lower():
        warnings.append(f"SSID не похож на V-LINK: {ssid}")
    if ip and not ip.startswith("192.168."):
        warnings.append(f"IP не из сети сканера: {ip}")
    if iface and iface.startswith("utun"):
        warnings.append(f"Трафик до {host} идёт через VPN ({iface}). Отключите VPN/прокси (Surge, Clash и т.п.) перед съёмом.")
    for warning in warnings:
        logger.warn("preflight", warning)
    return {"wifi_ssid": ssid, "local_ip": ip, "warnings": warnings}


def connect_first_responding(hosts, ports, logger: ActionLogger, *, obd_timeout, obd_retry_timeout, obd_fast_timeout):
    """Try every host:port; return (ElmSession, adapter dict) for the first adapter that answers ATZ."""
    for host in hosts:
        for port in ports:
            logger.info("connect_try", f"{host}:{port}")
            session = ElmSession(TcpTransport(host, port), obd_timeout=obd_timeout, obd_retry_timeout=obd_retry_timeout,
                                 obd_fast_timeout=obd_fast_timeout)
            try:
                session.open()
                logger.info("connect_tcp", f"TCP OK {host}:{port}")
                session.logger = logger
                session.handshake()
                logger.info("connect_ok", f"{host}:{port}")
                return session, {"host": host, "port": port}
            except WwdiagError as exc:
                logger.error("connect_fail", f"{host}:{port}", error=exc.error.details or exc.error.reason)
                session.close()
    return None, None


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="wwdiag scan", description="Offline OBD scan via V-LINK Wi-Fi ELM327")
    parser.add_argument("--output", default="", help="Путь без расширения (создаст .json .txt .log .done). "
                        "По умолчанию: EXEED → obd-dumps/obd-…, Honda → obd-dumps/honda-civic-2013/obd-…")
    parser.add_argument("--host", action="append", default=[], help="IP адаптера (можно несколько раз)")
    parser.add_argument("--port", type=int, action="append", default=[], help="TCP порт (можно несколько раз)")
    parser.add_argument("--obd-timeout", type=float, default=DEFAULT_OBD_TIMEOUT,
                        help=f"Таймаут OBD-запросов в секундах (по умолчанию {DEFAULT_OBD_TIMEOUT:g})")
    parser.add_argument("--obd-retry-timeout", type=float, default=DEFAULT_OBD_RETRY_TIMEOUT,
                        help=f"Таймаут повтора при пустом ответе (по умолчанию {DEFAULT_OBD_RETRY_TIMEOUT:g})")
    parser.add_argument("--obd-fast-timeout", type=float, default=DEFAULT_OBD_FAST_TIMEOUT,
                        help=f"Таймаут после первого успешного OBD-ответа (по умолчанию {DEFAULT_OBD_FAST_TIMEOUT:g})")
    parser.add_argument("--vehicle", default=DEFAULT_VEHICLE_ID, metavar="PROFILE",
                        help="Профиль авто: exeed_vx (по умолчанию), honda_civic_2013, generic_obd2. "
                             "Влияет на каталог дампов, протокол по умолчанию и LIVE PID")
    parser.add_argument("--protocol", choices=sorted(PROTOCOL_MAP), default=None,
                        help="OBD протокол: auto=ATSP0, 6/7/3=CAN variants (по умолчанию — из профиля авто)")
    parser.add_argument("--label", default="unspecified", help="Метка сессии для сравнения (например baseline, before_trip)")
    parser.add_argument("--state", choices=VEHICLE_STATES, default="unknown", help="Состояние авто в момент съёма")
    parser.add_argument("--note", default="", help="Произвольный комментарий к сессии")
    parser.add_argument("--live", action="store_true", help="Непрерывный опрос динамических PID (поездка) до Ctrl+C")
    parser.add_argument("--interval", type=float, default=1.0, help="Интервал между циклами live-опроса, сек (по умолчанию 1)")
    parser.add_argument("--pids", default="", help="Список Mode01 PID для live через запятую (напр. 0C,0D,05). Пусто = набор по умолчанию")
    parser.add_argument("--dumps", default="", help="(WWDIAG) корневой каталог дампов; по умолчанию <repo>/obd-dumps")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        profile = get_vehicle_profile(args.vehicle)
    except ValueError as exc:
        print(exc, file=sys.stderr)
        return 2
    protocol = args.protocol or profile.default_protocol
    if protocol not in PROTOCOL_MAP:
        print(f"Неизвестный протокол: {protocol}", file=sys.stderr)
        return 2

    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    dumps_root = Path(args.dumps).expanduser() if args.dumps else paths.repo_root() / "obd-dumps"
    default_dir = profile.dumps_dir(dumps_root)
    default_dir.mkdir(parents=True, exist_ok=True)
    output = Path(args.output) if args.output else default_dir / f"obd-{stamp}"
    hosts = tuple(args.host) if args.host else DEFAULT_HOSTS
    ports = tuple(args.port) if args.port else DEFAULT_PORTS
    atsp_cmd = PROTOCOL_MAP[protocol]
    mode = "live" if args.live else "full"

    logger = ActionLogger(output.with_suffix(".log"), echo=sys.stdout)

    def say(text: str) -> None:
        logger.info("message", text)

    say("=== OBD scan (offline) ===")
    say(f"Авто: {profile.display_name} (профиль {profile.id})")
    for note_line in profile.preflight_notes:
        say(f"  • {note_line}")
    say("Зажигание: ON. VPN/прокси: выключить.")
    say(f"Сессия: label={args.label} state={args.state} mode={mode}")
    if args.note:
        say(f"Заметка: {args.note}")
    say(f"OBD таймаут: {args.obd_timeout:g}s (fast: {args.obd_fast_timeout:g}s, повтор: {args.obd_retry_timeout:g}s), "
        f"протокол: {atsp_cmd} (CAN первым), режим: {mode}")
    if args.live:
        say(f"LIVE interval={args.interval:g}s  stop=Ctrl+C")
    say(f"Результат: {output}.{{json,txt,log,done}}")
    logger.info("scan_start", f"hosts={hosts} ports={ports} obd_timeout={args.obd_timeout} obd_retry={args.obd_retry_timeout} "
                              f"protocol={atsp_cmd} scan_mode={mode} vehicle={profile.id}")
    say("")

    environment = preflight(hosts[0], logger)
    options = ScanOptions(label=args.label if not args.live or args.label != "unspecified" else "live",
                          vehicle_state=args.state if args.state != "unknown" or not args.live else "engine_running",
                          note=args.note, protocol=protocol, vehicle_profile=profile, abort_if_no_ecu=False,
                          interval=max(0.2, args.interval), live_pids=parse_live_pids_arg(args.pids, profile.live_pids) if args.pids.strip() else None,
                          environment=environment, hosts_tried=hosts, ports_tried=ports,
                          session_id=output.name[4:] if output.name.startswith("obd-") else None)

    session, adapter = connect_first_responding(hosts, ports, logger, obd_timeout=args.obd_timeout,
                                                obd_retry_timeout=args.obd_retry_timeout, obd_fast_timeout=args.obd_fast_timeout)
    if session is None:
        result = ObdScanner._new_result(options, profile, mode)
        result["error"] = "Не удалось получить ответ от адаптера ни на одном host:port"
        logger.error("scan_abort", result["error"])
        result["finished_at"] = datetime.now().astimezone().isoformat()
        result["action_log"] = logger.entries
    else:
        options.adapter = adapter
        scanner = ObdScanner(session, logger=logger,
                             progress=None)
        try:
            if args.live:
                jsonl = output.with_suffix(".live.jsonl")
                say(f"Сэмплы → {jsonl}")
                say("Остановка: Ctrl+C")

                def show(sample: dict) -> None:
                    print(format_live_line(sample["n"], sample["elapsed_s"], sample["metrics"], sample["cycle_ms"]), flush=True)

                result = scanner.live(options, jsonl_path=jsonl, on_sample=show)
                say(f"LIVE остановлен, сэмплов: {result['live']['samples']}")
            else:
                result = scanner.scan(options)
        finally:
            session.close()
            logger.info("session_close", "адаптер отключён")

    result = finalize(result)
    store = SessionStore(dumps_root)
    json_path, txt_path, log_path = store.write_outputs(result, output, logger=logger)

    say("")
    if result.get("success") or result.get("ecu_connected"):
        say(f"ГОТОВО (ECU ответил): {json_path}")
        say(f"Краткий отчёт: {txt_path}")
        say(f"Лог действий: {log_path}")
        if args.live and result.get("live", {}).get("jsonl"):
            say(f"LIVE сэмплы: {result['live']['jsonl']} ({result['live']['samples']} шт.)")
        say("Можно возвращаться в интернет и прислать .json, .txt или .log в чат.")
        return 0
    say(f"СБОЙ: {result.get('error')}")
    say(f"Лог действий: {log_path}")
    say(f"Отчёт: {txt_path}")
    say("Проверьте: Wi-Fi V-LINK, зажигание ON, VPN выкл, режим ТО на сигнализации.")
    return 2


if __name__ == "__main__":
    sys.exit(main())
