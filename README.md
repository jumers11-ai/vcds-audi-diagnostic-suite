# WWDIAG

**Vehicle diagnostics platform — work in progress.** A tested Python diagnostic engine and a Windows desktop app (C# / WPF) that is **not finished**. Today WWDIAG reads OBD-II data through ELM327 adapters (Wi-Fi/TCP or a COM port), can run against a bundled simulator without a car, and ships Volkswagen-group reference data (fault-code texts, a UDS CAN-ID table).

It is **not** a VCDS replacement and is not affiliated with Ross-Tech (VCDS is their trademark). Read [Status](#status) before relying on anything here.

## Status

| Area | State |
| --- | --- |
| Engine — OBD-II scan (Modes 01/02/03/06/07/09/0A), live monitor with JSONL recording, VIN and vehicle identification, trouble-code read, trouble-code clear (Mode 04), session files, simulator, JSON-RPC worker | **Implemented.** 205 tests pass, 9 skip with a stated reason. Verified against the bundled emulator only — **never against a real adapter or vehicle.** |
| Desktop app (WPF, MVVM) | **In progress.** `WWDIAG.Core`, `WWDIAG.Infrastructure`, `WWDIAG.Application` are written but were **never compiled** (no .NET SDK was available where they were authored); only static checks were run. The design foundation (`desktop/WWDIAG.App/Themes`) exists; the app project, views and dialogs do not. |
| UDS client, KWP1281 from a PC, Ross-Tech Hex-V2 cable, coding / adaptation / PR-code / SVM tools, CSV export, DBC signal decoding | **Not implemented.** Some have reference code or data in the repository (see `capabilities.json`); none is usable from WWDIAG yet. |

The simulator's sample data is a Toyota hybrid (`car`) and a Yamaha UDS demo (`mt05`). It is not VAG data — the engine flags every simulated session (`simulator: true` in the result and a `[SIMULATOR]` note in the session file) so that a UI can show it.

## Where this repository comes from

It started as *vcds-audi-diagnostic-suite*: a bundle of third-party fragments (an OBD scanner, an ELM327 emulator, a partial python-udsoncan copy, an Arduino KWP1281 library, can-utils, opendbc files, a CAN-ID table) with a promotional README that promised much more than the code did. WWDIAG is a full audit of that repository plus a modular rebuild that **moves, wraps or selectively refactors** the existing code instead of rewriting it. Nothing that provided functionality was deleted; superseded or unsafe pieces are kept under `legacy/` with the reason.

* The audit — what really worked, what did not, with evidence: [`docs/wwdiag/00-repository-audit.md`](docs/wwdiag/00-repository-audit.md)
* The design: [`docs/wwdiag/02-architecture.md`](docs/wwdiag/02-architecture.md)
* Machine-readable functionality map (drives the UI's sidebar and roadmap): [`docs/wwdiag/capabilities.json`](docs/wwdiag/capabilities.json)

## Quick start (engine)

Requires Python 3.10+. Tested on Linux; Windows is expected to work (pyserial COM ports) but has not been tested.

```bash
pip install -e "engine[emulator]"        # pyserial (+ pyyaml for the simulator)

# no car needed: start the bundled ELM327 simulator, then scan it
wwdiag emulator --scenario car --port 35000
wwdiag scan --host 127.0.0.1 --port 35000 --vehicle generic_obd2 --label demo --state ignition_on

# a real Wi-Fi ELM327 adapter (ignition ON, VPN off); default addresses are tried automatically
wwdiag scan --host 192.168.0.10 --port 35000 --vehicle generic_obd2

wwdiag scan --live --pids 0C,0D,05 --interval 1     # live monitor, stop with Ctrl+C
wwdiag sessions list
wwdiag sessions compare <session_id_a> <session_id_b>
wwdiag serve                                        # JSON-RPC worker used by the desktop app
pytest                                              # from the repository root
```

`wwdiag scan` and `wwdiag sessions` keep the flags, output files and (Russian) messages of the original `obd_scan.py` / `obd-sessions.py`. `tools/obd-scan.sh` is the original interactive macOS wrapper with its path fixed.

## Safety

Every operation is classified **read**, **write** or **dangerous** (`engine/wwdiag/core/safety.py`; unknown requests count as dangerous). The engine — not just the UI — refuses write operations without a single-use, expiring confirmation token bound to the operation and the current connection, and records each step in `~/WWDIAG/audit.jsonl`. The only write operation exposed today is *clear trouble codes* (Mode 04); it erases freeze-frame data and resets readiness monitors, and it never runs automatically. Coding, adaptation, security access, actuator tests and programming are **not exposed at all**.

The engine reports errors as *what failed, on which interface, why, what to do*; technical detail goes to the diagnostic log, never a stack trace. (The desktop layer that turns these into on-screen messages is written but not compiled — see Status.)

## Data and privacy

Session files (`.json`, `.txt`, `.log`, `.done`, `index.jsonl`, `.live.jsonl`) contain **VINs and trouble-code history**. The engine writes them to `~/WWDIAG/obd-dumps` (override with `WWDIAG_HOME`); the command-line tools default to `<repo>/obd-dumps`, which is git-ignored. Do not share them casually.

Reference data shipped in the repository: 539 Audi and 191 Volkswagen P1xxx texts, 38 generic texts, 4 825 KWP1281 fault texts and 4 571 VAG OBD-style texts (read from the original Arduino headers), 90 UDS request/response CAN-ID rows (`docs/vag_uds_can_ids.md`), and a VW PQ CAN database (`data/can/vw_pq.dbc`, data only).

## Repository layout

```
engine/            Python engine (package wwdiag): core, comm, protocols, diagnostics, data, files, logs,
                   emulator, rpc, cli — plus vendor/elm (the ELM327 emulator, run as a separate process)
desktop/           C# / .NET 8: WWDIAG.Core, .Infrastructure, .Application (+ WWDIAG.App/Themes)
mobile/            Android client (Kotlin + Jetpack Compose), talks to the adapter directly — see mobile/README.md
data/              DTC tables, CAN database, icons
native/            firmware / C sources kept as reference: kwp1281, can-utils ISO-TP tools, Qt ELM core
reference/         opendbc safety headers (openpilot, not diagnostics)
legacy/            superseded or unsafe code kept for reference — see legacy/README.md
tests/             engine (pytest) and legacy (the two original tests); no C# tests yet
tools/             obd-scan.sh, check_csharp.py
docs/wwdiag/       audit, architecture, capability registry
```

## Desktop app

Target: .NET 8, WPF, MVVM. The UI contains no protocol code — it talks to the engine only through `IEngineApi` (JSON-RPC over stdio). `WWDIAG.sln` builds the three library projects (`dotnet build WWDIAG.sln`); because they have never been compiled, expect to fix small errors. `tools/check_csharp.py` (needs `pip install tree-sitter tree-sitter-c-sharp`) runs the static checks that were possible without an SDK. The WPF app itself still has to be written.

## Licences

The repository has no licence for WWDIAG's own new code yet — that choice belongs to the owner. Bundled components keep their own licences, which do not all combine (GPL-3.0, CC-BY-NC-SA-4.0 — *non-commercial*, Apache-2.0, MIT, BSD-3/GPL-2, and some parts with none stated). Each is kept in its own directory, and the emulator runs as a separate process. See [`THIRD_PARTY_NOTICES.md`](THIRD_PARTY_NOTICES.md).

## Security notes

The original repository contained `404.html`, an obfuscated script that redirected visitors to an unrelated host (`finalcut-pro.com`) or executed remote code. It has been removed (details in the audit, finding S1) — if the original site was ever published with GitHub Pages, treat it as compromised. The "Download" link of the old README pointed to a different GitHub organisation and was removed; do not use it. The old README screenshots were invented mock-ups and are kept only in `legacy/marketing/`.

## Roadmap

Nothing below exists yet. Order is not a promise.

1. Finish the WPF app (project, views, dialogs), compile it, add xUnit tests.
2. Verify the engine on real ELM327 adapters and vehicles; add VAG vehicle profiles from real data.
3. UDS via the PyPI `udsoncan` package (including UDS over ELM327 headers), then KWP1281 from a PC.
4. CSV export, DBC signal decoding, Mode 02/06 decoding, Mode 22 done properly.
5. Coding tools (long-coding compare, PR codes) — write operations behind the same confirmation gate.
