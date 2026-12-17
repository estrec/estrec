# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Ted Matherly and the estrec contributors
"""statsmodels fits -> estrec records. Use it through `estrec.from_statsmodels`:

    from statsmodels.discrete.conditional_models import ConditionalLogit
    import estrec as ef

    fit = ConditionalLogit.from_formula("case ~ 0 + x1 + x2", groups="stratum", data=d).fit()
    ef.write(ef.from_statsmodels(fit, d, groups="stratum"), "fit.estrec.json")

It writes OLS, WLS and GLS fits (inference/0.1), GLM fits and the discrete Logit, Probit,
Poisson and NegativeBinomial fits (inference/0.1 and glm/0.1), and ConditionalLogit fits
(conditional-logit/0.1 and inference/0.1); other models raise NotImplementedError. Written
against statsmodels 0.15.

The default vcov is the fit's (`cov_type`), with statsmodels' small-sample conventions: s^2 =
RSS/(N-K) for OLS; HC1-HC3 as labelled for OLS, but outside OLS statsmodels computes the plain
sandwich whatever HCn is asked for, so those records say HC0 (the tool's label in tool_type);
cluster with use_correction (the default) is G/(G-1) (N-1)/(N-K) for every model (CRV1), without
it CRV0. statsmodels uses z tests unless the fit asked for use_t. The model doesn't keep the
names of clusters, weights or offsets: they're read from a pandas groups argument, found as an
equal column of `data`, or given by `cluster=`, `weights=`, `offset=`.

The conditional logit:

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

from ._fits import column_name, frame, nunique, parameters, program_spec, software, vcov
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


# ---- OLS, WLS, GLS, GLM and the discrete models ----

_DIST = {
    "Binomial": "binomial",
    "Poisson": "poisson",
    "Gaussian": "gaussian",
    "Gamma": "gamma",
    "InverseGaussian": "inverse_gaussian",
    "NegativeBinomial": "negative_binomial",
    "Tweedie": "tweedie",
}
_LINK = {
    "Logit": "logit",
    "Log": "log",
    "Identity": "identity",
    "Probit": "probit",
    "CLogLog": "cloglog",
    "LogLog": "loglog",
    "Cauchy": "cauchy",
    "InversePower": "inverse",
    "InverseSquared": "inverse_square",
    "Sqrt": "sqrt",
    "Power": "power",
    "NegativeBinomial": "negative_binomial",
}
_DISCRETE = {
    "Logit": ("binomial", "logit"),
    "Probit": ("binomial", "probit"),
    "Poisson": ("poisson", "log"),
    "NegativeBinomial": ("negative_binomial", "log"),
}
_HC_FORMULA = {
    "HC0": "none",
    "HC1": "N / (N - K)",
    "HC2": "1 / (1 - h_i)",
    "HC3": "1 / (1 - h_i)^2",
}


def _sm_sample(fit, data) -> tuple[dict, list[dict]]:
    """rows_input and dropped: missing rows (formula fits with missing='drop') and rows of
    `data` the model never saw."""
    model = fit.model
    miss = getattr(model.data, "missing_row_idx", None)
    n_miss = len(miss) if miss is not None else 0
    n_model = len(np.asarray(model.endog)) + n_miss
    dropped: dict[str, int] = {"missing": n_miss}
    rows_input = n_model
    if data is not None:
        if len(data) < n_model:
            raise ValueError(
                f"`data` has {len(data)} rows but the model had {n_model}: it isn't the fit's data"
            )
        if len(data) > n_model:
            dropped["other"] = len(data) - n_model
        rows_input = len(data)
    return {"restriction": None, "rows_input": rows_input, "dropped": dropped}, []


def _sm_cluster_names(groups, cluster, data) -> list[str]:
    import pandas as pd

    if cluster is not None:
        return [cluster] if isinstance(cluster, str) else [str(c) for c in cluster]
    if isinstance(groups, pd.DataFrame):
        return [str(c) for c in groups.columns]
    if isinstance(groups, pd.Series) and groups.name is not None:
        return [str(groups.name)]
    g = np.asarray(groups)
    cols = [g] if g.ndim == 1 else [g[:, j] for j in range(g.shape[1])]
    names = [column_name(c, data) for c in cols]
    if all(names):
        return names
    raise ValueError(
        "can't tell the cluster variables' names from the fit: pass cluster='<column>' (or a list)"
    )


def _sm_vcov(fit, terms, kind: str, cluster, data) -> tuple[dict, dict]:
    """The default vcov, and the specification's clusters/options it implies.

    kind: linear (OLS/WLS/GLS), glm, discrete."""
    ct = str(fit.cov_type)
    kw = dict(fit.cov_kwds or {})
    V = np.asarray(fit.cov_params(), dtype=float)
    df_t = None
    if fit.use_t:
        df_t = getattr(fit, "df_resid_inference", None) or fit.df_resid
    linear = kind == "linear"
    extra: dict[str, Any] = {"clusters": []}
    if ct == "nonrobust":
        if linear:
            return vcov(
                terms, V, "iid", "statsmodels", "sigma^2 (X'WX)^-1, sigma^2 = RSS / (N - K)", df_t=df_t
            ), extra
        if kind == "glm":
            fixed = type(fit.model.family).__name__ in ("Binomial", "Poisson") and fit.scale == 1.0
            disp = "dispersion 1" if fixed else f"dispersion estimated: scale {float(fit.scale):.6g}"
            formula = f"inverse Fisher information times the dispersion ({disp})"
            return vcov(terms, V, "iid", "statsmodels", formula, df_t=df_t), extra
        return vcov(
            terms, V, "oim", "statsmodels", "none (inverse of the negative Hessian)", df_t=df_t
        ), extra
    if ct in _HC_FORMULA:
        if linear:
            return vcov(terms, V, ct, "statsmodels", _HC_FORMULA[ct], df_t=df_t), extra
        # outside OLS statsmodels computes the plain sandwich for every HCn it is asked for
        return (
            vcov(
                terms,
                V,
                "HC0",
                "statsmodels",
                "none: outside OLS, statsmodels' HC1-HC3 equal HC0",
                tool_type=None if ct == "HC0" else ct,
                df_t=df_t,
            ),
            extra,
        )
    if ct == "cluster":
        groups = kw.get("groups")
        names = _sm_cluster_names(groups, cluster, _sm_used(fit.model, data))
        g = np.asarray(groups)
        cols = [g] if g.ndim == 1 else [g[:, j] for j in range(g.shape[1])]
        ncl = {n: nunique(c) for n, c in zip(names, cols)}
        corr = kw.get("use_correction", True)
        extra["clusters"] = names
        if len(cols) == 1:
            return (
                vcov(
                    terms,
                    V,
                    "CRV1" if corr else "CRV0",
                    "statsmodels",
                    "G / (G - 1) * (N - 1) / (N - K)" if corr else "none",
                    cluster=names,
                    n_clusters=ncl,
                    df_t=df_t,
                ),
                extra,
            )
        return (
            vcov(
                terms,
                V,
                "twoway",
                "statsmodels",
                f"V(A) + V(B) - V(A and B), each a one-way cluster sandwich; use_correction={corr}",
                cluster=names,
                n_clusters=ncl,
                df_t=df_t,
            ),
            extra,
        )
    if ct.lower().startswith("hac"):
        kern = kw.get("kernel") or kw.get("weights_func")
        kname = getattr(kern, "__name__", kern) if kern is not None else "bartlett"
        kname = str(kname).replace("weights_", "")
        return (
            vcov(
                terms,
                V,
                "HAC",
                "statsmodels",
                f"use_correction={kw.get('use_correction', False)}",
                tool_type=f"{ct} ({kname} kernel, maxlags {kw.get('maxlags')})",
                df_t=df_t,
            ),
            extra,
        )
    return vcov(terms, V, ct, "statsmodels", None, df_t=df_t), extra


def _sm_terms(fit) -> list[str]:
    return [str(t) for t in fit.model.exog_names]


def _sm_inference(fit, conf_level: float):
    alpha = 1 - conf_level
    b = np.asarray(fit.params, dtype=float).ravel()
    se = np.asarray(fit.bse, dtype=float).ravel()
    stat = np.asarray(fit.tvalues, dtype=float).ravel()
    p = np.asarray(fit.pvalues, dtype=float).ravel()
    ci = np.asarray(fit.conf_int(alpha=alpha), dtype=float)
    return b, se, stat, p, ci[:, 0], ci[:, 1]


def _sm_used(model, data):
    """`data` cut to the rows the model used (formula fits drop missing rows), when it can be."""
    if data is None:
        return None
    n = len(np.asarray(model.endog))
    if len(data) == n:
        return data
    labels = getattr(model.data, "row_labels", None)
    if labels is not None and len(labels) == n:
        try:
            return data.loc[labels]
        except (KeyError, TypeError):
            return None
    return None


def _sm_named(values, name, data, label):
    """A variable's name: given, or a column of `data` equal to the values; else a label."""
    if name is not None:
        return name, []
    found = column_name(values, data)
    if found:
        return found, []
    return label, [
        {
            "level": "info",
            "code": "unnamed_variable",
            "source": "estrec",
            "message": f"the {label.strip('()')} variable's name isn't in the fit; pass its name to record it",
        }
    ]


def _sm_offset(model, data, offset_name):
    off = getattr(model, "offset", None)
    expo = getattr(model, "exposure", None)
    if expo is not None:
        name, msgs = _sm_named(np.exp(np.asarray(expo)), offset_name, _sm_used(model, data), "(exposure)")
        return {"variable": name, "exposure": True}, msgs
    if off is not None:
        name, msgs = _sm_named(np.asarray(off), offset_name, _sm_used(model, data), "(offset)")
        return {"variable": name, "exposure": False}, msgs
    return None, []


def _sm_common(fit, data, kind, cluster, conf_level, formula_engine_needed=True):
    model = fit.model
    terms = _sm_terms(fit)
    b, se, stat, p, lo, hi = _sm_inference(fit, conf_level)
    default_vcov, extra = _sm_vcov(fit, terms, kind, cluster, data)
    sample, msgs = _sm_sample(fit, data)
    formula = getattr(model, "formula", None)
    engine = _formula_engine() if formula else None
    spec: dict[str, Any] = {}
    if formula:
        spec["formula"] = {"text": str(formula), "syntax": engine}
    spec["terms"] = terms
    return terms, (b, se, stat, p, lo, hi), default_vcov, extra, sample, spec, engine, msgs


def _sm_data_entry(data, sample) -> dict:
    entry: dict[str, Any] = {"role": "estimation", "rows": sample["rows_input"]}
    if data is not None:
        entry["columns"] = [str(c) for c in data.columns]
    return entry


def regression_record(
    fit,
    data=None,
    *,
    cluster=None,
    weights: str | None = None,
    call: str | None = None,
    conf_level: float = 0.95,
    identifying: bool = True,
    publication: dict | None = None,
    program: str | dict | None = None,
    data_info: dict | None = None,
) -> dict:
    """The estrec record for a statsmodels OLS, WLS or GLS fit (inference/0.1)."""
    model = fit.model
    mname = type(model).__name__
    terms, est, V, extra, sample, spec, engine, msgs = _sm_common(fit, data, "linear", cluster, conf_level)
    w = getattr(model, "weights", None)
    wspec = None
    if mname == "WLS" and w is not None and not np.allclose(np.asarray(w), 1.0):
        name, m2 = _sm_named(np.asarray(w), weights, _sm_used(model, data), "(weights)")
        msgs += m2
        wspec = {"variable": name, "type": "analytic"}
    spec.update(
        {
            "weights": wspec,
            "clusters": extra["clusters"],
            "sample": sample,
            "options": {"cov_type": str(fit.cov_type)},
        }
    )
    program_spec(spec, call, program)
    has_const = bool(getattr(model, "k_constant", 0))
    metrics = {
        "nobs": int(fit.nobs),
        "df_residual": _num(fit.df_resid),
        "df_model": _num(fit.df_model),
        "r2": _num(fit.rsquared),
        "adj_r2": _num(fit.rsquared_adj),
        "rss": _num(fit.ssr),
        "tss": _num(fit.centered_tss if has_const else fit.uncentered_tss),
        "sigma": _num(np.sqrt(fit.mse_resid)),
        "log_lik": _num(fit.llf),
        "aic": _num(fit.aic),
        "bic": _num(fit.bic),
        "conf_level": conf_level,
    }
    tests = []
    fval = getattr(fit, "fvalue", None)
    if has_const and fit.df_model > 0 and fval is not None and np.isfinite(float(np.squeeze(fval))):
        from scipy.stats import f as f_dist

        F = float(np.squeeze(fval))
        pF = float(np.squeeze(fit.f_pvalue))
        cands = [fit.df_resid, getattr(fit, "df_resid_inference", None)]
        df2 = min((c for c in cands if c), key=lambda c: abs(f_dist.sf(F, fit.df_model, c) - pF))
        tests.append(
            {
                "category": "model",
                "name": "f" if fit.cov_type == "nonrobust" else "wald",
                "origin": "estimation",
                "statistic": _num(F),
                "distribution": "F",
                "df1": _num(fit.df_model),
                "df2": _num(df2),
                "p_value": _num(pF),
                "vcov": V["type"],
            }
        )
    method = {"OLS": "ols", "WLS": "wls", "GLS": "gls"}[mname]
    return frame(
        estimator={"family": "linear", "method": method},
        responses=[str(model.endog_names)],
        profiles=["inference/0.1"],
        specification=spec,
        metrics=metrics,
        parameters=parameters(terms, *est),
        structures={"vcov": [V]},
        software_list=software("statsmodels", ["numpy", "scipy", "pandas"], engine),
        data_entry=_sm_data_entry(data, sample),
        tests=tests,
        messages=msgs,
        identifying=identifying,
        publication=publication,
        data_info=data_info,
    )


def glm_record(
    fit,
    data=None,
    *,
    cluster=None,
    weights: str | None = None,
    offset: str | None = None,
    call: str | None = None,
    conf_level: float = 0.95,
    identifying: bool = True,
    publication: dict | None = None,
    program: str | dict | None = None,
    data_info: dict | None = None,
) -> dict:
    """The estrec record for a statsmodels GLM fit (inference/0.1 and glm/0.1)."""
    model = fit.model
    terms, est, V, extra, sample, spec, engine, msgs = _sm_common(fit, data, "glm", cluster, conf_level)
    fam = type(model.family).__name__
    link = type(model.family.link).__name__
    wspec = None
    for attr, wtype in (("freq_weights", "frequency"), ("var_weights", "analytic")):
        w = getattr(model, attr, None)
        if w is not None and not np.allclose(np.asarray(w), 1.0):
            name, m2 = _sm_named(np.asarray(w), weights, _sm_used(model, data), "(weights)")
            msgs += m2
            wspec = {"variable": name, "type": wtype}
    off, m3 = _sm_offset(model, data, offset)
    msgs += m3
    method = str(getattr(fit, "method", "IRLS")).lower()
    spec.update(
        {
            "weights": wspec,
            "offset": off,
            "clusters": extra["clusters"],
            "sample": sample,
            "options": {"cov_type": str(fit.cov_type)},
        }
    )
    program_spec(spec, call, program)
    try:
        pr2 = fit.pseudo_rsquared("mcf")
    except Exception:  # noqa: BLE001 - families without a null model
        pr2 = None
    metrics = {
        "nobs": int(fit.nobs),
        "df_residual": _num(fit.df_resid),
        "df_model": _num(fit.df_model),
        "log_lik": _num(fit.llf),
        "log_lik_null": _num(fit.llnull),
        "deviance": _num(fit.deviance),
        "null_deviance": _num(fit.null_deviance),
        "pseudo_r2": _num(pr2) if pr2 is not None else None,
        "aic": _num(fit.aic),
        "bic": _num(getattr(fit, "bic_llf", None)) if getattr(fit, "bic_llf", None) is not None else None,
        "pearson_chi2": _num(fit.pearson_chi2),
        "dispersion": _num(fit.scale),
        "conf_level": conf_level,
    }
    hist = getattr(fit, "fit_history", None) or {}
    converged = bool(getattr(fit, "converged", True))
    numerics = {"kind": "object", "iterative": True, "algorithm": method, "converged": converged}
    if "iteration" in hist:
        numerics["iterations"] = int(hist["iteration"])
    status = "ok"
    if not converged:
        status = "warning"
        msgs.append(
            {
                "level": "warning",
                "code": "not_converged",
                "source": "statsmodels",
                "message": "the GLM fit did not converge",
            }
        )
    return frame(
        estimator={
            "family": "glm",
            "method": method,
            "distribution": _DIST.get(fam, fam.lower()),
            "link": _LINK.get(link, link.lower()),
        },
        responses=[str(model.endog_names)],
        profiles=["inference/0.1", "glm/0.1"],
        specification=spec,
        metrics=metrics,
        parameters=parameters(terms, *est),
        structures={"vcov": [V], "numerics": numerics},
        software_list=software("statsmodels", ["numpy", "scipy", "pandas"], engine),
        data_entry=_sm_data_entry(data, sample),
        messages=msgs,
        status=status,
        identifying=identifying,
        publication=publication,
        data_info=data_info,
    )


def discrete_record(
    fit,
    data=None,
    *,
    cluster=None,
    offset: str | None = None,
    call: str | None = None,
    conf_level: float = 0.95,
    identifying: bool = True,
    publication: dict | None = None,
    program: str | dict | None = None,
    data_info: dict | None = None,
) -> dict:
    """The estrec record for a statsmodels Logit, Probit, Poisson or NegativeBinomial fit
    (inference/0.1 and glm/0.1)."""
    model = fit.model
    mname = type(model).__name__
    dist, link = _DISCRETE[mname]
    terms, est, V, extra, sample, spec, engine, msgs = _sm_common(fit, data, "discrete", cluster, conf_level)
    off, m3 = _sm_offset(model, data, offset)
    msgs += m3
    settings = getattr(fit, "mle_settings", None) or {}
    retvals = getattr(fit, "mle_retvals", None) or {}
    optimizer = settings.get("optimizer")
    options: dict[str, Any] = {"cov_type": str(fit.cov_type)}
    if optimizer:
        options["optimizer"] = str(optimizer)
    if settings.get("maxiter") is not None:
        options["max_iterations"] = int(settings["maxiter"])
    spec.update(
        {
            "weights": None,
            "offset": off,
            "clusters": extra["clusters"],
            "sample": sample,
            "options": options,
        }
    )
    program_spec(spec, call, program)
    metrics = {
        "nobs": int(fit.nobs),
        "df_residual": _num(fit.df_resid),
        "df_model": _num(fit.df_model),
        "log_lik": _num(fit.llf),
        "log_lik_null": _num(fit.llnull),
        "pseudo_r2": _num(fit.prsquared),
        "aic": _num(fit.aic),
        "bic": _num(fit.bic),
        "conf_level": conf_level,
    }
    tests = []
    if fit.df_model > 0 and np.isfinite(float(fit.llr)):
        tests.append(
            {
                "category": "model",
                "name": "likelihood_ratio",
                "origin": "estimation",
                "statistic": _num(fit.llr),
                "distribution": "chi2",
                "df": _num(fit.df_model),
                "p_value": _num(fit.llr_pvalue),
            }
        )
    converged = bool(retvals.get("converged", True))
    numerics: dict[str, Any] = {"kind": "object", "iterative": True, "converged": converged}
    if optimizer:
        numerics["algorithm"] = str(optimizer)
    if retvals.get("iterations") is not None:
        numerics["iterations"] = int(retvals["iterations"])
    status = "ok"
    if not converged:
        status = "warning"
        msgs.append(
            {
                "level": "warning",
                "code": "not_converged",
                "source": "statsmodels",
                "message": "the ML fit did not converge",
            }
        )
    extra_rows = {"alpha": {"component": "auxiliary"}} if mname == "NegativeBinomial" else None
    return frame(
        estimator={"family": "glm", "method": "mle", "distribution": dist, "link": link},
        responses=[str(model.endog_names)],
        profiles=["inference/0.1", "glm/0.1"],
        specification=spec,
        metrics=metrics,
        parameters=parameters(terms, *est, extra=extra_rows),
        structures={"vcov": [V], "numerics": numerics},
        software_list=software("statsmodels", ["numpy", "scipy", "pandas"], engine),
        data_entry=_sm_data_entry(data, sample),
        tests=tests,
        messages=msgs,
        status=status,
        identifying=identifying,
        publication=publication,
        data_info=data_info,
    )


def from_statsmodels(fit, data=None, **kwargs) -> dict:
    """The estrec record for a statsmodels fit: OLS, WLS, GLS, GLM, Logit, Probit, Poisson,
    NegativeBinomial or ConditionalLogit. Keyword arguments go to the model's writer
    (`regression_record`, `glm_record`, `discrete_record`, `conditional_logit_record`)."""
    from statsmodels.discrete.conditional_models import ConditionalLogit
    from statsmodels.genmod.generalized_linear_model import GLM

    model = getattr(fit, "model", None)
    name = type(model).__name__ if model is not None else type(fit).__name__
    if isinstance(model, ConditionalLogit):
        return conditional_logit_record(fit, data, **kwargs)
    if isinstance(model, GLM):
        return glm_record(fit, data, **kwargs)
    if name in ("OLS", "WLS", "GLS"):
        return regression_record(fit, data, **kwargs)
    if name in _DISCRETE:
        return discrete_record(fit, data, **kwargs)
    raise NotImplementedError(
        f"estrec writes statsmodels OLS, WLS, GLS, GLM, Logit, Probit, Poisson, NegativeBinomial "
        f"and ConditionalLogit fits, not {name}"
    )
