"""ECU address book parsed from ``docs/vag_uds_can_ids.md`` (the Markdown file stays the single source)."""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

from . import paths

_ROW = re.compile(r"^\|\s*([^|]+?)\s*\|\s*(0x[0-9A-Fa-f]{3}(?:/0x[0-9A-Fa-f]{3})*)\s*\|\s*(0x[0-9A-Fa-f]{3}(?:/0x[0-9A-Fa-f]{3})*)\s*\|\s*$")


@dataclass(frozen=True)
class EcuAddress:
    name: str                       # ASAM data-set identifier as published (e.g. LL_EnginContrModul1UDS)
    request_ids: tuple[int, ...]
    response_ids: tuple[int, ...]

    def to_dict(self) -> dict[str, object]:
        return {
            "name": self.name,
            "request_ids": [f"0x{i:03X}" for i in self.request_ids],
            "response_ids": [f"0x{i:03X}" for i in self.response_ids],
        }


def parse_table(text: str) -> list[EcuAddress]:
    rows: list[EcuAddress] = []
    for line in text.splitlines():
        m = _ROW.match(line)
        if not m or m.group(1) == "Component":
            continue
        req = tuple(int(x, 16) for x in m.group(2).split("/"))
        resp = tuple(int(x, 16) for x in m.group(3).split("/"))
        rows.append(EcuAddress(m.group(1), req, resp))
    return rows


class EcuAddressBook:
    def __init__(self, path: Path | None = None) -> None:
        self._path = path
        self._rows: list[EcuAddress] | None = None

    @property
    def rows(self) -> list[EcuAddress]:
        if self._rows is None:
            self._rows = parse_table((self._path or paths.uds_ids_file()).read_text(encoding="utf-8"))
        return self._rows

    def by_response_id(self, can_id: int) -> list[EcuAddress]:
        return [r for r in self.rows if can_id in r.response_ids]

    def by_request_id(self, can_id: int) -> list[EcuAddress]:
        return [r for r in self.rows if can_id in r.request_ids]

    def search(self, query: str) -> list[EcuAddress]:
        q = query.strip().lower()
        return [r for r in self.rows if not q or q in r.name.lower() or any(q in f"{i:03x}" for i in (*r.request_ids, *r.response_ids))]
