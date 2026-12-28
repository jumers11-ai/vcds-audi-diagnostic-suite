# legacy/

Code that was **kept but not migrated** into WWDIAG. Nothing here is imported by the engine or the desktop app. Each folder says why.

| Folder | What it is | Why it is not migrated |
| --- | --- | --- |
| `libre_gui/` | Tk GUI "Libre Diagnostic" (`app.py`, `main_interface.py`, `dtc_interface.py`) | Cannot start: imports `utils.log_manager`, `adapter.*`, `gui.*` that do not exist. Its flows (simulation mode, connect, live data, DTC read/clear, brand diagnostics, logging opt-in) are re-created as WWDIAG pages. |
| `libre_obd/` | `dtc_lookup.py`, `live_diagnostic_commands.py`, `mode22_support.py` | `DTCHandler` returns an empty list when headers are on and never detects a successful Mode 04; `live_diagnostic_commands` cannot import; `mode22_support` fabricates results (`clear_brand_dtcs` always returns `True`). Superseded by tested engine services. |
| `libre_adapter/` | Linux Bluetooth scan/bind helpers | Linux-only and passes the sudo password through a shell (`echo … \| sudo -S` with `shell=True`). On Windows a paired ELM327 is a COM port and is handled by the serial transport. |
| `udsoncan_partial/` | 15 of ≈54 modules of python-udsoncan, flattened | Not importable, and a top-level `udsoncan/` folder shadows the real PyPI package. Real UDS use goes through `pip install udsoncan`. |
| `marketing/` | `logo.png`, `diagnostic_session.png`, `coding_workbench.png` | The two "screenshots" are invented mock-ups (they depict no code in this repository); the logo imitates the VCDS brand. Not used by WWDIAG. |

Original paths and the reasoning are listed in `docs/wwdiag/00-repository-audit.md` §20 and §26.
