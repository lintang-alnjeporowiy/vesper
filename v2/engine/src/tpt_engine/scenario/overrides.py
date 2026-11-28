"""Override parameter skenario atas kasus (Tahap 10).

Jalur = field dipisah titik; elemen list dipilih dengan `[kunci]` (dicocokkan ke field id / code / key / tariff_class,
atau indeks bila angka), `[*]` = semua elemen list / nilai dict. Mode: `set` (ganti), `scale` (× nilai), `add`
(+ nilai). Wildcard melewati elemen yang tidak punya field itu (mis. flow rasio tanpa growth_rate); jalur yang tidak
cocok sama sekali → `OverrideError`. Hasil divalidasi ulang lewat `Case.model_validate` sehingga integritas kasus
(`_integrity`) tetap berlaku.
"""

from __future__ import annotations

import re
from collections.abc import Iterator
from dataclasses import dataclass
from typing import Any

from pydantic import ValidationError

from ..domain.case import Case, Override

KEYS = ("id", "code", "key", "tariff_class")
_SEG = re.compile(r"^([A-Za-z_][A-Za-z0-9_]*)((?:\[[^\]]*\])*)$")


class OverrideError(ValueError):
    """Jalur override tidak cocok / nilai tidak valid / kasus hasil tidak lolos validasi."""


@dataclass
class Change:
    """Satu nilai yang berubah: jalur konkret (field & indeks list / kunci dict), nilai lama & baru."""

    path: list[str | int]
    old: Any
    new: Any
    label: str


def parse(path: str) -> list[tuple[str, list[str]]]:
    out = []
    for part in path.split("."):
        m = _SEG.match(part.strip())
        if not m:
            raise OverrideError(f"jalur '{path}': bagian '{part}' tidak valid")
        out.append((m.group(1), re.findall(r"\[([^\]]*)\]", m.group(2))))
    if not out:
        raise OverrideError("jalur kosong")
    return out


def _select(node: Any, sel: str, trail: list[str | int], path: str) -> Iterator[tuple[Any, str | int]]:
    if isinstance(node, list):
        if sel == "*":
            yield from ((node, i) for i in range(len(node)))
            return
        hits = [i for i, x in enumerate(node) if isinstance(x, dict) and any(x.get(k) == sel for k in KEYS)]
        if not hits and sel.lstrip("-").isdigit() and -len(node) <= int(sel) < len(node):
            hits = [int(sel) % len(node)]
        if not hits:
            raise OverrideError(f"jalur '{path}': elemen '{sel}' tidak ada di {'.'.join(map(str, trail))}")
        yield from ((node, i) for i in hits)
    elif isinstance(node, dict):
        if sel == "*":
            yield from ((node, k) for k in list(node))
            return
        if sel not in node:
            raise OverrideError(f"jalur '{path}': kunci '{sel}' tidak ada di {'.'.join(map(str, trail))}")
        yield node, sel
    else:
        raise OverrideError(f"jalur '{path}': {'.'.join(map(str, trail))} bukan list/dict")


def resolve(data: dict, path: str) -> list[tuple[Any, str | int, list[str | int]]]:
    """Semua (wadah, kunci, jalur konkret) yang ditunjuk jalur."""
    segs = parse(path)
    out: list[tuple[Any, str | int, list[str | int]]] = []

    def walk(node: Any, i: int, trail: list[str | int], wild: bool) -> None:
        field, sels = segs[i]
        if not isinstance(node, dict) or field not in node:
            if wild:
                return
            raise OverrideError(f"jalur '{path}': field '{field}' tidak ada di {'.'.join(map(str, trail)) or 'kasus'}")
        last = i == len(segs) - 1
        cur: list[tuple[Any, str | int, list[str | int], bool]] = [(node, field, [*trail, field], wild)]
        for sel in sels:
            nxt = []
            for parent, key, tr, w in cur:
                for p2, k2 in _select(parent[key], sel, tr, path):
                    nxt.append((p2, k2, [*tr, k2], w or sel == "*"))
            cur = nxt
        for parent, key, tr, w in cur:
            if last:
                out.append((parent, key, tr))
            else:
                walk(parent[key], i + 1, tr, w)

    walk(data, 0, [], False)
    if not out:
        raise OverrideError(f"jalur '{path}' tidak cocok dengan field mana pun")
    return out


def _new_value(old: Any, ov: Override) -> Any:
    if ov.mode == "set":
        return ov.value
    if old is None:
        return None  # field opsional kosong tidak diskalakan
    if isinstance(old, bool) or not isinstance(old, int | float) or not isinstance(ov.value, int | float):
        raise OverrideError(f"jalur '{ov.path}': mode {ov.mode} butuh angka (nilai {old!r})")
    v = old * ov.value if ov.mode == "scale" else old + ov.value
    return round(v) if isinstance(old, int) else float(v)


def apply_overrides(data: dict, overrides: list[Override]) -> list[Change]:
    """Terapkan override ke dict kasus (di tempat); kembalikan daftar perubahan konkret."""
    changes: list[Change] = []
    for ov in overrides:
        for parent, key, tr in resolve(data, ov.path):
            old = parent[key]
            new = _new_value(old, ov)
            if new != old:
                parent[key] = new
                changes.append(Change(tr, old, new, ov.label or ov.path))
    return changes


def apply_to_case(case: Case, overrides: list[Override]) -> tuple[Case, list[Change]]:
    """Kasus baru dengan override diterapkan (divalidasi ulang) + perubahan konkret."""
    if not overrides:
        return case, []
    data = case.model_dump()
    changes = apply_overrides(data, overrides)
    try:
        return Case.model_validate(data), changes
    except (ValidationError, ValueError) as e:
        raise OverrideError(f"kasus hasil override tidak valid: {str(e).splitlines()[0]} — {e}") from e


def merge_changes(first: list[Change], second: list[Change]) -> list[Change]:
    """Perubahan berantai relatif ke kasus asal: nilai lama dari perubahan pertama, nilai baru dari yang terakhir."""
    by: dict[tuple, Change] = {}
    for c in [*first, *second]:
        k = tuple(c.path)
        if k in by:
            by[k] = Change(c.path, by[k].old, c.new, c.label)
        else:
            by[k] = c
    return [c for c in by.values() if c.old != c.new]
