# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Ted Matherly and the estrec contributors
"""Pieces shared by the Python fit writers (statsmodels, linearmodels): parameter rows, vcov
entries, software and provenance, and the record's frame. Each writer reads its tool's fit and
hands the numbers here; nothing here computes a statistic."""

from __future__ import annotations

import getpass
import platform
import socket
import sys
import uuid
from importlib import metadata
from typing import Any

import numpy as np

from .pyfixest import CONVERTER, _now, _num, canonical

INTERCEPTS = {"Intercept", "const", "(Intercept)"}


def term_canonical(term: str) -> dict:
    """Canonical `{name, factors}`; `const` (sm.add_constant) is the intercept too."""
    return canonical("Intercept" if term in INTERCEPTS else term)


def software(estimator: str, deps: list[str], formula_engine: str | None = None) -> list[dict]:
    names = [(estimator, "estimator")] + [(d, "dependency") for d in deps]
    if formula_engine:
        names.append((formula_engine, "formula"))
    out = []
    for name, role in names:
        try:
            ver = metadata.version(name)
        except metadata.PackageNotFoundError:
            continue
        out.append(
            {"name": name, "version": ver, "purl": f"pkg:pypi/{name}@{ver}", "role": role, "source": "PyPI"}
        )
    py = platform.python_version()
    out.insert(1, {"name": "python", "version": py, "purl": f"pkg:generic/python@{py}", "role": "language"})
    out.insert(2, {**CONVERTER, "role": "writer"})
    return out


def parameters(
    terms: list[str],
    b,
    se,
    stat,
    p,
    lo,
    hi,
    extra: dict[str, dict] | None = None,
) -> list[dict]:
    """One row per term, as the tool reported them; `extra` adds keys to named rows."""
    rows = []
    for i, t in enumerate(terms):
        row = {
            "term": t,
            "canonical": term_canonical(t),
            "estimate": _num(b[i]),
            "std_error": _num(se[i]),
            "statistic": _num(stat[i]),
            "p_value": _num(p[i]),
            "conf_low": _num(lo[i]),
            "conf_high": _num(hi[i]),
        }
        row.update((extra or {}).get(t, {}))
        rows.append(row)
    return rows


def matrix(terms: list[str], V) -> dict:
    V = np.asarray(V, dtype=float)
    return {"kind": "matrix", "labels": list(terms), "data": [[_num(v) for v in row] for row in V]}


def vcov(
    terms: list[str],
    V,
    type: str,
    convention: str,
    formula: str | None = None,
    *,
    tool_type: str | None = None,
    cluster: list[str] | None = None,
    n_clusters: dict[str, int] | None = None,
    df_t=None,
    factors: dict | None = None,
    default: bool = True,
) -> dict:
    out = matrix(terms, V)
    out["type"] = type
    if tool_type:
        out["tool_type"] = tool_type
    if cluster:
        out["cluster"] = list(cluster)
    if n_clusters:
        out["n_clusters"] = {k: int(v) for k, v in n_clusters.items()}
        out["n_clusters_min"] = int(min(n_clusters.values()))
    ssc: dict[str, Any] = {"convention": convention}
    if formula:
        ssc["formula"] = formula
    if factors:
        ssc["factors"] = factors
    out["ssc"] = ssc
    if df_t is not None:
        out["df_t"] = _num(df_t)
    out["default"] = default
    return out


def nunique(a) -> int:
    import pandas as pd

    return int(pd.Series(np.asarray(a).ravel()).nunique())


def column_name(values, data, exclude=()) -> str | None:
    """The column of `data` equal to `values` (row for row), if there is one."""
    if data is None:
        return None
    v = np.asarray(values)
    if v.ndim != 1 or len(data) != len(v):
        return None
    for c in data.columns:
        if c in exclude:
            continue
        col = np.asarray(data[c])
        try:
            if np.array_equal(col, v):
                return str(c)
            if col.dtype.kind in "fiu" and v.dtype.kind in "fiu" and np.allclose(col, v, rtol=1e-12, atol=0):
                return str(c)
        except (TypeError, ValueError):
            continue
    return None


def frame(
    *,
    estimator: dict,
    responses: list[str],
    profiles: list[str],
    specification: dict,
    metrics: dict,
    parameters: list[dict],
    structures: dict,
    software_list: list[dict],
    data_entry: dict,
    tests: list[dict] | None = None,
    messages: list[dict] | None = None,
    status: str = "ok",
    identifying: bool = True,
    publication: dict | None = None,
    data_info: dict | None = None,
) -> dict:
    """The record: meta, the given sections, provenance and history."""
    uname = platform.uname()
    entry = dict(data_entry)
    entry.update(data_info or {})
    provenance: dict[str, Any] = {
        "software": software_list,
        "environment": {"os": uname.system, "kernel": uname.release, "machine": uname.machine},
        "data": [entry],
    }
    if identifying:
        provenance["agent"] = {"user": getpass.getuser(), "host": socket.gethostname()}
        provenance["execution"] = {"invocation": {"argv": list(sys.argv)}}
    meta: dict[str, Any] = {
        "id": str(uuid.uuid4()),
        "created": _now(),
        "status": status,
        "estimator": estimator,
        "responses": responses,
        "profiles": profiles,
        "producer": CONVERTER,
    }
    if messages:
        meta["messages"] = messages
    record: dict[str, Any] = {
        "schema": "estrec/0.1",
        "meta": meta,
        "specification": specification,
        "metrics": {k: v for k, v in metrics.items() if v is not None},
        "parameters": parameters,
        "structures": structures,
    }
    if tests:
        record["tests"] = [{"id": f"t{i + 1}", **t} for i, t in enumerate(tests)]
    record["provenance"] = provenance
    if publication:
        record["publication"] = publication
    record["history"] = [
        {
            "when": meta["created"],
            "by": CONVERTER,
            "action": "created",
            "sections": [k for k in record if k not in ("schema", "history")],
        }
    ]
    return record


def program_spec(spec: dict, call: str | None, program) -> None:
    if call:
        spec["call"] = call
    if program is not None:
        spec["program"] = {"path": program} if isinstance(program, str) else dict(program)
