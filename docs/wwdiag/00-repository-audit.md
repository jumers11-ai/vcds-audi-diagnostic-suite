# WWDIAG — Pre-implementation report: audit of `vcds-audi-diagnostic-suite`

> **Status:** phase 1 (audit) — written *before* any WWDIAG implementation.
> **Audited commit:** `e3bd623` (`main`), 80 tracked files, single commit.
> **Method:** every capability below was checked against the real code, not against the README.

**Evidence legend** (used in every table)

| Mark | Meaning |
| --- | --- |
| **V** | *Verified by execution* in the audit sandbox (Linux, Python 3.11). Commands are listed in [Appendix A](#appendix-a--how-the-findings-were-verified). |
| **I** | *Verified by reading the source only* (not executed: needs hardware, Windows, an MCU, or a missing dependency). |
| **U** | *Unknown* — cannot be decided without hardware or missing files. |

**Status vocabulary** (also used by `capabilities.json` and by the WWDIAG UI)

| Status | Meaning |
| --- | --- |
| `EXISTING` | Works as shipped, self-contained. |
| `EXISTING_NEEDS_REFACTOR` | Works, but must be restructured (globals, `print`, monolith, wrong paths, one transport only…). |
| `PARTIAL` | Incomplete or fragmented (missing files, needs hardware, placeholder logic) — usable parts or data exist. |
| `FUTURE` | Not in the repository. README claim or product goal only. **Not implemented.** |
| `UNKNOWN` | Cannot be determined from the repository alone. |

---

## Podsumowanie po polsku (executive summary)

**Czym to repozytorium jest naprawdę.** Nie jest aplikacją. To *paczka fragmentów cudzych projektów* (KLineKWP1281Lib, kw1281-diag, python-udsoncan, ELM327-emulator, OBDscanner, libre-automotive-diagnostic, can-utils, opendbc, tabela ID UDS), wrzuconych do płaskich katalogów, z README w stylu SEO, który obiecuje znacznie więcej niż jest w kodzie. Nie ma w nim ani jednej linii C#/.NET.

**Co faktycznie działa (V).** Skaner OBD-II po TCP/ELM327 (`obd_scan.py`) wykonał **pełny skan przeciw emulatorowi** (VIN, 44 PID-y Mode 01, DTC 03/07/0A, Mode 02/06/09, zapis JSON/TXT/LOG/DONE/index.jsonl), działa tryb LIVE (`.live.jsonl`) oraz `obd-sessions.py list/compare`. Rdzeń dekodowania (`obd_decode`, `obd_pids`) jest poprawny. Emulator ELM327 działa — **ale dopiero po złożeniu pliku w pakiet** (w obecnym układzie nie startuje).

**Co nie działa lub jest atrapą.** GUI Tk (importuje nieistniejące moduły), `udsoncan/` (niepełna kopia, ~15 z ~54 plików), biblioteka KWP1281 (brakuje 4 nagłówków; wymaga mikrokontrolera), oba istniejące testy (nie przechodzą nawet kolekcji), `mode22_support.py` (udaje wyniki — `clear` zawsze zwraca `True`), `DTCHandler` (przy `ATH1` **cicho zwraca „brak błędów”** zamiast kodów). README opisuje funkcje, których nie ma (Hex-V2, coding/PR/SVM/OBDeleven→CSV, CONTRIBUTING, „gitignored dumps”).

**Zagrożenia (ważne).** `404.html` to **zaciemniony dropper** udający stronę GitHub — pobiera zdalną treść z `finalcut-pro.com` i przekierowuje lub wykonuje ją jako skrypt. Przycisk „Download” w README wskazuje inną organizację. Zrzuty ekranu w README to **wymyślone makiety**, a `logo.png` naśladuje markę VCDS. Licencje są mieszane i częściowo niekompatybilne (**GPL-3.0** + **CC-BY-NC-SA-4.0** + Apache-2.0 + MIT + BSD/GPL-2), a samo repo nie ma pliku LICENSE.

**Wniosek architektoniczny.** Skoro cała działająca logika jest w Pythonie, a docelowa aplikacja ma być w C#/WPF, WWDIAG powstaje jako **silnik Pythona (proces roboczy, JSON-RPC po stdio)** + **aplikacja WPF/MVVM**, która nie zawiera żadnego protokołu. Istniejący kod jest przenoszony (`git mv`), owijany lub selektywnie refaktoryzowany — nie przepisywany masowo. Szczegóły: `02-architecture.md`.

---

## 1. Project overview

| Question | Answer |
| --- | --- |
| Is there an application? | **No.** There is no entry point that runs end-to-end. The only GUI (`obd/app.py`) cannot import (**V**, §16). |
| What is it? | A flattened bundle of eight third-party-derived components plus a promotional README. |
| Language mix | Python 35 files, C 6, C++ 2, Arduino `.ino` 2, C headers 15, plus DBC/JSON/YAML/TOML/HTML. **0 lines of C#/.NET.** |
| Size | 80 tracked files; ≈27 k lines of code (excluding data-like tables), ≈29 k lines in `kwp1281/` alone (mostly string tables). |
| Git history | One commit (`e3bd623`, "Remove coding workbench preview image" — yet `coding_workbench.png` still exists). |
| What really works | The OBD-II scanner + decoder + session tooling (against the emulator), the DTC/UDS-ID/DBC **data**, the C ISO-TP tools `isotpsend`/`isotptun` (build). |
| What the README promises but the repo does not contain | Hex-V2 support, hex long-coding compare, PR-code lookup, SVM XOR keys, OBDeleven backup → CSV, `CONTRIBUTING.md`, "gitignored dump directories". |

## 2. Provenance and licensing

The repository has **no LICENSE file** for its own content. Provenance was reconstructed from file headers, `library.properties`, `pyproject.toml`, and by diffing against upstream releases (downloaded from PyPI/GitHub for comparison only).

| Path(s) | Upstream / evidence | License | Confidence |
| --- | --- | --- | --- |
| `kwp1281/KLineKWP1281Lib.{cpp,h}`, `fault_code_*_EN.h`, `KEYWORDS.txt`, `library.properties`, `*.ino`, `connection_*`/`fault_*` headers | `domnulvlad/KLineKWP1281Lib` v2.2.1 (`library.properties`) | **GPL-3.0** (upstream `LICENSE.md`; not shipped here) | High |
| `kwp1281/kw1281.{c,h}`, `kw1281_main.c`, `CMakeLists.txt` | *kw1281-diag*, © 2021 Jonathan Klamroth (file headers), Zephyr RTOS app | **Apache-2.0** (headers) | High |
| `udsoncan/` | `python-udsoncan` — 13/15 files byte-identical to 1.26.1 after CRLF normalisation; `client.py` differs by 12 lines, `connections.py` by ≈200 (older `master` snapshot) (**V**) | **MIT** (upstream `LICENSE.txt`) | High |
| `obd/elm.py`, `elm_interpreter.py`, `task_ecu_11F1.py`, `elm.yaml`, `elm_setup.py` | `Ircama/ELM327-emulator` — `elm.py` and `elm_interpreter.py` are **byte-identical to release 3.0.5** (and 3.0.4); `task_ecu_11F1.py`, `elm.yaml` identical (**V**) | **CC-BY-NC-SA-4.0** (headers) | High |
| `obd/obd_message.py` | Same emulator, **locally modified** vs 3.0.5 (dynamic PID-bitmap generation for multi-range discovery, type hints, two changed responses) (**V**) | **CC-BY-NC-SA-4.0** | High |
| `obd/obd_scan.py`, `obd_decode.py`, `obd_pids.py`, `obd_vehicles.py`, `obd-sessions.py`, `obd-scan.sh` | "OBDscanner" per README; no upstream located | none stated | Low |
| `obd/main_interface.py`, `app.py`, `dtc_interface.py`, `dtc_lookup.py`, `live_diagnostic_commands.py`, `mode22_support.py`, `adapter_*.py` | "libre-automotive-diagnostic" per README / window title "Libre Diagnostic" | none stated | Low |
| `obd/ElmCore.{cpp,h}` | Unknown Qt/C++ ELM327 core (Russian comments); its headers are not in the repo | none stated | Low |
| `can/` | `can-utils` / linux-can (VW Group Electronic Research headers) | **BSD-3-Clause OR GPL-2.0** (SPDX headers) | High |
| `vag/` | `commaai/opendbc` (`pyproject.toml`) | **MIT** | High |
| `docs/vag_uds_can_ids.md` | community table "extracted from ODIS" (its own text) | none stated | Low |
| `assets/*.svg` | Icon-set metadata block (`tags/category/version/unicode`) — Tabler-style; README says "ELM327 emulator UI asset set" | likely MIT (**U**) | Low |
| `assets/*_dtc.json`, `dtc_db.json` | unknown | none stated | Low |

**Consequence.** GPL-3.0 (KWP1281 lib) and CC-BY-NC-SA-4.0 (emulator) **cannot be merged into one work** and the latter forbids commercial use. WWDIAG therefore keeps every third-party component in its own directory and — for the emulator — its own *process* (aggregation, not linkage), and adds `THIRD_PARTY_NOTICES.md`. Choosing a license for WWDIAG's own new code is a **decision left to the repository owner**.

## 3. Technologies and toolchain

| Technology | Where | Build / run system | Runs in the sandbox? |
| --- | --- | --- | --- |
| Python 3 | `obd/`, `udsoncan/`, `vag/test*` | none (no `pyproject`/`setup` that fits the layout) | Partly (**V**) |
| C (POSIX/SocketCAN) | `can/` | none | `isotpsend`, `isotptun` build; `isotpdump` needs missing `terminal.h`; `isotprecv` needs newer kernel headers (**V**) |
| C (Zephyr RTOS) | `kwp1281/kw1281*.c` | CMake + Zephyr west (`src/…` paths do not match the layout) | No (**I**) |
| C++ (Arduino) | `kwp1281/KLineKWP1281Lib.*`, `*.ino` | Arduino IDE (`library.properties`) | No — 4 headers missing (**V**) |
| C++ (Qt) | `obd/ElmCore.*` | none; `ITransport.h`, `Router.h`, `DelayManager.h` absent | No (**I**) |
| DBC, JSON, YAML, TOML, Markdown table | `vag/`, `assets/`, `obd/elm.yaml` | — | Data parse OK (**V**) |
| HTML | `404.html` | — | **Untrusted — see §19** |
| C# / .NET / WPF | — | — | **Does not exist in the repository** |

Sandbox note: no .NET SDK was obtainable (NuGet, `dotnet-install`, apt, conda mirrors unreachable), so the C# layer of WWDIAG can only be validated statically here.

## 4. Existing applications and libraries

| # | Component | Kind | Real state |
| --- | --- | --- | --- |
| 1 | OBD scanner (`obd_scan.py` + decode/pids/vehicles) | CLI app over TCP ELM327 | **Works (V)**; monolith with globals/`print`; Russian messages; macOS-only preflight |
| 2 | Session tooling (`obd-sessions.py`) | CLI | **Works (V)**: `list`, `compare`; `backfill`/`rebuild` **I** |
| 3 | `obd-scan.sh` | macOS bash wrapper | Calls `scripts/obd_scan.py` which **does not exist** (**I**) |
| 4 | ELM327 emulator (`elm.py`, `elm_interpreter.py`, `obd_message.py`, plugin) | Library + interactive CLI | **Not runnable as laid out (V)**; **works once packaged as `elm/`** (**V**, 3 glue files) |
| 5 | "Libre Diagnostic" Tk GUI (`app.py`, `main_interface.py`, `dtc_interface.py`) | Desktop GUI | **Cannot start (V/I)** — imports modules that do not exist |
| 6 | Libre OBD helpers (`dtc_lookup.py`, `live_diagnostic_commands.py`) | Library | `dtc_lookup` imports; **wrong results (V)**; `live_diagnostic_commands` cannot import (`utils.log_manager` missing) |
| 7 | `mode22_support.py` | Library | **Placeholder that fabricates results (I)** |
| 8 | `adapter_connection.py`, `adapter_initialization.py` | Linux Bluetooth helpers | Import OK (**V**); Linux-only; **insecure sudo handling (I)** |
| 9 | `udsoncan/` | Library (partial copy) | **Not importable (V)** — ≈15 of ≈54 upstream modules |
| 10 | KLineKWP1281Lib | Arduino library | **Source only**; missing `units.h`, `decimals.h`, `keyed_struct.h`, `text_table_EN.h` (**V**); needs MCU |
| 11 | kw1281-diag (Zephyr) | Firmware app | Source only; needs Zephyr (**I**) |
| 12 | can-utils ISO-TP tools | 4 C CLIs | 2/4 build (**V**); Linux/SocketCAN only |
| 13 | opendbc snapshot | DBC + C safety headers + test | DBC valid (**V**); headers/test need the rest of opendbc |
| 14 | `ElmCore.cpp/.h` | Qt fragment | Orphan; design reference (transport abstraction, delay/jitter, RX/TX log callback) |

## 5. Communication protocols found in code

| Protocol / layer | Where implemented | State |
| --- | --- | --- |
| ELM327 AT command set (init, protocol select, headers, timing) | `obd_scan.py` (client), `obd_message.py` (68 emulated AT commands) | **EXISTING_NEEDS_REFACTOR** (**V**) |
| Protocol fallback `ATSP6 → ATSP7 → ATSP0` | `obd_scan.protocols_to_try` | EXISTING (**V**) |
| OBD-II / SAE J1979 modes 01, 02, 03, 06, 07, 09, 0A (read) | `obd_scan.py`, `obd_decode.py`, `obd_pids.py` | EXISTING (**V**); Mode 02/06 are captured **raw** (not decoded) |
| OBD-II mode 04 (clear DTC) | `dtc_lookup.DTCHandler.clear_dtc` | Exists but **never detects success** (**V**) |
| ISO-TP framing (SF/FF/CF reassembly, VIN multi-frame) | `obd_decode.py`, `obd_pids.py` | EXISTING (**V**) |
| ISO-TP on SocketCAN | `can/*.c`, `udsoncan.IsoTPSocketConnection` | PARTIAL (Linux only) |
| UDS (ISO 14229) client, ≈100 methods | `udsoncan/client.py` (needs missing modules) | PARTIAL — works via PyPI `udsoncan` (MIT) |
| UDS server side (emulated) | `elm.py`/`obd_message.py` (`UDS_*` entries, tasks) | EXISTING in emulator |
| KWP1281 (K-line, 5-baud init, blocks, formulas) | `KLineKWP1281Lib.cpp` (5 472 lines), `kw1281.c` | PARTIAL — MCU firmware only (**I**) |
| KWP2000 / ISO 14230 | only timing-parameter emulation in `obd_message.py` | FUTURE (no client) |
| CAN signal decoding (DBC) | `vag/vw_pq.dbc` (data only) | PARTIAL — **no DBC parser in repo** |
| J2534 PassThru | `udsoncan.J2534Connection` (in partial copy) | PARTIAL / **U** (needs Windows DLL + upstream package) |

## 6. Interfaces and adapters

| Interface | Code | Platform | State |
| --- | --- | --- | --- |
| Wi-Fi ELM327 over TCP (hosts `192.168.0.10`, `192.168.1.1`, `192.168.4.1`, `192.168.0.1`; ports `35000`, `23`) | `obd_scan.ElmSession` | any | **EXISTING_NEEDS_REFACTOR (V)** |
| Serial ELM327 (`38400` baud, default `/dev/rfcomm0`) | `dtc_lookup.py`, `live_diagnostic_commands.py` | any (pyserial) | **V** against pty; default path Linux-only |
| Bluetooth ELM327 discovery/pairing/binding | `adapter_connection.py` (`bluetoothctl`), `adapter_initialization.py` (`rfcomm bind` + `sudo`) | Linux only | PARTIAL, unsafe (**I**) |
| SocketCAN + ISO-TP | `can/`, udsoncan | Linux only | PARTIAL |
| J2534 | udsoncan | Windows | **U** |
| K-line via MCU (Arduino/ESP/RP2040 + level shifter) | `KLineKWP1281Lib` | hardware | PARTIAL (**I**) |
| K-line from a PC (KKL cable) | — | — | **FUTURE** |
| Ross-Tech Hex-V2 / clones | — (README only) | — | **FUTURE** — no driver or protocol code exists |
| Virtual pty / TCP server (emulator side) | `elm.py` | POSIX pty; TCP anywhere | EXISTING after packaging (**V**) |

## 7. ECU and diagnostic functions (functionality map)

Safety classes follow the WWDIAG rule: **R** = Read, **W** = Write (changes ECU state), **D** = Dangerous (coding, adaptation, security access, actuator control, basic settings, write/programming). Classification of UDS/KWP1281 functions is derived from the method lists of `client.py` and `KLineKWP1281Lib.h`.

### 7.1 OBD-II (implemented and verified)

| Function | Code | Safety | State |
| --- | --- | --- | --- |
| Adapter handshake (`ATZ`, `ATE0`, `ATL0`, `ATS0`, `ATH1`, `ATDPN`, `ATI`, `AT@1`) | `obd_scan.run_init` | R | EXISTING (**V**) |
| ECU probe `0100` with retry and protocol fallback | `try_ecu_probe` | R | EXISTING (**V**) |
| Mode 01 supported-PID discovery (`0100…01C0`) and query of every supported PID | `discover_mode01_pids`, `query_mode01_pids` | R | EXISTING (**V**: 44 PIDs, 48 decoded metrics) |
| Mode 09 discovery + `0902/0904/0906/090A/090D` (VIN, CALID, CVN, ECU name…) | `query_mode09_commands`, `decode_mode09` | R | EXISTING (**V**: VIN decoded) |
| DTC read: stored `03`, pending `07`, permanent `0A`, multi-ECU | `query_dtc_commands`, `parse_dtcs` | R | EXISTING (**V**) |
| Mode 02 freeze-frame (7 core PIDs) | `query_mode02_freeze_frame` | R | PARTIAL — raw capture only |
| Mode 06 on-board monitor: MID discovery + raw dump | `query_mode06_tests` | R | PARTIAL — raw only; **found 0 MIDs against the emulator** because the emulator omits the MID echo byte (**V**) |
| LIVE monitor of a PID set, slow PIDs every 10th cycle, `.live.jsonl` | `live_monitor` | R | EXISTING_NEEDS_REFACTOR (**V**; stops only via Ctrl+C) |
| Clear DTC (Mode 04) | `DTCHandler.clear_dtc` | **W** | **Defective** (**V**) — checks for `"OK"/"Cleared"`, real reply is `44` |
| Vehicle profile (live-PID set, dump subdir, expected ECUs, notes) | `obd_vehicles.py` | R | EXISTING — but profiles are **EXEED VX** and **Honda Civic 2013**, none for VAG |
| Brand DTC text lookup | `dtc_lookup.DTC_DB` (38 generic codes only) | R | PARTIAL — Audi/VW JSON tables **exist but are not wired** |
| Mode 22 brand-specific DTC read/clear | `mode22_support.py` | R/**W** | **Placeholder** — fabricates "P-codes"; `clear_brand_dtcs` returns `True` unconditionally (**I**) |

### 7.2 UDS (ISO 14229) — `udsoncan/client.py` (upstream API; not integrated)

| Group | Client methods | Safety |
| --- | --- | --- |
| Session/keep-alive | `change_session`, `tester_present`, `get_session_timing` | W (non-default session) / R |
| Read data | `read_data_by_identifier(_first)`, `read_memory_by_address`, `test_data_identifier`, 60+ `get_dtc_*` / `read_dtc_information` (0x19 sub-functions) | R |
| Clear / control | `clear_dtc`, `control_dtc_setting`, `communication_control`, `ecu_reset` | W |
| Security | `request_seed`, `send_key`, `unlock_security_access` | **D** |
| Write | `write_data_by_identifier`, `write_memory_by_address`, `dynamically_define_did` | **D** |
| Actuators / routines | `io_control`, `start_routine` / `stop_routine` / `get_routine_result` / `routine_control` | **D** |
| Programming / transfer | `request_download`, `request_upload`, `transfer_data`, `request_transfer_exit`, `request_file_transfer` | **D** |
| Timing / link | `access_timing_parameter` family, `link_control` | W / **D** |
| Authentication (0x29) | `authentication`, `verify_certificate_*`, `proof_of_ownership`, … | **D** |

The repo contains only 6 of the ≈26 service modules as files (`BaseService`, `ClearDiagnosticInformation`, `DiagnosticSessionControl`, `ReadDTCInformation`, `ReadDataByIdentifier`, `SecurityAccess` + `IOControls`), so the vendored copy cannot run (**V**). README wording "session control, security access, DTC read/clear, DIDs, IO control" matches those files, not the whole client.

### 7.3 KWP1281 — `KLineKWP1281Lib.h` (MCU firmware; **I**)

| Function | Protocol block | Safety |
| --- | --- | --- |
| `connect` / `attemptConnect` (5-baud init, baud 10400/9600/4800), `update` (keep-alive), `disconnect` | — | R |
| `getPartNumber`, `getIdentification`, `getExtraIdentification`, `getCoding`, `getWorkshopCode` | `0x00`/`0xF6` | R |
| `readFaults` (+ description, OBD-style detection, elaboration) | `0x07`/`0xFC` | R |
| `clearFaults` | `0x05` | **W** |
| `readGroup` (measuring blocks, 30+ formula decoders, units, decimals, text) | `0x29`/`0x12`, `0xE7`/`0x02` | R |
| `readROM` (chunked) | `0x03`/`0xFD` | R |
| `readAdaptation` | `0x21` | R |
| `testAdaptation`, `adapt` (save) | `0x22`, `0x2A` | **D** |
| `login` | `0x2B` | **D** |
| `recode` (coding) | `0x10` | **D** |
| `basicSetting` | `0x28`/`0x11` | **D** |
| `outputTests` (actuator tests) | `0x04`/`0xF5` | **D** |

`kw1281-diag` (Zephyr) adds a block-level state machine and a UART shell (`scan`, `connect`, `read_fault_codes`, `clear_fault_codes`, `read_group`, `basic_setting`, `send_raw_block`, timing setters) (**I**).

## 8. Reference data

| Dataset | File | Size / structure | Verified |
| --- | --- | --- | --- |
| Generic DTC text (only `P0001…P0038`) | `assets/dtc_db.json` | 38 `code → text` | **V** — too small to be a generic table |
| Audi P1xxx text | `assets/audi_dtc.json` | 539 codes under `dtcs` | **V** |
| Volkswagen P1xxx text | `assets/volkswagen_dtc.json` | 191 codes; 190 overlap Audi, **182 of them with different wording** | **V** |
| VAG KWP1281 fault descriptions | `kwp1281/fault_code_description_EN.h` | 4 825 strings = 4 825 table rows (16-bit code → text; C literal concatenation and `\xNN` cp1252 escapes must be handled) | **V** |
| VAG OBD-style fault descriptions | `kwp1281/OBD_fault_code_description_EN.h` | 4 571 strings = 4 571 rows (`0x0000…0xD699`) | **V** |
| Fault elaboration text | `kwp1281/fault_code_elaboration_EN.h` | 83 strings (`KWP_ELAB_00…52`) | **V** |
| VAG UDS request/response CAN IDs | `docs/vag_uds_can_ids.md` | **90 rows** (2 with two IDs), all IDs match `0xNNN` | **V** |
| VW PQ CAN database | `vag/vw_pq.dbc` | 86 messages, 1 331 signals, 180 value tables, 192 comments | **V** |
| OBD PID names | `obd_pids.PID_01_NAMES` | 255 entries; **86 are placeholders** (`*_alt*`, `reserved_XX`); `MODE09_NAMES['0F'] = "erotan"` | **V** |
| PID decoders | `obd_pids.decode_mode01_pid` | 122 PIDs with a dedicated decoder | **V** |
| Emulator scenarios | `obd_message.ObdMessage` | `AT` 68, `default` 53, `car` 246, `mt05` 25, `engineoff` 4 (396 entries) | **V** |

Important: the emulator's `car` scenario is **Toyota hybrid** data (MG1/MG2, HV battery, model code `ZVW3##`) and `mt05` is a UDS demo; neither is VAG-specific (**V**). The VIN in the sample data is a Porsche-WMI VIN (`WP0ZZZ99ZTS390000`).

## 9. File formats

| Format | Producer / consumer | Details | State |
| --- | --- | --- | --- |
| **JSON** session (`schema_version 2`) | `obd_scan.write_outputs` / `obd-sessions.py` | keys: `session_id, started_at, finished_at, vehicle_profile, context, adapter, commands, dtc, dtc_all, vin, vehicle_info, supported_pids_mode01/09, supported_mids_mode06, protocol_used, scan_mode, ecu_connected, success, error, warnings, wifi_ssid, local_ip, ecus, metrics, summary, action_log` | **V** |
| **TXT** report | `write_outputs` | human report + raw commands | **V** |
| **LOG** | `ActionLogger` | `ts [LEVEL] action \| detail` per line | **V** |
| **DONE** marker | `write_outputs` | `ok=…` `json=…` `txt=…` `log=…` `index=…` | **V** |
| **JSONL index** `obd-dumps/index.jsonl` | `append_index`, `backfill` | one record per session | **V** |
| **JSONL live** `<base>.live.jsonl` | `live_monitor` | one sample per cycle: `n,t,elapsed_s,cycle_ms,metrics,by_ecu,commands` | **V** |
| Dated archive `obd-dumps/YYYY-MM-DD/sessions/*.json` | `write_outputs` | copy of the session JSON | **V** |
| YAML | `elm.yaml` | logging config for the emulator | I |
| BIN (memory image) | `task_ecu_11F1.py` | `mmap-input.bin` / `mmap-output.bin`, 4 MiB window (`0x3fffff`) for emulated memory reads/writes | I |
| DBC | `vw_pq.dbc` | CAN database | **V** (data) |
| C-header string tables | `kwp1281/*.h` | `const char … PROGMEM = "…"` + code table | **V** (parse) |
| Markdown table | `docs/vag_uds_can_ids.md` | ECU ↔ CAN IDs | **V** |
| **CSV, Intel-HEX/SREC, XML files, SQLite** | — | **do not exist in the repository** (XML is only an internal tag protocol of the emulator) | — |

## 10. Import / export

| Direction | What exists | What does not |
| --- | --- | --- |
| Export | Session JSON, TXT, LOG, DONE, JSONL index, live JSONL, dated archive | **CSV export** (README mentions "OBDeleven backup → CSV" as a *direction*, no code) |
| Import | `obd-sessions.py backfill`/`rebuild` re-read, re-decode and **rewrite** older JSON files; `load_index` | Any import of OBDeleven/VCDS logs, hex coding strings, `.bin` firmware |
| Side effect to keep in mind | `backfill` **overwrites** the original session JSON with the enriched version | — |

## 11. Logging mechanisms

| Mechanism | Where | State |
| --- | --- | --- |
| `ActionLogger` (in-memory entries + text file + stdout) | `obd_scan.py` | EXISTING_NEEDS_REFACTOR — global `_LOGGER`, output through `print` |
| Emulator logging (`RotatingFileHandler`, `elm.log`, 1 MB × 2, console INFO) | `elm.yaml`, `elm.setup_logging` | EXISTING |
| `udsoncan` logging (`logging.conf`) | upstream package | file **not** in the partial copy |
| `utils.log_manager.configure_logging/save_session` ("logs stay on this computer and are wiped next launch") | referenced by `main_interface.py`, `live_diagnostic_commands.py` | **Module missing** — behaviour **U** |
| Session logging privacy note | README | Claims "gitignored dump directories" — **no `.gitignore` exists** (**V**), so `obd-dumps/` (VIN, DTC history) is *not* ignored |

## 12. Emulators and simulators

| Item | State |
| --- | --- |
| **ELM327 emulator** (3.0.5): AT commands, scenarios, PID `Equation`-driven dynamic values, multi-ECU headers, ISO-TP multiframe, UDS positive/negative answers, delays (P1–P4), `choice` modes, on-the-fly answer editing, forwarding to a real adapter (TCP or serial), plugin tasks, TCP server / pty / serial / daemon / batch modes | **Not runnable as laid out** (missing `__version__`, `__init__`, `__main__`, `plugins/`; name clash with PyPI `obd`) (**V**). **Runs when packaged as `elm/`** with three glue files, serving TCP and pty (**V**). |
| Plugin tasks | 1 of 8 present (`task_ecu_11F1`); `obd_message.py` references 6 that are missing (`task_request_seed`, `task_hardware_reset`, `task_mt05_*`) (**V**) |
| Transports claimed by README | "Bluetooth RFCOMM" — **absent in 3.0.5** (arrived in 4.0.0 upstream) (**V**) |
| Network exposure | Server binds `("", port)` = all interfaces (**I**) → WWDIAG must override to loopback |
| `ElmCore.cpp/.h` (Qt) | Orphan fragment (transport swap, delay + jitter, RX/TX log callback) — design reference only |
| `udsoncan.FakeConnection`, `QueueConnection` | In partial copy; usable via PyPI package for unit tests |

## 13. Tests

| Test | State when executed (**V**) | Cause |
| --- | --- | --- |
| `udsoncan/test_connection.py` (CRLF, 6 test classes) | **Collection error** | `No module named 'udsoncan.exceptions'` (partial package). With PyPI `udsoncan` it still fails: `No module named 'test.UdsTest'` — the base class is **not shipped even upstream** (it is a trivial `unittest.TestCase` subclass) |
| `vag/test_volkswagen_mqb.py` | **Collection error** | needs `numpy`, `opendbc.car`, and a compiled `libsafety` (openpilot safety tests, not diagnostics) |
| Everything else | **No tests** | — |

The audit itself produced an end-to-end regression baseline (full scan, live, sessions list/compare against the emulator). WWDIAG turns it into automated tests (§26).

## 14. CLI tools and scripts

| Command | Purpose | State |
| --- | --- | --- |
| `python obd/obd_scan.py [--output --host --port --obd-timeout --obd-retry-timeout --obd-fast-timeout --vehicle --protocol --label --state --note --live --interval --pids]` | full scan / live monitor | **V** (exit code 0; Russian messages) |
| `python obd/obd-sessions.py [--dumps --vehicle] backfill\|rebuild\|list\|compare A B` | index / list / compare | **V** (`list`, `compare`) |
| `obd/obd-scan.sh` | interactive macOS wrapper (vehicle, mode, label, state, note) | broken path (`scripts/obd_scan.py`) (**I**) |
| `python -m elm …` (`-n -p -P -a -v -s -e -l -d -t -b -H -N -S -B -T -V`) + interactive `Cmd` shell (`scenario`, `edit`, `choice`, `merge`, `delay`, `timer`, `tasks`, `counters`, `pause`, `resume`, `engineoff`, `test`, `verify`, `write`, `port`, `history`, …) | emulator CLI | works only after packaging (**V** as a library) |
| `isotpsend`, `isotprecv`, `isotpdump`, `isotptun` | ISO-TP on SocketCAN | 2/4 build (**V**) |
| `01.Connection_test.ino`, `02.Fault_code_test.ino` | KWP1281 examples | reference config headers are named `connection_*`/`fault_*` but sketches include `configuration.h`/`communication.h` (**V**) |
| `adapter_connection.py` / `dtc_lookup.py` `__main__` | scan for Bluetooth ELM327 / read DTCs | Linux-centric |

## 15. Helpers and utilities (small pieces that must not be lost)

`obd_decode`: `split_can_line`, `parse_response_frames`, `reassemble_isotp`, `strip_isotp`, `decode_vin`, `parse_dtcs`, `merge_dtc_lists`, `decode_command`, `enrich_scan_result`, `build_summary`, `session_index_record`, `append_index`, `VEHICLE_STATES`, `ECU_NAMES`, `LEGACY_METRIC_ALIASES`. `obd_pids`: `parse_supported_pids(_from_response)`, `decode_mode01_pid`, `decode_mode09`, monitor-status, O2/catalyst decoders, fuel/standard tables. `obd_scan`: `clean_elm`, `has_ecu_hex`, `is_failed_obd_response`, `recv_complete`, `protocols_to_try`, `pids_to_query_commands`, `discovery_block_supported`, `_parse_live_pids_arg`, `_format_live_line`, `wifi_ssid`/`local_ip`/`route_interface` (macOS). `obd-sessions`: `find_session_files`, `resolve_session`, `compare_sessions`. `KLineKWP1281Lib`: measurement formulas, unit and decimals tables (headers missing).

## 16. GUI components ("Libre Diagnostic", Tk)

| Screen / flow | File | Works? |
| --- | --- | --- |
| Start-up dialog "Enable diagnostic logging?" → `log_manager.configure_logging` | `main_interface.py` | No — `utils.log_manager` missing |
| Main menu: **Enter Simulation Mode** / **Scan for ELM327** / **Connect** / Exit | `main_interface.py` | No — `gui.simulator_interface`, `adapter.*` missing; background PNGs missing |
| Bluetooth scan → device found → bind `rfcomm` (asks sudo password) | `main_interface.py` + `adapter_*` | Linux-only; insecure |
| **Live Data** menu (8 values: RPM, speed, coolant, throttle, IAT, MAF, fuel pressure, O2) | `main_interface.py` + `live_diagnostic_commands.py` | No |
| **Read & Clear DTCs** | `dtc_interface.py` | Bug: `"\n".join(list_of_dicts)` raises `TypeError` (**I**) |
| **Brand Specific Diagnostic** | `gui.brand_interface` | **Missing** |

`obd/app.py` imports `gui.main_interface`, which does not exist (**V**). The screens' *intent* (simulation mode, connect, live data, DTC read/clear, brand diagnostics, logging opt-in) is preserved as WWDIAG pages; the code is not migrated.

## 17. Dependencies

| Declared (`obd/requirements.txt`) | Actually needed |
| --- | --- |
| `pyserial~=3.5`, `Pillow>=12,<13` | Scanner/decoder: **stdlib only** (**V**: imports with just the declared set). Serial: `pyserial`. Emulator: `pyserial`, `pyyaml`, plus `python-daemon`+`lockfile` **only if** the interpreter module is imported. Tk GUI: `tkinter`, `Pillow`. UDS: PyPI `udsoncan` (+ `python-can`/`can-isotp` per connection). opendbc test: `numpy`, `opendbc`, compiled libsafety. |

`elm_setup.py`'s `install_requires` includes **`obd`** (python-OBD), which *collides with the folder name `obd/`*: with PyPI `obd` installed, `import obd.obd_decode` resolves to the PyPI package and fails (**V**). The top-level `udsoncan/` folder has the same shadowing effect on the real library (**V**).

## 18. Repository-health findings (defects and mismatches)

| # | Finding | Evidence |
| --- | --- | --- |
| 1 | `DTCHandler.read_dtc` returns **`[]` (false "no codes")** when headers are on (`ATH1`, which its own `connect()` forces): `7E8 06 43 02 01 33 01 34 → []` | **V** |
| 2 | Same parser gives **wrong codes** for CAN replies with the count byte: `43 02 01 33 01 34 → ['P0201','P3301']` (expected `P0133,P0134`) | **V** |
| 3 | `DTCHandler.clear_dtc` treats only `"OK"`/`"Cleared"` as success; a real Mode 04 positive reply is `44` (`7E8 01 44`) → **always "failed"** | **V** |
| 4 | `DTCHandler.connect` and `fetch_live_data` force **`ATSP3` (ISO 9141-2)** → only pre-CAN K-line cars | I |
| 5 | `DTCInterface._read_dtc_logic` → `"\n".join(codes)` on dicts → `TypeError` | I |
| 6 | `mode22_support`: "Dummy parse logic", "convert to fake P-codes", `clear_brand_dtcs` returns `True` even if nothing was cleared | I |
| 7 | `obd_decode.parse_dtcs` handles all the cases above **correctly** (headers, multi-ECU, count 0, services `43/47/4A`) → two competing parsers exist; the correct one is not used by the GUI path | **V** |
| 8 | Emulator package not runnable (`No module named 'obd.__version__'`); README commands `python3 -m obd.elm …` cannot work | **V** |
| 9 | `obd-scan.sh` and `obd-sessions.py list` refer to `scripts/…` paths that do not exist | I |
| 10 | Tk GUI imports `utils.log_manager`, `adapter.*`, `gui.simulator_interface`, `gui.dtc_interface`, `gui.brand_interface`, and `assets/icons/*.png` — none exist | **V**/I |
| 11 | Arduino library needs 4 absent headers; example sketches include differently-named config headers | **V** |
| 12 | `can/isotpdump.c` needs `terminal.h` (absent); `isotprecv.c` needs a newer `linux/can/isotp.h` | **V** |
| 13 | `PID_01_NAMES`: 86 of 255 names are placeholders; Mode 09 `0F` is named `erotan` | **V** |
| 14 | README "gitignored dumps" and `CONTRIBUTING.md` → neither exists | **V** |
| 15 | Mode 06 discovery parser expects the MID echo byte (correct for real ECUs); the emulator's data omits it → 0 MIDs found | **V** |
| 16 | `obd_scan.preflight` is macOS-only (`networksetup`, `ipconfig getifaddr en0`, `route -n get`); returns `None` elsewhere (harmless) | I |
| 17 | Each OBD command costs ≥0.25 s because the reader waits for trailing frames even after the ELM prompt `>` arrived | **V** (`elapsed=320ms`) |

## 19. Security and trust findings

| # | Finding | Severity |
| --- | --- | --- |
| S1 | **`404.html` is a malicious redirector/dropper.** It is a full-screen fake "GitHub — Loading package… Preparing files for download" page (title *GitHub Session*, `<meta name="referrer" content="unsafe-url">`, 301 KB inline base64 image, footer "© 2026 GitHub, Inc."). One inline `<script>` de-obfuscates a URL with XOR keys `41` and `67`, `fetch()`es it, and **`location.replace()`s to the first URL in the reply**; on failure it **injects the remote URL as a `<script>` tag** (remote code execution in the visitor's browser). Decoded target: **`https://finalcut-pro.com/celite.vespid`** — unrelated to VAG diagnostics. If GitHub Pages serves this repo, every broken link becomes a redirect to that host. Decoded by pure arithmetic; never executed or fetched. | **Critical** |
| S2 | README "Download" badge points to `audi-vcds.github.io/vcds-audi-diagnostic-suite/…` — a **different GitHub organisation** from the repo owner (`jumers11-ai`); plus an SEO "Index Phrases" block stuffed with the *VCDS* / *Ross-Tech* trademarks. Classic malware-bait pattern. Link not followed. | High |
| S3 | `adapter_initialization.py`: `echo '<sudo password>' \| sudo -S …` executed with `shell=True` (plaintext password in the process list, shell injection via the MAC string); `main_interface.bind_device` monkey-patches `getpass.getpass`. | High |
| S4 | `README` screenshots (`diagnostic_session.png`, `coding_workbench.png`) are **invented mock-ups** (plain text "VCDS Session – Audi A4 … DTCs: 2 stored" — the second image is the same text under another title); they depict no code in the repo. `logo.png` imitates the VCDS brand. Trademark and honesty risk. | Medium |
| S5 | Emulator TCP server binds all interfaces. | Medium |
| S6 | No `.gitignore`: session dumps containing **VINs** are committed by default. | Medium |
| S7 | Licenses: GPL-3.0 + CC-BY-NC-SA-4.0 + Apache-2.0 + MIT + BSD/GPL-2 mixed; several parts have no license. | Medium |
| S8 | README hot-links an `encrypted-tbn0.gstatic.com` image (tracking beacon / not owned). | Low |

## 20. Reuse classification

| Verdict | Components |
| --- | --- |
| **Reuse as-is (move only)** | `obd_decode`, `obd_pids`, `obd_vehicles` (+ tests), ISO-TP tools `isotpsend`/`isotptun`, DBC, JSON tables, C-header tables, UDS-ID table, KWP1281 sources, opendbc headers, emulator `elm.py`/`elm_interpreter.py`/`obd_message.py`/plugin (repackaged as `elm/`) |
| **Reuse with refactor** | `obd_scan` (split into ELM session / transports / services / CLI, add cancellation + structured errors), `obd-sessions` (extract `SessionStore`), `ActionLogger` (shared log with sinks) |
| **Wrap** | PyPI `udsoncan` (UDS), the emulator (subprocess service), `KLineKWP1281Lib` (reference/spec for a future PC implementation) |
| **Selective rewrite (justified)** | ELM reader (multi-transport, prompt-aware — 17), Mode 04 success detection (3), DTC lookup wiring (1–2), error model |
| **Do not migrate (kept in `legacy/`)** | Tk GUI, `dtc_lookup.DTCHandler` I/O, `live_diagnostic_commands`, `mode22_support` (fabricates data), Linux Bluetooth helpers (insecure), partial `udsoncan` copy (shadows the real library), README mock-ups and VCDS-style logo |
| **Remove** | `404.html` (no functionality; hostile) — recorded here with its indicators |

## 21. Proposed WWDIAG modules (derived from the findings)

Only modules backed by real code or by a stated goal:

| Module | Backed by | Layer |
| --- | --- | --- |
| `core` (errors, safety classes, events, cancellation, context model) | user requirements; patterns in `ActionLogger` | Core |
| `comm` (transports TCP/serial, discovery) | `ElmSession`, `DTCHandler.connect`, `_connect_session` | Communication |
| `protocols.elm327`, `protocols.obd2` (incl. ISO-TP) | `obd_scan`, `obd_decode`, `obd_pids` | Protocols |
| `diagnostics` (identify, scan, live, DTC read/clear) | `obd_scan`, `dtc_lookup` | Diagnostic services |
| `data` (DTC dictionaries, KWP tables, ECU address book, profiles) | `assets/`, `kwp1281/*.h`, `docs/`, `obd_vehicles` | Data |
| `files` (session store, JSON/TXT/LOG/DONE/JSONL) | `write_outputs`, `obd-sessions` | File formats |
| `logging` (shared diagnostic log) | `ActionLogger`, `elm.yaml` | Logging |
| `emulator` (process host + service) | `elm.py` & co. | Test infrastructure |
| `rpc` (JSON-RPC over stdio) | product requirement (UI ↔ engine) | Application boundary |
| `capabilities` registry | this audit | Application |
| C# `Core`, `Infrastructure` (engine client), `Application` (services + view-models), `App` (WPF views) | product requirement | UI |
| **Reserved, not implemented:** `uds` (wrapper of PyPI `udsoncan`), `kwp1281` (PC implementation), `hexv2`/`kkl` hardware, `dbc` signal decoder, coding tools | §23 | FutureModules |

## 22. Functions without an obvious home ("unassigned") and decisions

| Function | Decision |
| --- | --- |
| Vehicle profiles (`obd_vehicles`) | `data` module; profiles stay **data**; a neutral `generic_obd2` profile is added because the shipped defaults are EXEED/Honda |
| Bluetooth pairing/rfcomm binding | Not migrated (Linux-only, insecure); on Windows Bluetooth ELM327 appears as a COM port → serial transport |
| macOS Wi-Fi preflight | Kept in the CLI compat layer only; session JSON keeps the fields `wifi_ssid`, `local_ip` |
| Emulator memory image (`mmap-*.bin`) | Stays with the emulator plugin; documented as the BIN format |
| `ElmCore.cpp/.h` | `native/elm-core-qt/` reference |
| opendbc safety headers/test | `reference/opendbc-safety/`; not part of diagnostics |
| README/marketing assets | `legacy/marketing/` (not referenced) |

## 23. Missing functionality (explicitly **not** implemented)

| Item | Status | Note |
| --- | --- | --- |
| Hex-V2 / Ross-Tech cable support | **FUTURE** | proprietary hardware; no code exists |
| KWP1281 from a PC (KKL cable) | **FUTURE** | spec available in `KLineKWP1281Lib`; no host code |
| UDS through ELM327 headers, UDS session UI | **FUTURE** | primitives exist (udsoncan `BaseConnection`; emulator serves UDS) |
| Mode 22 / DID reads with real parsing | **FUTURE** | current module is a placeholder |
| DBC signal decoding | **FUTURE** | DBC data present; no parser |
| Long-coding compare, PR-code lookup, SVM XOR keys, OBDeleven backup → CSV | **FUTURE** | README "tooling direction" only |
| CSV export | **FUTURE** | no CSV anywhere in the repo |
| VAG vehicle profiles | **FUTURE** | need real expected-ECU data |
| Mode 02 / Mode 06 decoding | **FUTURE** | captured raw today |
| Bluetooth RFCOMM emulator transport | **FUTURE** | absent in emulator 3.0.5 |

## 24. Roadmap (categories)

| Category | Items |
| --- | --- |
| **EXISTING** | OBD-II decode core, ISO-TP reassembly, VIN/DTC decode, session file formats, DTC/UDS-ID/DBC data, `isotpsend`/`isotptun` |
| **EXISTING-NEEDS-REFACTOR** | TCP/serial ELM session, OBD scan + live, session store, logging, emulator packaging, Mode 04, vehicle profiles |
| **PARTIAL** | UDS (PyPI wrapper pending), KWP1281 (MCU only), SocketCAN tools, Mode 02/06 (raw), brand DTC text (data not wired), J2534 |
| **FUTURE** | see §23 |
| **UNKNOWN** | real-hardware behaviour of KWP1281 and J2534 paths; behaviour of the missing `log_manager`; license of unlabeled components |

Delivery stages (each a separate commit group): `analysis → architecture → core → communication → protocols → diagnostics → data → logging/files → emulator → rpc → ui → integration → tests → cleanup`.

## 25. Risks

| Risk | Mitigation |
| --- | --- |
| Licensing (GPL-3.0 / CC-BY-NC-SA / Apache / MIT / none) | Strict directory + process boundaries, `THIRD_PARTY_NOTICES.md`, no code merging across licenses; owner chooses WWDIAG's license |
| C# cannot be compiled in the delivery sandbox | Static checks (tree-sitter syntax, XAML↔ViewModel binding lint), minimal dependencies, explicit "unverified build" statement; engine fully tested |
| No real vehicle/adapter available | Everything verified against the emulator; hardware-specific paths marked `UNKNOWN`/`PARTIAL`, never `EXISTING` |
| Emulator data is Toyota/Yamaha, not VAG | UI labels simulator sessions; no VAG claims from emulator output |
| Write operations on real ECUs | Engine-enforced confirmation tokens, safety classes, audit log; no automatic write paths |
| Mass rewrite temptation | Move/wrap first; rewrite only the items justified in §20, each covered by tests |
| Hostile content in the repo (S1, S2) | Removed/neutralised in a dedicated `security` commit; owner informed |

## 26. Migration plan

| Old path | New location | Method |
| --- | --- | --- |
| `obd/obd_decode.py`, `obd_pids.py` | `engine/wwdiag/protocols/obd2/` | `git mv` + import fixes |
| `obd/obd_vehicles.py` | `engine/wwdiag/data/vehicle_profiles.py` | `git mv` |
| `obd/obd_scan.py` | split → `protocols/elm327`, `comm`, `diagnostics`, `cli` | refactor (behaviour pinned by emulator tests) |
| `obd/obd-sessions.py` | `engine/wwdiag/files/sessions.py` + CLI | refactor |
| `obd/obd-scan.sh` | `tools/obd-scan.sh` | `git mv`, path fixed |
| `obd/elm.py`, `elm_interpreter.py`, `obd_message.py`, `task_ecu_11F1.py`, `elm.yaml`, `elm_setup.py` | `engine/vendor/elm/` (package `elm`) | `git mv` + 3 glue files |
| `obd/dtc_lookup.py`, `live_diagnostic_commands.py`, `mode22_support.py` | `legacy/libre_obd/` | `git mv` (superseded, kept) |
| `obd/app.py`, `main_interface.py`, `dtc_interface.py` | `legacy/libre_gui/` | `git mv` |
| `obd/adapter_connection.py`, `adapter_initialization.py` | `legacy/libre_adapter/` | `git mv` |
| `obd/ElmCore.*` | `native/elm-core-qt/` | `git mv` |
| `obd/requirements.txt` | `engine/requirements.txt` (split) | rewrite |
| `udsoncan/*` | `legacy/udsoncan_partial/`; tests → `tests/legacy/udsoncan/` | `git mv` (removes the shadowing) |
| `kwp1281/` | `native/kwp1281/` | `git mv` |
| `can/` | `native/can-utils-isotp/` | `git mv` |
| `vag/vw_pq.dbc` | `data/can/vw_pq.dbc` | `git mv` |
| `vag/*.h`, `pyproject.toml`, test | `reference/opendbc-safety/`; test → `tests/legacy/opendbc/` | `git mv` |
| `assets/*.json` | `data/dtc/` | `git mv` |
| `assets/*.svg` | `data/icons/` | `git mv` |
| `docs/vag_uds_can_ids.md` | unchanged (data source of the ECU address book) | — |
| `logo.png`, `diagnostic_session.png`, `coding_workbench.png` | `legacy/marketing/` | `git mv` |
| `404.html` | **removed** (commit `security:`) | `git rm` — original stays in history (`e3bd623`) |
| `README.md` | rewritten at the end to describe only the real state | rewrite |

---

## Appendix A — How the findings were verified

All commands ran in a scratch copy under `/tmp` (the audited tree was not modified).

1. **Syntax / import probes:** `ast.parse` on all 35 `.py` files (all OK); `importlib.import_module` per module in three environments (declared requirements only; full; full without PyPI `obd`).
2. **Emulator packaging:** repo files copied unchanged into an `elm/` package + three glue files (`__version__.py`, `__init__.py`, `__main__.py`); started as a library (`with Elm(net_port=…)`), TCP and pty.
3. **End-to-end scan:** `python obd/obd_scan.py --host 127.0.0.1 --port 35000 --vehicle exeed_vx …` → exit 0, 76 commands, JSON/TXT/LOG/DONE/index/archive written; then `--live --pids 0C,0D,05,0F` with SIGINT; then `obd-sessions.py list` and `compare`.
4. **Serial path:** `DTCHandler(port=<emulator pty>)` → `connect()`, `03`, plus offline parser probes (findings 1–3).
5. **Upstream comparison:** `pip download --no-binary` of `ELM327-emulator` 2.1.0–4.0.0 and `udsoncan` 1.22–1.26.1, `diff` after CRLF normalisation; `git clone --depth 1` of `KLineKWP1281Lib` for its license.
6. **Data:** JSON parsing, key validation, overlap statistics; regex parse of C-header tables and the UDS-ID Markdown table; DBC message/signal counts.
7. **C tools:** `gcc -Wall -I.` per tool.
8. **Tests:** `pytest` on both existing test files, with and without PyPI `udsoncan`.
9. **`404.html`:** read as text only; the XOR strings were decoded arithmetically; nothing was opened in a browser or fetched.
