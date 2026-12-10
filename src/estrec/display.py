# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Ted Matherly and the estrec contributors
"""Records and collections that print as a summary, not as their JSON.

`Record` and `Collection` are `dict` subclasses: everything that takes a record takes them,
`json.dumps` writes them as before, and indexing, `.get`, `==` and copying work as for any
dict. Only how they print changes: a record prints the `estrec show` detail view, a collection
its header and a side-by-side table of its members. `dict(rec)` or `rec.json()` gives the
JSON when you want it.

The package's public functions (`new_record`, `read`, `write`, `prepare`, `from_pyfixest`,
`new_collection`, `read_collection`, ...) return these; `Record(d)` or `Collection(d)` wraps
a dict you built yourself."""

from __future__ import annotations

import functools
from collections.abc import Callable
from typing import Any


def _safe(render: Callable[[], str], fallback: Callable[[], str]) -> str:
    # printing must never fail: a record too odd to summarize prints as its dict
    try:
        return render()
    except Exception:  # noqa: BLE001
        return fallback()


class _Printable(dict):
    __slots__ = ()

    def _summary(self) -> str:  # pragma: no cover - overridden
        raise NotImplementedError

    def __repr__(self) -> str:
        return _safe(self._summary, lambda: dict.__repr__(self))

    __str__ = __repr__

    def _repr_pretty_(self, p, cycle) -> None:  # IPython and Jupyter
        p.text(repr(self))

    def json(self, indent: int | None = 1) -> str:
        """The JSON text, as a file would hold it (non-finite numbers encoded)."""
        from .records import _dumps

        return _dumps(self, indent)


class Record(_Printable):
    """An estrec record (a dict) that prints as `estrec show` does."""

    __slots__ = ()

    def _summary(self) -> str:
        from .show import show_record

        return show_record(self)


class Collection(_Printable):
    """An estrec collection (a dict) that prints its header and a table of its members."""

    __slots__ = ()

    def _summary(self) -> str:
        from .show import show_table

        meta = self.get("meta") or {}
        members = self.get("members") or []
        head = "estrec collection" + (f": {meta['title']}" if meta.get("title") else "")
        bits = [f"kind {meta.get('kind', '?')}", f"{len(members)} member{'s' * (len(members) != 1)}"]
        level = (
            (meta.get("disclosure") or {}).get("level") if isinstance(meta.get("disclosure"), dict) else None
        )
        if level is not None:
            bits.append(f"level {level}")
        pub = self.get("publication") or {}
        cite = pub.get("citation") if isinstance(pub, dict) else None
        if isinstance(cite, dict) and cite.get("title"):
            bits.append(f"cites {cite['title']!r}")
        out = [head, "  " + "; ".join(bits)]
        named = []
        for i, m in enumerate(members):
            rec = m.get("record") if isinstance(m, dict) else None
            if isinstance(rec, dict):
                named.append((str(m.get("label") or m.get("id") or i + 1), rec))
        if named:
            out += ["", show_table(named)]
        if len(named) < len(members):
            out.append(f"  ({len(members) - len(named)} members in a members file, not shown)")
        return "\n".join(out)


def as_record(x: Any) -> Any:
    """`x` as a Record if it is a dict (a record), else unchanged."""
    return Record(x) if isinstance(x, dict) and not isinstance(x, Record) else x


def as_collection(x: Any) -> Any:
    """`x` as a Collection if it is a dict, else unchanged."""
    return Collection(x) if isinstance(x, dict) and not isinstance(x, Collection) else x


def as_any(x: Any) -> Any:
    """A Collection for a collection, a Record for a record; dicts of records (from
    `from_pyfixest` on a multiple estimation) get each value wrapped."""
    from .collection import is_collection

    if (
        isinstance(x, dict)
        and "schema" not in x
        and x
        and all(isinstance(v, dict) and "schema" in v for v in x.values())
    ):
        return {k: as_any(v) for k, v in x.items()}
    if isinstance(x, dict):
        return as_collection(x) if is_collection(x) else as_record(x)
    return x


def returning(wrap: Callable[[Any], Any]):
    """Decorate a public function so its result prints as a summary."""

    def deco(f):
        @functools.wraps(f)
        def g(*args, **kwargs):
            return wrap(f(*args, **kwargs))

        return g

    return deco


__all__ = ["Collection", "Record", "as_any", "as_collection", "as_record", "returning"]
