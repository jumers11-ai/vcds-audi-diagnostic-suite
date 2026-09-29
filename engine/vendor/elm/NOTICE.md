# ELM327-emulator (vendored)

* Upstream: https://github.com/Ircama/ELM327-emulator — © Ircama 2021
* Licence: **CC-BY-NC-SA-4.0** (https://creativecommons.org/licenses/by-nc-sa/4.0/) — attribution, **non-commercial use only**, share-alike.
* Version: 3.0.5 (`elm.py`, `interpreter.py` are byte-identical to the upstream release; `plugins/task_ecu_11F1.py` and `elm.yaml` too).
* Changes: `obd_message.py` differs from 3.0.5 (dynamic PID-bitmap generation for multi-range discovery, type hints, two changed responses) — it was already modified when this repository was audited.
* Added by WWDIAG: `__init__.py`, `__version__.py`, `__main__.py`, `plugins/__init__.py` (packaging glue so the files can run as the `elm` package).
* `upstream_setup.py` is upstream's `setup.py`, kept as a reference for licence metadata; it is not executed.
* WWDIAG never imports this package into its own process; it is launched as a child process by `wwdiag.emulator`.
