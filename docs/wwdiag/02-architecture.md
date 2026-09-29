# WWDIAG — Architecture proposal

Derived from the audit (`00-repository-audit.md`). Nothing here describes a feature that the repository does not contain; abstractions are allowed, fake behaviour is not.

## Implementation status of this branch

| Part | State |
| --- | --- |
| Engine (Python): `core`, `comm`, `protocols`, `diagnostics`, `data`, `files`, `logs`, `emulator`, `rpc`, `cli` | **Implemented and tested** — 205 tests pass, 9 skip with a stated reason (`tests/legacy/README.md`). Verified against the bundled emulator only; no real adapter or vehicle was available. |
| Desktop C#: `WWDIAG.Core`, `WWDIAG.Infrastructure`, `WWDIAG.Application` | **Written, never compiled** (no .NET SDK could be obtained where this was authored). `tools/check_csharp.py` reports no syntax, using, duplicate-type or reference problems. |
| Desktop WPF app `WWDIAG.App` | Only the design foundation exists (`Themes/`: tokens, control styles, icon set). **Not written:** project file, `App.xaml`, main window, views, code-behind, dialogs. |
| xUnit tests for the C# layers | **Not written.** |
| UDS, KWP1281 from a PC, Hex-V2, coding tools, CSV export | **Not implemented** (listed as FUTURE in `capabilities.json`). |

The sections below describe the target design; where they say "UI" they mean the WPF app that is still to be finished.

## 1. Design decisions and why

| # | Decision | Reason found in the audit |
| --- | --- | --- |
| D1 | **Engine in Python, UI in C#/WPF**, joined by JSON-RPC over stdio | All working logic (scanner, decoder, sessions, emulator) is Python (§4, §7). A full rewrite to C# would discard verified code and risk regressions; the brief asks for reuse/wrap/backend-worker first. |
| D2 | **The UI contains no protocol code** | Requirement; also the only way to test the same logic against the emulator without a car. |
| D3 | **Emulator runs as a separate process** | Its licence (CC-BY-NC-SA-4.0) must not be merged into other code; it calls `os._exit` in places; it configures global `logging`. |
| D4 | **Third-party code stays in its own directory** with a notice | GPL-3.0 / CC-BY-NC-SA-4.0 / Apache-2.0 / MIT / BSD are mixed (§2, S7). |
| D5 | **Safety is enforced in the engine**, not only in the UI | A UI bug must not be able to clear DTCs or write to an ECU. Confirmation tokens are single-use, expiring and bound to operation + parameters. |
| D6 | **Move first (`git mv`), refactor second, rewrite last** | Preserves history and the "nothing lost" rule; each rewrite is justified (§20 of the audit) and pinned by tests. |
| D7 | **The sidebar and home screen are generated from `capabilities.json`** | The UI may only present what the audit confirmed; `FUTURE` items appear on the Roadmap page, never as working screens. |
| D8 | **No mock data anywhere in the UI** | Requirement. Every value on screen comes from the engine; empty states are explicit. Simulator sessions carry a permanent "SIMULATION" marker. |

## 2. Layering

```
┌─────────────────────────────────────────────────────────────────────┐
│ UI                  WWDIAG.App (WPF views, theme)                   │
│                     WWDIAG.Application (view-models, UX services)   │
├─────────────────────────────────────────────────────────────────────┤
│ Application boundary  WWDIAG.Infrastructure (EngineClient)          │
│                       ──── JSON-RPC 2.0, NDJSON over stdio ────     │
│                       engine/wwdiag/rpc (server, operations, gate)  │
├─────────────────────────────────────────────────────────────────────┤
│ Diagnostic services   wwdiag.diagnostics  (identify, scan, live,    │
│                       dtc read/clear)                               │
├─────────────────────────────────────────────────────────────────────┤
│ Protocols             wwdiag.protocols.elm327, .obd2 (+ ISO-TP)     │
├─────────────────────────────────────────────────────────────────────┤
│ Communication         wwdiag.comm  (Transport: TCP, serial)         │
├─────────────────────────────────────────────────────────────────────┤
│ Hardware              ELM327 adapters (Wi-Fi/USB/BT-as-COM),        │
│                       ELM327 emulator (virtual adapter, own process)│
└─────────────────────────────────────────────────────────────────────┘
 Cross-cutting: core (errors, safety, events, cancel, context) ·
                data (dictionaries, ECU address book, profiles) ·
                files (session store) · logging (shared diagnostic log)
```

**Shared context** (`wwdiag.core.context`): `Vehicle → Connection → DiagnosticSession → ECUs → Operations → Logs / Files / Results`. It is a plain data model, serialised to JSON for the UI; it is not a service locator.

## 3. Repository layout after migration

```
WWDIAG.sln
engine/                       Python engine (package `wwdiag`)
  wwdiag/{core,comm,protocols,diagnostics,data,files,logs,emulator,rpc,cli}
  vendor/elm/                 ELM327 emulator as package `elm` (CC-BY-NC-SA-4.0)
desktop/                      C# / .NET 8
  WWDIAG.Core/                DTOs, error and capability models, IEngineClient
  WWDIAG.Infrastructure/      JSON-RPC client, engine process host
  WWDIAG.Application/         view-models and UX services (no WPF dependency)
  WWDIAG.App/                 WPF views, theme, converters, composition root
data/{dtc,can,icons}/         reference data moved from assets/ and vag/
native/{kwp1281,can-utils-isotp,elm-core-qt}/   C/C++ sources (GPL/Apache/BSD)
reference/opendbc-safety/     opendbc headers and test (MIT)
legacy/                       superseded code kept for reference (see audit §26)
tests/{engine,desktop,legacy}/
tools/                        obd-scan.sh (path fixed), doc generators
docs/wwdiag/                  audit, architecture, roadmap, capabilities.json
docs/vag_uds_can_ids.md       unchanged — data source of the ECU address book
```

Top-level `obd/` and `udsoncan/` disappear on purpose: they shadow the PyPI packages `obd` and `udsoncan` (audit §17).

## 4. Engine modules

| Module | Responsibility | Built from |
| --- | --- | --- |
| `core.errors` | `StructuredError` (code, title, what, interface, reason, details, action, recoverable) and catalog of ELM/transport failures | new (requirement) |
| `core.safety` | `OperationSafety {READ, WRITE, DANGEROUS}`, classification of OBD commands, UDS services and KWP1281 functions, `SafetyGate` (confirmation tokens) | new; tables derived from `client.py` and `KLineKWP1281Lib.h` |
| `core.events`, `core.cancel` | thread-safe event bus, `CancelToken` | new |
| `core.context` | context dataclasses | new |
| `comm.base/tcp/serial_port/discovery` | `Transport` ABC (`open/close/write/read_some`), TCP and pyserial transports, serial-port listing, default host/port candidates | `ElmSession` socket code, `DTCHandler.connect` |
| `protocols.elm327` | prompt-aware ELM reader, init sequence, response cleaning, failure detection, ELM error catalog | `obd_scan.ElmSession`, `clean_elm`, `has_ecu_hex`, `recv_complete` |
| `protocols.obd2` | `decode`, `pids`, ISO-TP helpers, DTC parse | `obd_decode.py`, `obd_pids.py` (moved) |
| `diagnostics` | `ObdScanService` (probe, discovery, Mode 01/02/03/06/07/09/0A), live monitor, DTC read, DTC clear (Mode 04, WRITE), identification | `obd_scan.py` functions, `dtc_lookup` semantics |
| `data` | DTC dictionary (JSON + C-header tables), ECU address book from Markdown, vehicle profiles, paths | `assets/`, `kwp1281/*.h`, `docs/`, `obd_vehicles.py` |
| `files` | `SessionStore` (JSON v2, TXT, LOG, DONE, index.jsonl, live.jsonl, archive; list/compare/backfill/rebuild) | `write_outputs`, `obd-sessions.py` |
| `logging` | `DiagnosticLog` (ring buffer, subscribers, text + JSONL sinks) and legacy-compatible `ActionLogger` | `ActionLogger` |
| `emulator` | `host.py` (child process that imports `elm`), `EmulatorService` (start/stop/status/scenarios, loopback only) | `elm.py` & co. |
| `rpc` | NDJSON JSON-RPC server, `OperationManager` (async operations, progress, cancel), method registry | new |
| `cli` | `python -m wwdiag scan\|sessions\|emulator\|serve\|info` — flags identical to the original scripts | `obd_scan.py`, `obd-sessions.py` |

### Extension points (no rewrites needed later)

| To add… | Implement | Register |
| --- | --- | --- |
| a transport (KKL/K-line, J2534, SocketCAN, BLE) | subclass `comm.Transport` | `comm.registry.register("scheme", factory)` |
| a protocol (UDS via ELM, KWP1281 host) | a session class using a `Transport` | `protocols.registry` |
| a diagnostic service | a class taking a session + reporter + cancel token | `rpc.methods` |
| an export format (CSV…) | `files.exporters.Exporter` | `files.exporters.register` |
| a dictionary source | `data.dtc_dictionary.Source` | `DtcDictionary.add_source` |
| a UI page | a view-model + view; page appears when a capability references it | `capabilities.json` |

## 5. Process model and RPC

* The WPF app starts `python -m wwdiag serve` (interpreter from `WWDIAG_PYTHON`, else `py -3` / `python`). If it cannot start, the UI shows a structured, actionable error (never a stack trace).
* Transport: UTF-8, **one JSON object per line** on stdin/stdout. Everything the engine prints for humans goes to stderr and to the diagnostic log.
* Requests are JSON-RPC 2.0. **Long operations** (`obd.scan.start`, `obd.live.start`, `obd.dtc.read`, `obd.dtc.clear`, `connection.open`) return `{op_id}` immediately and finish with an `operation.finished` notification; progress, log lines and live samples are notifications too. `operation.cancel` sets the operation's `CancelToken`.
* One adapter, one operation at a time: a second adapter operation returns `E_BUSY`.
* Errors are `{"code", "message", "data": StructuredError}`; the UI shows `title`, `what`, `reason`, `action`; `details` goes to the log view.

| Method | Class | Purpose |
| --- | --- | --- |
| `system.hello`, `system.capabilities`, `system.shutdown` | – | handshake, registry, exit |
| `adapters.serial_ports`, `adapters.probe` | R | list COM/tty ports, quick `ATZ` probe of a TCP or serial target |
| `emulator.scenarios/start/stop/status` | – | virtual adapter on loopback |
| `connection.open/close/status` | R | open transport, adapter handshake, ECU probe |
| `obd.scan.start`, `obd.live.start/stop`, `obd.dtc.read` | R | operations (see audit §7.1) |
| `safety.request` → `obd.dtc.clear` | **W** | two-step: token, then operation |
| `sessions.list/get/compare/backfill` | – | session store |
| `data.dtc.lookup/search`, `data.ecus`, `data.profiles`, `data.stats` | – | reference data |
| `logs.tail`, `log` notifications | – | diagnostic log |

## 6. Safety model

| Class | Examples | Engine behaviour |
| --- | --- | --- |
| **Read** | Mode 01/02/03/06/07/09/0A, UDS `0x22/0x19/0x23/0x3E`, KWP1281 read functions | runs directly |
| **Write** | Mode 04, UDS `0x14/0x11/0x85/0x28`, non-default `0x10`, KWP1281 `clearFaults` | requires a valid confirmation token; audit-logged |
| **Dangerous** | UDS `0x27/0x2E/0x3D/0x2F/0x31/0x34-0x38/0x29/0x87`, KWP1281 `login/recode/adapt/basicSetting/outputTests` | same, plus risk acknowledgement; **no such operation is exposed by WWDIAG yet** |

`SafetyGate.request(operation, params)` → token (single use, 60 s, bound to a hash of operation + params) with a human summary and warnings. The UI must show them and obtain an explicit user action; the engine rejects any W/D call without a matching token (`E_CONFIRMATION_REQUIRED`). Every W/D call is appended to `audit.jsonl`. **No ECU-changing operation ever runs automatically** (not on connect, scan, or simulator start).

## 7. Errors

Every failure the UI can see is a `StructuredError`:

`{code, title, what, interface, reason, details, action, recoverable}` — e.g. *"Could not open the adapter" / "TCP 192.168.0.10:35000" / "Connection timed out" / "Join the adapter's Wi-Fi network and disable any VPN, then retry."* Unexpected exceptions become `E_INTERNAL` with a short message; the traceback is written only to the diagnostic log. ELM327 messages (`NO DATA`, `UNABLE TO CONNECT`, `BUS BUSY`, `CAN ERROR`, `BUFFER FULL`, `STOPPED`, `?` …) map to catalog entries with suggested actions.

## 8. Logging and files

* One `DiagnosticLog` per engine: ring buffer (for the Logs page), subscribers (RPC notifications), sinks: text lines in the **original `.log` format** and a JSONL log with structured fields. Per-session `.log` files keep the original layout.
* `SessionStore` writes exactly the original artefacts: `.json` (schema v2), `.txt`, `.log`, `.done`, `index.jsonl`, dated archive, and `.live.jsonl`. Nothing was dropped; CSV is `FUTURE`.

## 9. Concurrency and responsiveness

* Engine: request reader thread → thread-pool dispatch; operations run in their own threads with cancellation checkpoints at every adapter command; events are queued and written by a single writer.
* C#: all engine calls are `async`/`await` with `CancellationToken`; notifications are marshalled to the UI thread through `IUiDispatcher`. The UI thread never blocks on I/O.

## 10. C# projects

| Project | Target | Depends on | Contents |
| --- | --- | --- | --- |
| `WWDIAG.Core` | net8.0 | – | records/enums, `EngineError`, `Capability`, `IEngineClient` |
| `WWDIAG.Infrastructure` | net8.0 | Core | `JsonRpcClient`, `EngineProcessHost`, `EngineClient` |
| `WWDIAG.Application` | net8.0 | Core | `ShellViewModel`, page view-models, navigation/confirmation abstractions, error presenter |
| `WWDIAG.App` | net8.0-windows (WPF) | all | theme, views, converters, `App.xaml.cs` composition root |
| `WWDIAG.Tests` | net8.0 | Core, Infrastructure, Application | xUnit tests with an in-memory engine |

No third-party NuGet packages are used by the product projects (own `ObservableObject`, `RelayCommand`, `AsyncRelayCommand`) — fewer moving parts for a layer that cannot be compiled in the delivery sandbox.

## 11. UI design language

Dark automotive, minimal, professional: graphite surfaces (`#0B0F14 / #121821 / #18202B`), thin hairline borders, cyan-mint accent (`#3DD9D6`), amber for warnings, coral for errors, rounded cards (14 px), Segoe UI Variable + Cascadia Mono for data, 150 ms fade/slide page transitions, hover-lift on cards, animated progress ring. Icons are custom stroke geometries (24 × 24, round caps) so nothing depends on a font. It deliberately shares no layout, colour, wording or logo with VCDS.

Pages (each maps to real capabilities): **Dashboard, Connection, Vehicle, Scan, Live data, Trouble codes, Sessions, Library, Simulator, Logs, Roadmap**.

## 12. Test strategy

| Layer | Tests |
| --- | --- |
| core, protocols, data, files | pure unit tests with golden frames (captured from the verified emulator run) |
| comm | TCP against a scripted fake ELM server; serial against a pty (POSIX) |
| diagnostics | integration against the real emulator process (`car` scenario): scan, live, DTC read, Mode 04 |
| rpc | in-process pipes + real `python -m wwdiag serve` subprocess, including error paths |
| legacy | `udsoncan/test_connection.py` (with `UdsTest` shim, PyPI `udsoncan`), opendbc test (skipped with reason when deps are absent) |
| C# | xUnit for `JsonRpcClient`, error presenter, view-models with a fake `IEngineClient`; **not executed in the delivery sandbox** (no .NET SDK) |
| static | tree-sitter C# syntax check, XAML well-formedness, binding ↔ view-model lint |
