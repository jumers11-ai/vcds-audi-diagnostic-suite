# Third-party notices

WWDIAG's own new code (`engine/wwdiag/`, `desktop/`, `tests/engine`, `tests/desktop`, `docs/wwdiag/`) is **not yet licensed**: the repository has no LICENSE file and the choice belongs to the repository owner. The components below keep the licences of their upstream projects; they are stored in separate directories, and the ELM327 emulator additionally runs as a **separate process** so that no licence terms are merged into other code.

| Location | Component | Upstream | Licence | How WWDIAG uses it |
| --- | --- | --- | --- | --- |
| `engine/vendor/elm/` | ELM327-emulator 3.0.5 (`obd_message.py` locally modified, three glue files added) | https://github.com/Ircama/ELM327-emulator | **CC-BY-NC-SA-4.0** (attribution, **non-commercial**, share-alike) | Started as a child process by `wwdiag.emulator` for simulation and tests |
| `native/kwp1281/KLineKWP1281Lib.*`, `fault_code_*_EN.h`, `*.ino`, config headers | KLineKWP1281Lib 2.2.1 by domnulvlad | https://github.com/domnulvlad/KLineKWP1281Lib | **GPL-3.0** (upstream `LICENSE.md`; not shipped in the imported snapshot) | Reference source; the three `*_EN.h` string tables are **read** by `wwdiag.data` (data lookup only) |
| `native/kwp1281/kw1281.{c,h}`, `kw1281_main.c`, `CMakeLists.txt` | kw1281-diag, © 2021 Jonathan Klamroth | (as named in file headers) | **Apache-2.0** | Reference source |
| `native/can-utils-isotp/` | can-utils / linux-can ISO-TP tools | https://github.com/linux-can/can-utils | **BSD-3-Clause OR GPL-2.0** | Reference / Linux bench tools |
| `legacy/udsoncan_partial/`, `tests/legacy/udsoncan/` | python-udsoncan (partial snapshot ≈1.26) | https://github.com/pylessard/python-udsoncan | **MIT** | Kept for reference; real use goes through the PyPI package |
| `reference/opendbc-safety/`, `data/can/vw_pq.dbc`, `tests/legacy/opendbc/` | opendbc | https://github.com/commaai/opendbc | **MIT** | Reference / data |
| `engine/wwdiag/protocols/obd2/`, `engine/wwdiag/data/vehicle_profiles.py`, `engine/wwdiag/files/sessions.py`, `engine/wwdiag/cli/obd_scan.py`, `tools/obd-scan.sh`, `legacy/libre_*` | "OBDscanner" and "libre-automotive-diagnostic" as named in the original README | not located | **none stated** | Moved and refactored; provenance and licence **unverified** — resolve before publishing |
| `docs/vag_uds_can_ids.md` | community table "extracted from ODIS" | as named in the original README | none stated | Data source of the ECU address book |
| `data/dtc/*.json` | DTC tables | unknown | none stated | Data |
| `data/icons/*.svg` | icon set (Tabler-style metadata) | unknown | likely MIT (unverified) | Data |

Modifications to third-party files made by WWDIAG: **none of the vendored files were edited** during relocation (`git` records them as 100 % renames). Files added next to the emulator: `__init__.py`, `__version__.py`, `__main__.py`, `plugins/__init__.py`.

The removed `404.html` and the README mock-up images (`legacy/marketing/`) are not third-party components; see `docs/wwdiag/00-repository-audit.md` (S1, S4).
