# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Ted Matherly and the estrec contributors
"""statsmodels fits -> estrec records. Use it through `estrec.from_statsmodels`:

    from statsmodels.discrete.conditional_models import ConditionalLogit
    import estrec as ef

    fit = ConditionalLogit.from_formula("case ~ 0 + x1 + x2", groups="stratum", data=d).fit()
    ef.write(ef.from_statsmodels(fit, d, groups="stratum"), "fit.estrec.json")

So far it writes `ConditionalLogit` fits (conditional-logit/0.1 and inference/0.1); other
statsmodels models raise NotImplementedError. Written against statsmodels 0.15.

ConditionalLogit drops the groups whose outcomes are all 0 or all 1, and their rows leave
`nobs` (as in Stata, unlike R's survival::clogit, which keeps them), so
`drop_uninformative` is true and the dropped rows and groups are counted from the model's
outcome and groups. The vcov is `cov_params()`, the inverse of the Hessian at the estimate
(oim; there is no robust option). The fit doesn't keep the optimizer's convergence flag or
the null log-likelihood; the latter is evaluated as `model.loglike(0)`. statsmodels reports
no model test.

The model stores the groups as an array, not by name: pass `groups=` (a column name or a list
of them) or `data` containing a column equal to it.

statsmodels and numpy are not dependencies of estrec: this module is imported only when called.
"""

from __future__ import annotations

import getpass
import platform
import socket
import sys
import uuid
from importlib import metadata
from typing import Any

import numpy as np
from scipy.stats import norm

from .pyfixest import CONVERTER, _now, _num, canonical


def _software(formula_engine: str | None) -> list[dict]:
    names = [
        ("statsmodels", "estimator"),
        ("numpy", "dependency"),
        ("scipy", "dependency"),
        ("pandas", "dependency"),
    ]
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


def _formula_engine() -> str:
    try:
        from statsmodels.formula._manager import FormulaManager

        return str(FormulaManager().engine)
    except (ImportError, AttributeError, TypeError):  # older statsmodels: patsy only
        return "patsy"


def _group_names(model, data, groups) -> list[str]:
    if groups is not None:
        return [groups] if isinstance(groups, str) else [str(g) for g in groups]
    if data is not None and len(data) == len(model.groups):
        g = np.asarray(model.groups)
        for c in data.columns:
            try:
                if np.array_equal(np.asarray(data[c]), g):
                    return [str(c)]
            except (TypeError, ValueError):
                continue
    raise ValueError("can't tell the groups' name from the fit: pass groups='<column>'")


def conditional_logit_record(
    fit,
    data=None,
    *,
    groups: str | list[str] | None = None,
    call: str | None = None,
    conf_level: float = 0.95,
    identifying: bool = True,
    publication: dict | None = None,
    program: str | dict | None = None,
    data_info: dict | None = None,
) -> dict:
    """The estrec record for a statsmodels `ConditionalLogit` fit.

    `data` is the frame the model was fitted on (rows in, and the groups' name when `groups`
    isn't given). `groups` names the grouping column(s). `call` is the command as written.
    The other arguments are as for `estrec.from_pyfixest`.
    """
    model = fit.model
    if getattr(model, "_offset_grp", None):
        raise NotImplementedError("estrec doesn't write ConditionalLogit fits with an offset yet")
    terms = [str(t) for t in model.exog_names]
    b = np.asarray(fit.params, dtype=float)
    V = np.asarray(fit.cov_params(), dtype=float)
    se = np.sqrt(np.diag(V))
    z = b / se
    p = 2 * norm.sf(np.abs(z))
    crit = norm.ppf(1 - (1 - conf_level) / 2)
    parameters = [
        {
            "term": t,
            "canonical": canonical(t),
            "estimate": _num(b[i]),
            "std_error": _num(se[i]),
            "statistic": _num(z[i]),
            "p_value": _num(p[i]),
            "conf_low": _num(b[i] - crit * se[i]),
            "conf_high": _num(b[i] + crit * se[i]),
        }
        for i, t in enumerate(terms)
    ]

    # Groups: those with both outcomes are used; the rest were dropped
    y = np.asarray(model.endog, dtype=float)
    g = np.asarray(model.groups)
    _, inv = np.unique(g, return_inverse=True)
    pos = np.bincount(inv, weights=y)
    size = np.bincount(inv)
    used = (pos > 0) & (pos < size)
    n_rows = len(y)
    n_drop = int(size[~used].sum())
    gnames = _group_names(model, data, groups)

    rows_input = n_rows
    dropped: dict[str, int] = {"uninformative": n_drop}
    if data is not None:
        if len(data) < n_rows:
            raise ValueError(
                f"`data` has {len(data)} rows but the model has {n_rows}: it isn't the fit's data"
            )
        if len(data) > n_rows:
            dropped["other"] = len(data) - n_rows
        rows_input = len(data)

    ll0 = model.loglike(np.zeros(len(terms)))
    metrics: dict[str, Any] = {
        "nobs": int(fit.nobs),
        "n_groups": int(fit.n_groups),
        "n_events": int(y[used[inv]].sum()),
        "n_dropped_uninformative": n_drop,
        "n_groups_dropped": int((~used).sum()),
        "log_lik": _num(fit.llf),
        "log_lik_null": _num(ll0),
        "conf_level": conf_level,
    }

    formula = getattr(model, "formula", None)
    engine = _formula_engine() if formula else None
    specification: dict[str, Any] = {}
    if formula:
        specification["formula"] = {"text": str(formula), "syntax": engine}
    specification.update(
        {
            "terms": terms,
            "groups": gnames,
            "weights": None,
            "sample": {"restriction": None, "rows_input": rows_input, "dropped": dropped},
            "options": {
                "likelihood": "exact",
                "drop_uninformative": True,
                "optimizer": str(getattr(fit, "method", "")) or None,
            },
        }
    )
    if specification["options"]["optimizer"] is None:
        del specification["options"]["optimizer"]
    if call:
        specification["call"] = call
    if program is not None:
        specification["program"] = {"path": program} if isinstance(program, str) else dict(program)

    usize = size[used]
    structures: dict[str, Any] = {
        "vcov": [
            {
                "kind": "matrix",
                "labels": terms,
                "data": [[_num(v) for v in row] for row in V],
                "type": "oim",
                "ssc": {"convention": "statsmodels", "formula": "none (inverse Hessian)"},
                "default": True,
            }
        ],
        "groups": {
            "kind": "object",
            "n": int(used.sum()),
            "size": {"min": int(usize.min()), "mean": _num(usize.mean()), "max": int(usize.max())}
            if len(usize)
            else None,
            "multiple_positive": bool((pos[used] > 1).any()),
        },
    }
    if structures["groups"]["size"] is None:
        del structures["groups"]["size"]

    uname = platform.uname()
    data_entry: dict[str, Any] = {"role": "estimation", "rows": rows_input}
    if data is not None:
        data_entry["columns"] = [str(c) for c in data.columns]
    data_entry.update(data_info or {})
    provenance: dict[str, Any] = {
        "software": _software(engine),
        "environment": {"os": uname.system, "kernel": uname.release, "machine": uname.machine},
        "data": [data_entry],
    }
    if identifying:
        provenance["agent"] = {"user": getpass.getuser(), "host": socket.gethostname()}
        provenance["execution"] = {"invocation": {"argv": list(sys.argv)}}

    meta: dict[str, Any] = {
        "id": str(uuid.uuid4()),
        "created": _now(),
        "status": "ok",
        "estimator": {
            "family": "conditional_logit",
            "method": "conditional_mle",
            "distribution": "binomial",
            "link": "logit",
        },
        "responses": [str(model.endog_names)],
        "profiles": ["inference/0.1", "conditional-logit/0.1"],
        "producer": CONVERTER,
    }
    if n_drop:
        meta["messages"] = [
            {
                "level": "info",
                "code": "uninformative_groups",
                "source": "statsmodels",
                "message": f"{int((~used).sum())} groups and {n_drop} rows dropped for having no within-group variance",
            }
        ]

    record: dict[str, Any] = {
        "schema": "estrec/0.1",
        "meta": meta,
        "specification": specification,
        "metrics": metrics,
        "parameters": parameters,
        "structures": structures,
        "provenance": provenance,
    }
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


def from_statsmodels(fit, data=None, **kwargs) -> dict:
    """The estrec record for a statsmodels fit. So far: `ConditionalLogit`. Keyword arguments
    go to the model's writer (`conditional_logit_record`)."""
    from statsmodels.discrete.conditional_models import ConditionalLogit

    model = getattr(fit, "model", None)
    if isinstance(model, ConditionalLogit):
        return conditional_logit_record(fit, data, **kwargs)
    name = type(model).__name__ if model is not None else type(fit).__name__
    raise NotImplementedError(f"estrec writes statsmodels ConditionalLogit fits so far, not {name}")
