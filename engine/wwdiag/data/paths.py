"""Locations of reference data and of user data.

Development layout: the repository root holds ``data/``, ``native/`` and ``docs/``.  An installed
copy points ``WWDIAG_ROOT`` at a directory with the same layout.  User data (sessions, logs) lives
under ``WWDIAG_HOME`` (default ``~/WWDIAG``) and is never inside the repository.
"""

from __future__ import annotations

import os
from pathlib import Path

from ..core.errors import WwdiagError


def repo_root() -> Path:
    env = os.environ.get("WWDIAG_ROOT")
    if env:
        return Path(env).expanduser().resolve()
    for parent in Path(__file__).resolve().parents:
        if (parent / "data" / "dtc" / "dtc_db.json").exists():
            return parent
    raise WwdiagError("E_DATA_UNAVAILABLE", what="The WWDIAG data folder was not found.",
                      reason="Neither the repository layout nor WWDIAG_ROOT could be located.")


def dtc_json_dir() -> Path:
    return repo_root() / "data" / "dtc"


def kwp_tables_dir() -> Path:
    return repo_root() / "native" / "kwp1281"


def uds_ids_file() -> Path:
    return repo_root() / "docs" / "vag_uds_can_ids.md"


def vendor_dir() -> Path:
    return Path(__file__).resolve().parents[2] / "vendor"


def user_home() -> Path:
    env = os.environ.get("WWDIAG_HOME")
    return Path(env).expanduser() if env else Path.home() / "WWDIAG"


def dumps_root(override: str | os.PathLike[str] | None = None) -> Path:
    """Where session files go (same directory name the original scripts used: ``obd-dumps``)."""
    return Path(override).expanduser() if override else user_home() / "obd-dumps"
