# WWDIAG Mobile — Android

Native Android client (Kotlin + Jetpack Compose) that talks to an ELM327-class
adapter directly, without the Python engine. It is the mobile sibling of
`desktop/`: where the desktop app drives the engine over JSON-RPC, this app
implements the adapter session on-device, because a phone in a workshop has no
Python runtime.

## Screens

| Screen | What it does |
| --- | --- |
| Connect | Bluetooth SPP or Wi-Fi TCP, brand selection (Audi / VW / generic) |
| Live | Mode 01 PID polling, adapter voltage via `ATRV`, VIN via `0902` |
| Faults | Mode 03/07 scan, DTC descriptions from the bundled tables, Mode 04 clear behind a confirmation dialog |
| Modules | 90 VAG modules from the CAN-ID table, per-module UDS `19 02 08` scan |
| Terminal | Raw AT/OBD commands with the adapter's replies |

## Where the logic comes from

The protocol behaviour is ported from code already in this repository, not
invented:

| Android file | Ported from |
| --- | --- |
| `Elm327.kt` | `engine/wwdiag/protocols/elm327/` — init sequence `ATZ, ATE0, ATL0, ATS0, ATH1`, protocol fallback `ATSP6 → ATSP7 → ATSP0`, no-data markers |
| `ObdPids.kt` | `engine/wwdiag/protocols/obd2/pids.py` and `decode.py` — Mode 01 PID names and formulas |
| `Dtc.kt` | `legacy/udsoncan_partial/ReadDTCInformation.py` — UDS `19 02` record layout, status bits, NRC names |
| `Transport.kt` | `engine/wwdiag/comm/` — the TCP/serial transport split, here as Bluetooth SPP and TCP |
| `VagModules.kt` | `docs/vag_uds_can_ids.md` via `app/src/main/assets/vag_uds_modules.json` |

DTC text tables under `app/src/main/assets/` are copies of `data/dtc/*.json`.
They are copied rather than referenced because an APK has to carry its assets;
regenerate them from `data/dtc/` when those tables change.

## Build

```bash
cd mobile
./gradlew :app:assembleDebug     # app/build/outputs/apk/debug/app-debug.apk
./gradlew :app:assembleRelease   # unsigned release
```

CI: `.github/workflows/build-apk.yml` in the repository root. It runs on pushes
that touch `mobile/**` and on manual `workflow_dispatch`, and uploads the APKs as
build artifacts.

Release signing turns on when the `KEYSTORE_B64`, `KEYSTORE_PASSWORD`,
`KEY_ALIAS` and `KEY_PASSWORD` secrets exist. Without them the workflow still
builds, and the release APK stays unsigned.

## Requirements

- minSdk 24, targetSdk 34, JDK 17
- An ELM327 adapter: Bluetooth paired in Android settings, or Wi-Fi (default
  `192.168.0.10:35000`, matching the engine's default)

## Safety

Mode 04 erases stored codes together with readiness monitors and freeze-frame
data — the dialog says so before it runs. Raw terminal commands go straight to
the ECU; coding strings that have not been verified for module, byte length and
checksum do not belong there.

Session logs are JSONL in app-private storage. Nothing is uploaded.
