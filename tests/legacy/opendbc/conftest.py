"""opendbc's VW MQB *safety* test (openpilot steering/ACC limits) needs the rest of opendbc and a compiled libsafety."""

import importlib.util

_MISSING = [m for m in ("numpy", "opendbc") if importlib.util.find_spec(m) is None]
# Do not let the original file fail at collection; test_availability.py reports the skip with its reason.
collect_ignore = ["test_volkswagen_mqb.py"] if _MISSING else []
