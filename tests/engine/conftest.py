"""Test configuration: make the `engine/` package importable without installing it."""

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
for extra in (ROOT / "engine", Path(__file__).resolve().parent):
    if str(extra) not in sys.path:
        sys.path.insert(0, str(extra))


import pytest  # noqa: E402


def pytest_configure(config):
    config.addinivalue_line("markers", "integration: needs the ELM327 emulator subprocess (runs offline, no car needed)")


@pytest.fixture()
def emulator_car():
    """A fresh emulator process (scenario `car`) on a free loopback port — no car, no adapter needed.

    One process per test: the emulator cycles through alternative answers (e.g. several VINs) by request
    count, so a shared process would make exact-value assertions depend on test order. It starts in ~0.2 s.
    """
    pytest.importorskip("yaml", reason="the emulator needs pyyaml")
    from wwdiag.emulator.service import EmulatorService
    service = EmulatorService()
    info = service.start("car")
    yield info
    service.stop()
