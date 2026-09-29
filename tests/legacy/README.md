# tests/legacy/

The two test files that existed in the imported repository, kept and runnable.

| Test | State in the audited repository | Now |
| --- | --- | --- |
| `udsoncan/test_connection.py` (unmodified, CRLF) | collection error: partial `udsoncan` copy; even with the PyPI package it needed `test.UdsTest`, which upstream does not ship either | runs against `pip install udsoncan` with a 6-line `test/UdsTest.py` shim: **8 pass**, 6 skip (optional dependencies), the 2 SocketCAN-only tests skip on machines without `can-isotp`/`vcan0` (reason shown) |
| `opendbc/test_volkswagen_mqb.py` (unmodified) | collection error: needs `numpy`, `opendbc`, compiled `libsafety` | runs only where those exist; otherwise `test_availability.py` reports a visible skip with the reason |

Install for the udsoncan test: `pip install -r engine/requirements-dev.txt python-can can-isotp`.
