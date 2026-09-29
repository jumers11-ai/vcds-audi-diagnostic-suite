import importlib.util

import pytest


def test_opendbc_vw_mqb_safety_suite():
    missing = [m for m in ("numpy", "opendbc") if importlib.util.find_spec(m) is None]
    if missing:
        pytest.skip(
            f"test_volkswagen_mqb.py (imported from opendbc) needs {', '.join(missing)} and a compiled libsafety; "
            "it tests the openpilot safety headers in reference/opendbc-safety, not diagnostics"
        )
