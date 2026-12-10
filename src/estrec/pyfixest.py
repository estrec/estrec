# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Ted Matherly and the estrec contributors
"""pyfixest fits -> estrec records (linear-fe/0.1). Use it through `estrec.from_pyfixest`:

    import pyfixest as pf
    import estrec as ef

    fit = pf.feols("y ~ x1 + x2 | firm + year", data, vcov={"CRV1": "firm"})
    ef.write(ef.from_pyfixest(fit, data), "fit.estrec.json")

    fits = pf.feols("y ~ csw(x1, x2) | firm", data)   # a multiple estimation
    recs = ef.from_pyfixest(fits, data)               # {model name: record}

It reads a fitted model and returns the record as a dict, using only what pyfixest stores
(plus the input data, for the sample counts). Written against pyfixest 0.70.0, whose fitted
state is typed and public (`fit.model`, `fit.options`, `fit.sample_info`,
`fit.variance_covariance`, `fit.fitstat`), and still reads 0.60.0 fits, whose state was in
private attributes (`_N`, `_vcov`, ...). `_state()` is the only place that touches either.

`to_record` returns everything it knows; `ef.write` (or `ef.prepare`) cuts it to a
disclosure level (spec 4.9): at the default 4, pyfixest, Python and estrec with their
versions, without the other packages, the environment, the user, host and command line.

`data` gives the input row count and columns, and the cluster counts (pyfixest pads the
counts of multiway clustering with their minimum). pyfixest 0.70 counts the dropped rows by
reason itself. 0.60 kept only one combined set (`_na_index`), so with 0.60 the records split
it into missing values and singletons from the data.

pyfixest and numpy are not dependencies of estrec: this module is imported only when called.
"""

from __future__ import annotations

import getpass
import platform
import re
import socket
import sys
import uuid
from datetime import datetime, timezone
from importlib import metadata
from types import SimpleNamespace
from typing import Any

import numpy as np

from . import __version__

CONVERTER = {"name": "estrec", "version": __version__}

# pyfixest vcov names -> the format's vocabulary (pyfixest "hetero" is HC1)
VCOV_TYPES = {"iid": "iid", "hetero": "HC1", "HC1": "HC1", "HC2": "HC2", "HC3": "HC3"}
WEIGHT_TYPES = {"aweights": "analytic", "fweights": "frequency"}
_FACTOR = (
    re.compile(r"^(?P<var>[^:\[\]]+)::(?P<level>.+)$"),  # i(k) -> k::1
    re.compile(r"^C\((?P<var>[^)]+)\)\[(?:T\.)?(?P<level>[^\]]+)\]$"),  # C(k)[T.1], C(k)[1]
)


def _now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _num(x: Any) -> Any:
    """numpy scalar -> Python; non-finite floats as the format's strings."""
    if isinstance(x, (np.integer,)):
        return int(x)
    if isinstance(x, (np.floating, float)):
        x = float(x)
        if np.isnan(x):
            return "NaN"
        if np.isinf(x):
            return "Infinity" if x > 0 else "-Infinity"
        return x
    if isinstance(x, np.str_):
        return str(x)
    return x


def _split_term(term: str) -> list[str]:
    """Split an interaction on ':' but not on the '::' of i() levels."""
    return [p for p in re.split(r"(?<!:):(?!:)", term) if p]


def canonical(term: str) -> dict:
    """Canonical `{name, factors}` for a pyfixest term name (spec 4.4.1)."""
    if term == "Intercept":
        return {"name": "(Intercept)", "factors": []}
    factors = []
    for part in _split_term(term):
        for pat in _FACTOR:
            m = pat.match(part)
            if m:
                factors.append({"variable": m["var"], "level": m["level"]})
                break
        else:
            factors.append({"variable": part})
    levels = [f for f in factors if "level" in f]
    if levels and len(levels) < len(factors):
        # factor x continuous: Stata's form, in the order specified
        name = "#".join(
            f"{f['level']}.{f['variable']}" if "level" in f else f"c.{f['variable']}" for f in factors
        )
    else:
        name = ":".join(f["variable"] + f.get("level", "") for f in factors)
    return {"name": name, "factors": factors}


def _state(fit) -> SimpleNamespace:
    """Everything the converter reads from the fit, from pyfixest 0.70's typed state or 0.60's
    private attributes."""
    if hasattr(fit, "sample_info"):  # pyfixest >= 0.70
        m, o, vc, fs, si = fit.model, fit.options, fit.variance_covariance, fit.fitstat, fit.sample_info
        dem = o.demeaner
        wald = fit.wald_test()  # pyfixest 0.70 computes the model F test on request
        by = si.dropped_by_stage
        drops = {
            "missing": by.missing,
            "non_finite": by.infinite,
            "zero_weights": by.zero_weight,
            "singletons": by.singleton,
            "separated": by.separation,
        }
        return SimpleNamespace(
            formula=m.formula,
            method=m.method,
            is_iv=bool(m.is_iv),
            has_fe=bool(m.has_fixef),
            fixef=list(m.fixed_effects),
            depvar=m.depvar,
            N=int(si.n_obs),
            dropped_rows=frozenset(si.dropped_row_index),
            drops={k: int(v) for k, v in drops.items()},
            weights=o.weights if o.has_weights else None,
            weights_type=o.weights_type,
            drop_singletons=bool(o.drop_singletons),
            collin_tol=o.collin_tol,
            fixef_tol=o.fixef_tol,
            fixef_maxiter=dem.fixef_maxiter,
            demeaner=dem,
            algorithm=getattr(dem, "kind", None) or "map",
            clustervar=list(vc.spec.clustervar) if vc.spec.is_clustered else [],
            coefnames=[str(c) for c in fit._coefnames],
            vcov=vc.vcov,
            vcov_type=vc.spec.vcov_type_detail,
            ssc=vc.ssc,
            ssc_dict={k: getattr(o.ssc, k) for k in ("k_adj", "k_fixef", "G_adj", "G_df")},
            df_k=vc.df_k,
            df_t=vc.df_t,
            collinear=[str(c) for c in fit.collinearity.dropped_coef_names],
            r2=fs.r2,
            adj_r2=fs.adj_r2,
            r2_within=fs.r2_within,
            adj_r2_within=fs.adj_r2_within,
            rmse=fs.rmse,
            rmse_def=(
                "sqrt(sum(w u^2) / sum(w)) (pyfixest fitstat.rmse)"
                if o.has_weights
                else "sqrt(RSS / N) (pyfixest fitstat.rmse)"
            ),
            F=wald.stat,
            dfn=wald.df1,
            dfd=wald.df2,
            fe_levels=dict(zip(m.fixed_effects, fit.fixef_counts.n_levels_by_fe)) if m.has_fixef else {},
        )
    dem = getattr(fit, "_demeaner", None)
    return SimpleNamespace(
        formula=fit._fml,
        method=fit._method,
        is_iv=bool(getattr(fit, "_is_iv", False)),
        has_fe=bool(fit._has_fixef),
        fixef=[f.strip() for f in fit._fixef.split("+")] if fit._has_fixef else [],
        depvar=fit._depvar,
        N=int(fit._N),
        dropped_rows=frozenset(fit._na_index),
        drops=None,
        weights=fit._weights_name if fit._has_weights else None,
        weights_type=fit._weights_type,
        drop_singletons=bool(fit._drop_singletons),
        collin_tol=fit._collin_tol,
        fixef_tol=fit._fixef_tol,
        fixef_maxiter=fit._fixef_maxiter,
        demeaner=dem,
        algorithm="map",
        clustervar=list(fit._clustervar) if fit._is_clustered else [],
        coefnames=[str(c) for c in fit._coefnames],
        vcov=fit._vcov,
        vcov_type=fit._vcov_type_detail,
        ssc=fit._ssc,
        ssc_dict=dict(fit._ssc_dict),
        df_k=fit._df_k,
        df_t=fit._df_t,
        collinear=[str(c) for c in fit._collin_vars],
        r2=fit._r2,
        adj_r2=fit._adj_r2,
        r2_within=getattr(fit, "_r2_within", None),
        adj_r2_within=getattr(fit, "_adj_r2_within", None),
        rmse=fit._rmse,
        rmse_def=(
            "sqrt(sum(w u^2) / N) (pyfixest _rmse)" if fit._has_weights else "sqrt(RSS / N) (pyfixest _rmse)"
        ),
        F=getattr(fit, "_f_statistic", None),
        dfn=getattr(fit, "_dfn", None),
        dfd=fit._dfd,
        fe_levels=_fe_levels_060(fit) if fit._has_fixef else {},
    )


def _fe_levels_060(fit) -> dict:
    """pyfixest 0.60's `_fe` columns are named `__fixed_effect__(<name>)` and their order varies
    between runs: the levels by name, in the formula's order."""
    levels = {
        re.sub(r"^__fixed_effect__\((.*)\)$", r"\1", str(c)): int(fit._fe[c].nunique())
        for c in fit._fe.columns
    }
    order = [f.strip() for f in fit._fixef.split("+")]
    return {k: levels[k] for k in sorted(levels, key=lambda k: order.index(k) if k in order else len(order))}


def _model_columns(s, data) -> list[str]:
    """Data columns the model uses: identifiers in the formula, plus weights and clusters."""
    names = set(re.findall(r"[A-Za-z_.][A-Za-z0-9_.]*", s.formula))
    if s.weights:
        names.add(s.weights)
    names.update(s.clustervar)
    return [c for c in data.columns if c in names]


def _sample(s, data) -> dict:
    rows_input = len(data)
    if s.drops is not None:  # pyfixest 0.70: counts by reason
        dropped = {k: v for k, v in s.drops.items() if v or k in ("missing", "singletons")}
        if s.N + sum(dropped.values()) != rows_input:
            raise ValueError(
                f"sample counts don't add up: {rows_input} input rows, {s.N} used, dropped {dropped}. "
                "Pass the data the model was fitted on, unchanged."
            )
        return {"rows_input": rows_input, "dropped": dropped}
    n_missing = int(data[_model_columns(s, data)].isna().any(axis=1).sum())
    n_singletons = len(s.dropped_rows) - n_missing if s.drop_singletons else 0
    if s.N + n_missing + n_singletons != rows_input:
        raise ValueError(
            f"sample counts don't add up: {rows_input} input rows, {s.N} used, "
            f"{n_missing} with missing values, {n_singletons} singletons. Pass the data the "
            "model was fitted on, unchanged."
        )
    return {"rows_input": rows_input, "dropped": {"missing": n_missing, "singletons": n_singletons}}


def _vcov(s, data) -> dict:
    detail = s.vcov_type
    v: dict[str, Any] = {
        "kind": "matrix",
        "labels": list(s.coefnames),
        "data": [[_num(x) for x in row] for row in np.asarray(s.vcov)],
        "type": VCOV_TYPES.get(detail, detail),
    }
    if v["type"] != detail:
        v["tool_type"] = detail
    ssc = np.asarray(s.ssc).ravel()
    factors: dict[str, Any] = {k: _num(x) for k, x in s.ssc_dict.items()}
    if s.clustervar:
        # counted in the rows the fit used: pyfixest's own counts (_G, variance_covariance.G) are
        # padded with their minimum under multiway clustering (G_df="min")
        used = np.ones(len(data), dtype=bool)
        used[list(s.dropped_rows)] = False
        G = [_nunique(data[c].to_numpy()[used]) for c in s.clustervar]
        v["cluster"] = list(s.clustervar)
        v["n_clusters"] = dict(zip(s.clustervar, G))
        v["n_clusters_min"] = min(G)
    if len(ssc) == 1:
        factors["adjustment"] = _num(ssc[0])
    else:  # multiway clustering: one signed factor per component (pyfixest ssc)
        factors["adjustment_components"] = [_num(x) for x in ssc]
    v["ssc"] = {
        "convention": "pyfixest",
        "formula": "k_adj: (N-1)/(N-df_k) (N/(N-df_k) for hetero); G_adj: G/(G-1) for CRV",
        "factors": factors,
        "K_counts": {"df_k": _num(s.df_k), "k_fixef": s.ssc_dict.get("k_fixef")},
    }
    v["df_t"] = _num(s.df_t)
    v["default"] = True
    return v


def _nunique(a) -> int:
    """Distinct values of a 1-d array, as pandas counts them (NaN not counted)."""
    import pandas as pd

    return int(pd.Series(a).nunique())


def _fixed_effects(s) -> list[dict]:
    return [{"kind": "object", "name": str(k), "levels": int(n)} for k, n in s.fe_levels.items()]


def _software() -> list[dict]:
    out = []
    for name, role in [
        ("pyfixest", "estimator"),
        ("numpy", "dependency"),
        ("scipy", "dependency"),
        ("pandas", "dependency"),
        ("formulaic", "dependency"),
        ("narwhals", "dependency"),
    ]:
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


def to_record(
    fit,
    data,
    *,
    call: str | None = None,
    identifying: bool = True,
    publication: dict | None = None,
    program: str | dict | None = None,
    data_info: dict | None = None,
) -> dict:
    """The estrec record for one pyfixest `Feols` fit.

    `data` is the frame the model was fitted on (for the missing/singleton counts). `call`
    is the command as written, if you have it. `identifying=False` leaves out the user and
    host (they can also be removed later with `estrec redact`). `program` is the program
    in the replication package that ran the fit (`specification.program`): a path relative
    to the package root, or `{path, line, sha256}`. `data_info` describes the data input
    (`name`, `version`, `checksum`, `publication` with a data citation, ...).
    """
    if hasattr(fit, "all_fitted_models"):
        raise TypeError("a FixestMulti: use from_pyfixest(), or convert each model in fit.all_fitted_models")
    s = _state(fit)
    if s.is_iv or s.method != "feols":
        raise NotImplementedError("only OLS feols fits; IV and GLMs need the iv profile or others")
    sample = _sample(s, data)
    has_fe = s.has_fe
    profiles = ["inference/0.1", "linear-fe/0.1"] if has_fe else ["inference/0.1"]

    tidy = fit.tidy(alpha=0.05)
    collinear = s.collinear
    parameters = []
    for term, row in tidy.iterrows():
        term = str(term)
        parameters.append(
            {
                "term": term,
                "canonical": canonical(term),
                "estimate": _num(row["Estimate"]),
                "std_error": _num(row["Std. Error"]),
                "statistic": _num(row["t value"]),
                "p_value": _num(row["Pr(>|t|)"]),
                "conf_low": _num(row["2.5%"]),
                "conf_high": _num(row["97.5%"]),
            }
        )
    parameters += [{"term": t, "canonical": canonical(t), "dropped": "collinear"} for t in collinear]

    weights = None
    if s.weights:
        weights = {"variable": s.weights, "type": WEIGHT_TYPES.get(s.weights_type, s.weights_type)}
    fes = s.fixef if has_fe else []
    dfd_def = (
        "min(G) - 1 (pyfixest _dfd, clustered)"
        if s.clustervar
        else "N - k - sum of FE levels (pyfixest _dfd, the Wald test's denominator df)"
    )

    metrics: dict[str, Any] = {
        "nobs": s.N,
        "n_singletons": sample["dropped"].get("singletons", 0),
        "df_residual": {"value": _num(s.dfd), "definition": dfd_def},
        "r2": _num(s.r2),
        "adj_r2": _num(s.adj_r2),
        # pyfixest's rmse divides by N (0.70, weighted: by the sum of weights); fixest sigma()
        # and reghdfe e(rmse) divide by the residual df
        "sigma": {"value": _num(s.rmse), "definition": s.rmse_def},
        "conf_level": 0.95,
    }
    if has_fe:
        metrics["r2_within"] = _num(s.r2_within)
        metrics["adj_r2_within"] = _num(s.adj_r2_within)

    options: dict[str, Any] = {
        "drop_singletons": s.drop_singletons,
        "fixef_rm": "singleton" if s.drop_singletons else "none",
        "collinearity_tolerance": _num(s.collin_tol),
    }
    if s.weights:
        options["weights_type"] = s.weights_type
    if has_fe:
        options["tolerance"] = _num(s.fixef_tol)
        options["max_iterations"] = int(s.fixef_maxiter)

    specification: dict[str, Any] = {
        "formula": {"text": s.formula, "syntax": "fixest"},
        "terms": list(s.coefnames),
        "weights": weights,
        "fixed_effects": fes,
        "clusters": list(s.clustervar),
        "sample": {"restriction": None, "rows_input": sample["rows_input"], "dropped": sample["dropped"]},
        "options": options,
    }
    if call:
        specification["call"] = call

    structures: dict[str, Any] = {"vcov": [_vcov(s, data)]}
    if has_fe:
        structures["fixed_effects"] = _fixed_effects(s)
        demeaner = s.demeaner
        implementation = {"demeaner": type(demeaner).__name__, "backend": getattr(demeaner, "backend", None)}
        for k in ("fixef_atol", "fixef_btol", "precision", "preconditioner"):  # LsmrDemeaner (0.70)
            if getattr(demeaner, k, None) is not None:
                implementation[k] = _num(getattr(demeaner, k))
        structures["numerics"] = {
            "kind": "object",
            "iterative": True,
            "algorithm": s.algorithm,
            "implementation": implementation,
            "tolerance": _num(s.fixef_tol),
            "max_iterations": int(s.fixef_maxiter),
            "collinearity_tolerance": _num(s.collin_tol),
            "collinear_terms": collinear,
        }

    uname = platform.uname()
    provenance: dict[str, Any] = {
        "software": _software(),
        "environment": {"os": uname.system, "kernel": uname.release, "machine": uname.machine},
        "data": [
            {
                "role": "estimation",
                "rows": sample["rows_input"],
                "columns": [str(c) for c in data.columns],
                **(data_info or {}),
            }
        ],
    }
    if program is not None:
        specification["program"] = {"path": program} if isinstance(program, str) else dict(program)
    if identifying:
        provenance["agent"] = {"user": getpass.getuser(), "host": socket.gethostname()}
        provenance["execution"] = {"invocation": {"argv": list(sys.argv)}}

    messages = []
    n_singletons = sample["dropped"].get("singletons", 0)
    if n_singletons:
        messages.append(
            {
                "level": "info",
                "code": "singletons",
                "source": "pyfixest",
                "message": f"{n_singletons} singleton rows dropped",
            }
        )
    meta: dict[str, Any] = {
        "id": str(uuid.uuid4()),
        "created": _now(),
        "status": "ok",
        "estimator": {"family": "linear", "method": "ols"},
        "responses": [s.depvar],
        "profiles": profiles,
        "producer": CONVERTER,
    }
    if messages:
        meta["messages"] = messages

    record: dict[str, Any] = {
        "schema": "estrec/0.1",
        "meta": meta,
        "specification": specification,
        "metrics": metrics,
        "parameters": parameters,
        "structures": structures,
        "provenance": provenance,
    }
    # The Wald F of all coefficients: pyfixest 0.60 computes it at fit time (a later wald_test()
    # call overwrites _f_statistic, so convert right after fitting); 0.70 on request
    if s.F is not None:
        from scipy.stats import f as f_dist

        vtype = structures["vcov"][0]["type"]
        record["tests"] = [
            {
                "id": "t1",
                "category": "model",
                "name": "f" if vtype == "iid" else "wald",
                "origin": "estimation",
                "statistic": _num(s.F),
                "distribution": "F",
                "df1": int(s.dfn),
                "df2": _num(s.dfd),
                "p_value": _num(f_dist.sf(s.F, s.dfn, s.dfd)),
            }
        ]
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


def from_pyfixest(fit, data, **kwargs) -> dict:
    """The estrec record for a pyfixest `Feols` fit; for a multiple estimation (`FixestMulti`,
    from `csw()`, `sw()`, several responses or `split=`), a dict of records keyed by pyfixest's
    model names, ready for `new_collection`. Keyword arguments go to `to_record`."""
    if hasattr(fit, "all_fitted_models"):
        return {str(name): to_record(m, data, **kwargs) for name, m in fit.all_fitted_models.items()}
    return to_record(fit, data, **kwargs)
