"""Reader for the C string tables of KLineKWP1281Lib (``const char NAME[] PROGMEM = "..." "...";``).

The headers are the single source of truth; nothing is copied into another format.  Handles what
the real files use: adjacent literal concatenation (``"32" "\\xB0" "F (0"``), ``\\xNN`` escapes
(decoded as Windows-1252: ``\\x92`` = ’, ``\\x96`` = –), ``\\'``, ``\\"``.
"""

from __future__ import annotations

import re
from pathlib import Path

_DECL = re.compile(r'const\s+char\s+(\w+)\s*\[\]\s*PROGMEM\s*=\s*((?:"(?:[^"\\]|\\.)*"\s*)+);', re.S)
_LIT = re.compile(r'"((?:[^"\\]|\\.)*)"', re.S)
_ROW = re.compile(r"\{\s*(0x[0-9A-Fa-f]+)\s*,\s*(\w+)\s*\}")
_SIMPLE = {"n": b"\n", "t": b"\t", "r": b"\r", "\\": b"\\", '"': b'"', "'": b"'", "0": b"\x00", "a": b"\x07", "b": b"\x08"}


def _literal_bytes(body: str) -> bytes:
    out = bytearray()
    i = 0
    while i < len(body):
        ch = body[i]
        if ch != "\\":
            out += ch.encode("utf-8")
            i += 1
            continue
        nxt = body[i + 1]
        if nxt == "x":
            j = i + 2
            while j < len(body) and j < i + 4 and body[j] in "0123456789abcdefABCDEF":
                j += 1
            out.append(int(body[i + 2:j], 16) & 0xFF)
            i = j
        else:
            out += _SIMPLE.get(nxt, nxt.encode("utf-8"))
            i += 2
    return bytes(out)


def parse_strings(text: str) -> dict[str, str]:
    """All ``const char NAME[] PROGMEM = "…";`` declarations -> ``{NAME: text}``."""
    result: dict[str, str] = {}
    for name, literals in _DECL.findall(text):
        raw = b"".join(_literal_bytes(m) for m in _LIT.findall(literals))
        result[name] = raw.decode("cp1252", errors="replace")
    return result


def parse_code_table(text: str, strings: dict[str, str]) -> dict[int, str]:
    """``{0xCODE, NAME}`` rows -> ``{code: text}`` (rows whose name is unknown are skipped)."""
    return {int(code, 16): strings[name] for code, name in _ROW.findall(text) if name in strings}


def read_code_table(path: Path) -> dict[int, str]:
    text = path.read_text(encoding="ascii", errors="replace")
    return parse_code_table(text, parse_strings(text))


def read_indexed_table(path: Path) -> list[str]:
    """Array of names (``fault_elaboration_table``) -> list of texts in array order."""
    text = path.read_text(encoding="ascii", errors="replace")
    strings = parse_strings(text)
    match = re.search(r"\[\]\s*PROGMEM\s*=\s*\{(.*?)\};", text.split("fault_elaboration_table", 1)[-1], re.S)
    if not match:
        return list(strings.values())
    return [strings[n] for n in re.findall(r"\b(\w+)\b", match.group(1)) if n in strings]
