"""DTC text dictionary over every table that exists in the repository.

Sources (see audit §8; files are under data/dtc and native/kwp1281): ``audi`` (539 codes), ``volkswagen`` (191), ``generic`` (38, P0001-P0038),
``vag_obd`` (4 571 VAG OBD-style codes) and ``vag_kwp`` (4 825 KWP1281 fault codes), plus 83
elaboration strings.  Audi and Volkswagen word 182 of their 190 shared codes differently, so a
lookup returns **all** candidates with their source instead of silently picking one.
"""

from __future__ import annotations

import json
import re
import threading
from dataclasses import dataclass
from pathlib import Path

from . import c_header_tables as ch
from . import paths

_OBD_CODE = re.compile(r"^([PCBU])([0-3])([0-9A-F]{3})$")

SOURCE_LABELS = {
    "audi": "Audi (P1xxx, data/dtc/audi_dtc.json)",
    "volkswagen": "Volkswagen (P1xxx, data/dtc/volkswagen_dtc.json)",
    "vag_obd": "VAG OBD-style table (KLineKWP1281Lib)",
    "generic": "Generic (data/dtc/dtc_db.json, P0001-P0038 only)",
    "vag_kwp": "VAG KWP1281 fault codes (KLineKWP1281Lib)",
}
_LOOKUP_ORDER = ("audi", "volkswagen", "vag_obd", "generic")


def code_to_int(code: str) -> int | None:
    m = _OBD_CODE.match(code.strip().upper())
    if not m:
        return None
    return ("PCBU".index(m.group(1)) << 14) | (int(m.group(2)) << 12) | int(m.group(3), 16)


def int_to_code(value: int) -> str:
    return f"{'PCBU'[(value >> 14) & 3]}{(value >> 12) & 3}{value & 0xFFF:03X}"


@dataclass(frozen=True)
class DtcText:
    code: str
    text: str
    source: str

    def to_dict(self) -> dict[str, str]:
        return {"code": self.code, "text": self.text, "source": self.source, "source_label": SOURCE_LABELS[self.source]}


class DtcDictionary:
    def __init__(self, json_dir: Path | None = None, kwp_dir: Path | None = None) -> None:
        self._json_dir = json_dir
        self._kwp_dir = kwp_dir
        self._lock = threading.Lock()
        self._loaded = False
        self._obd: dict[str, dict[str, str]] = {}      # source -> {"P1102": text}
        self._kwp: dict[int, str] = {}
        self._elaboration: list[str] = []
        self.unavailable: dict[str, str] = {}

    # -- loading -----------------------------------------------------------------------------
    def load(self) -> "DtcDictionary":
        with self._lock:
            if self._loaded:
                return self
            jd = self._json_dir or paths.dtc_json_dir()
            kd = self._kwp_dir or paths.kwp_tables_dir()
            self._read_json("audi", jd / "audi_dtc.json", nested="dtcs")
            self._read_json("volkswagen", jd / "volkswagen_dtc.json", nested="dtcs")
            self._read_json("generic", jd / "dtc_db.json")
            self._read_header("vag_obd", kd / "OBD_fault_code_description_EN.h")
            self._read_header("vag_kwp", kd / "fault_code_description_EN.h")
            try:
                self._elaboration = ch.read_indexed_table(kd / "fault_code_elaboration_EN.h")
            except OSError as exc:
                self.unavailable["elaboration"] = str(exc)
            self._loaded = True
        return self

    def _read_json(self, source: str, path: Path, nested: str | None = None) -> None:
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            self._obd[source] = {k.upper(): str(v) for k, v in (data[nested] if nested else data).items()}
        except (OSError, ValueError, KeyError) as exc:
            self._obd[source] = {}
            self.unavailable[source] = f"{path}: {exc}"

    def _read_header(self, source: str, path: Path) -> None:
        try:
            table = ch.read_code_table(path)
        except OSError as exc:
            table = {}
            self.unavailable[source] = f"{path}: {exc}"
        if source == "vag_kwp":
            self._kwp = table
        else:
            self._obd[source] = {int_to_code(k): v for k, v in table.items()}

    # -- queries -----------------------------------------------------------------------------
    def lookup(self, code: str, brands: list[str] | None = None) -> list[DtcText]:
        """Every known text for an OBD-style code such as ``P1102`` (brand tables first)."""
        self.load()
        code = code.strip().upper()
        wanted = set(brands) if brands else None
        found = []
        for source in _LOOKUP_ORDER:
            if wanted is not None and source in ("audi", "volkswagen") and source not in wanted:
                continue
            text = self._obd.get(source, {}).get(code)
            if text:
                found.append(DtcText(code, text, source))
        return found

    def lookup_kwp(self, code: int) -> DtcText | None:
        self.load()
        text = self._kwp.get(code)
        return DtcText(f"{code:05d}", text, "vag_kwp") if text else None

    def elaboration(self, index: int) -> str | None:
        self.load()
        return self._elaboration[index] if 0 <= index < len(self._elaboration) else None

    def search(self, query: str, source: str | None = None, limit: int = 100) -> list[DtcText]:
        self.load()
        q = query.strip().lower()
        if not q:
            return []
        sources = [source] if source else [*_LOOKUP_ORDER, "vag_kwp"]
        out: list[DtcText] = []
        for src in sources:
            if src == "vag_kwp":
                items = ((f"{k:05d}", v) for k, v in sorted(self._kwp.items()))
            else:
                items = sorted(self._obd.get(src, {}).items())
            for code, text in items:
                if q in code.lower() or q in text.lower():
                    out.append(DtcText(code, text, src))
                    if len(out) >= limit:
                        return out
        return out

    def stats(self) -> dict[str, dict[str, object]]:
        self.load()
        stats: dict[str, dict[str, object]] = {}
        for src in (*_LOOKUP_ORDER, "vag_kwp"):
            n = len(self._kwp) if src == "vag_kwp" else len(self._obd.get(src, {}))
            stats[src] = {"entries": n, "label": SOURCE_LABELS[src], "available": src not in self.unavailable}
        stats["elaboration"] = {"entries": len(self._elaboration), "label": "Fault elaboration texts", "available": "elaboration" not in self.unavailable}
        return stats
