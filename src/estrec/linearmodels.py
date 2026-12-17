# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Ted Matherly and the estrec contributors
"""linearmodels fits -> estrec records. Use it through `estrec.from_linearmodels`:

    from linearmodels import PanelOLS, IV2SLS
    import estrec as ef

    fit = PanelOLS.from_formula("y ~ x + EntityEffects + TimeEffects", panel).fit(
        cov_type="clustered", cluster_entity=True)
    ef.write(ef.from_linearmodels(fit), "fit.estrec.json")

    fit = IV2SLS.from_formula("y ~ 1 + w + [x ~ z1 + z2]", d).fit(cov_type="robust")
    ef.write(ef.from_linearmodels(fit, d), "iv.estrec.json")

Written against linearmodels 7.1. It writes PanelOLS (inference/0.1, and linear-fe/0.1 with
effects), PooledOLS (inference/0.1), AbsorbingLS (inference/0.1, linear-fe/0.1), and IV2SLS,
IVLIML and IVGMM (inference/0.1, iv/0.1 with endogenous regressors). RandomEffects,
BetweenOLS, FirstDifferenceOLS, FamaMacBeth and the system estimators raise
NotImplementedError.

Small-sample conventions are linearmodels': with `debiased` (PanelOLS's default, off for the
IV and absorbing estimators) the covariance is scaled by N / (N - K - effects df), and tests are
t on df_resid; without it there is no N/(N-K) factor (effects df still count in PanelOLS) and
tests are z. PanelOLS's clustered covariance has no G/(G-1) unless `group_debias=True`; the IV
and absorbing ones with `debiased` use G/(G-1) (N-1)/(N-K). PanelOLS keeps its covariance
estimator, so the record gives the exact factor; the others don't keep the absorbed df, which is
recomputed as linearmodels does.

Cluster variables: PanelOLS's `cluster_entity`/`cluster_time` are named after the panel index;
other clusters are kept only as arrays, so they're found as an equal column of `data` or named by
`cluster=`. linearmodels is not a dependency of estrec: this module is imported only when called.
"""

from __future__ import annotations

from typing import Any

import numpy as np

from ._fits import column_name, frame, nunique, parameters, program_spec, software, vcov
from .pyfixest import _num

_DEPS = ["numpy", "scipy", "pandas", "formulaic"]


def _inference(fit, conf_level: float):
    b = np.asarray(fit.params, dtype=float)
    se = np.asarray(fit.std_errors, dtype=float)
    stat = np.asarray(fit.tstats, dtype=float)
    p = np.asarray(fit.pvalues, dtype=float)
    ci = np.asarray(fit.conf_int(level=conf_level), dtype=float)
    return b, se, stat, p, ci[:, 0], ci[:, 1]


def _wald(ts, category, name, vtype=None, **extra) -> dict | None:
    """A linearmodels WaldTestStatistic as a test."""
    if ts is None or not np.isfinite(float(ts.stat)):
        return None
    out: dict[str, Any] = {"category": category, "name": name, "origin": "estimation", **extra}
    out["statistic"] = _num(float(ts.stat))
    dist = str(ts.dist_name)
    if dist.startswith("F"):
        out["distribution"] = "F"
        out["df1"] = _num(ts.df)
        out["df2"] = _num(ts.df_denom)
    else:
        out["distribution"] = "chi2"
        out["df"] = _num(ts.df)
    out["p_value"] = _num(float(ts.pval))
    if vtype:
        out["vcov"] = vtype
    return out


def _cluster_names(cols, cluster, data, known=None) -> list[str]:
    """Names for cluster columns: known arrays (panel index levels), `cluster=`, or `data`."""
    if cluster is not None:
        return [cluster] if isinstance(cluster, str) else [str(c) for c in cluster]
    names = []
    for c in cols:
        found = None
        for kname, karr in (known or {}).items():
            if karr is not None and len(karr) == len(c) and np.array_equal(np.asarray(karr).ravel(), c):
                found = kname
                break
        found = found or column_name(c, data)
        if not found:
            raise ValueError(
                "can't tell the cluster variables' names from the fit: pass cluster='<column>' (or a list)"
            )
        names.append(found)
    return names


def _split_clusters(arr) -> list[np.ndarray]:
    a = np.asarray(arr)
    if a.ndim == 1:
        return [a]
    if a.shape[1] == 1:
        return [a[:, 0]]
    return [a[:, j] for j in range(a.shape[1])]


# ---- panel: PanelOLS, PooledOLS ----


def _panel_vcov(fit, terms, cluster, data) -> tuple[dict, list[str]]:
    V = np.asarray(fit.cov, dtype=float)
    o = getattr(getattr(fit, "_deferred_cov", None), "__self__", None)
    debiased = bool(getattr(fit, "_debiased", False))
    df_t = fit.df_resid if debiased else None
    conv = f"linearmodels debiased={debiased}"
    name = str(getattr(fit, "_cov_type", "") or getattr(o, "_name", ""))
    if o is None:
        return vcov(terms, V, name or "unknown", conv, None, df_t=df_t), []
    k, extra = int(o._nvar), int(o._extra_df)
    denom = "N" + (f" - {extra}" if extra else "") + (" - K" if debiased else "")
    factors = {"N / (N - effects df" + (" - K)" if debiased else ")"): _num(float(o._scale))}
    k_counts = {"K": k, "effects df": extra}
    if name == "Unadjusted":
        out = vcov(terms, V, "iid", conv, f"sigma^2 = RSS / ({denom})", df_t=df_t, factors=factors)
        out["ssc"]["K_counts"] = k_counts
        return out, []
    if name == "Robust":
        vt = "HC0" if o._scale == 1 else "HC1"
        out = vcov(terms, V, vt, conv, f"N / ({denom})", tool_type="robust", df_t=df_t, factors=factors)
        out["ssc"]["K_counts"] = k_counts
        return out, []
    if name == "Clustered":
        cols = _split_clusters(o._clusters)
        idx = fit.model.dependent.index
        known = {
            str(idx.names[0] or "entity"): np.asarray(o._entity_ids).ravel()
            if o._entity_ids is not None
            else None,
            str(idx.names[1] or "time"): np.asarray(o._time_ids).ravel() if o._time_ids is not None else None,
        }
        names = _cluster_names(cols, cluster, data, known)
        gd = bool(getattr(o, "_group_debias", False))
        if gd:
            factors["G / (G - 1)"] = "per clustering"
        formula = ("G / (G - 1) * " if gd else "") + f"N / ({denom})"
        if len(cols) > 1:
            formula = f"V(A) + V(B) - V(A and B), each times {formula}"
            vt = "twoway"
        else:
            vt = "CRV1" if (gd or o._scale != 1) else "CRV0"
        out = vcov(
            terms,
            V,
            vt,
            conv,
            formula,
            tool_type="clustered",
            cluster=names,
            n_clusters={nm: nunique(c) for nm, c in zip(names, cols)},
            df_t=df_t,
            factors=factors,
        )
        out["ssc"]["K_counts"] = k_counts
        return out, names
    if name == "Driscoll-Kraay":
        bw = getattr(o, "_bw", None)
        tt = f"Driscoll-Kraay ({getattr(o, '_kernel', '')} kernel, bandwidth {bw})"
        return vcov(terms, V, "DK", conv, f"N / ({denom})", tool_type=tt, df_t=df_t, factors=factors), []
    if name == "Autocorrelation Consistent":
        bw = getattr(o, "_bw", None)
        tt = f"kernel ({getattr(o, '_kernel', '')} kernel, bandwidth {bw})"
        return vcov(terms, V, "HAC", conv, f"N / ({denom})", tool_type=tt, df_t=df_t, factors=factors), []
    return vcov(terms, V, name, conv, None, df_t=df_t), []


def _info_size(info) -> dict | None:
    if info is None:
        return None
    return {
        "min": _num(float(info["min"])),
        "mean": _num(float(info["mean"])),
        "max": _num(float(info["max"])),
    }


def panel_record(
    fit,
    data=None,
    *,
    cluster=None,
    call: str | None = None,
    conf_level: float = 0.95,
    identifying: bool = True,
    publication: dict | None = None,
    program: str | dict | None = None,
    data_info: dict | None = None,
) -> dict:
    """The estrec record for a linearmodels PanelOLS or PooledOLS fit."""
    model = fit.model
    mname = type(model).__name__
    terms = [str(t) for t in fit.params.index]
    est = _inference(fit, conf_level)
    V, clusters = _panel_vcov(fit, terms, cluster, data)
    idx = model.dependent.index
    effects = mname == "PanelOLS" and bool(model.entity_effects or model.time_effects or model.other_effects)

    # Sample: rows before missing values, singletons
    n_orig = int(np.prod(model._original_shape[:2])) if hasattr(model, "_original_shape") else None
    not_null = np.asarray(model.not_null) if hasattr(model, "not_null") else None
    n_rows = int(not_null.sum()) if not_null is not None else int(fit.nobs)
    sing = getattr(model, "_singleton_index", None)
    n_sing = int(np.asarray(sing).sum()) if sing is not None else 0
    dropped: dict[str, int] = {"missing": (len(not_null) - n_rows) if not_null is not None else 0}
    if effects:
        dropped["singletons"] = n_sing
    rows_input = len(not_null) if not_null is not None else (n_orig or int(fit.nobs))

    fes = []
    if effects:
        if model.entity_effects:
            fes.append(
                {
                    "kind": "object",
                    "name": str(idx.names[0] or "entity"),
                    "levels": int(fit.entity_info["total"]),
                    "group_size": _info_size(fit.entity_info),
                }
            )
        if model.time_effects:
            fes.append(
                {
                    "kind": "object",
                    "name": str(idx.names[1] or "time"),
                    "levels": int(fit.time_info["total"]),
                    "group_size": _info_size(fit.time_info),
                }
            )
        if model.other_effects:
            cats = getattr(model, "_other_effect_cats", None)
            frame_ = cats.dataframe if cats is not None else None
            if frame_ is not None:
                for c in frame_.columns:
                    fes.append({"kind": "object", "name": str(c), "levels": nunique(frame_[c])})

    weighted = bool(getattr(model, "_is_weighted", False))
    spec: dict[str, Any] = {}
    if getattr(model, "formula", None):
        spec["formula"] = {"text": str(model.formula), "syntax": "linearmodels"}
    spec.update(
        {
            "terms": terms,
            "weights": {"variable": "(weights)", "type": "analytic"} if weighted else None,
            "fixed_effects": [fe["name"] for fe in fes],
            "clusters": clusters,
            "sample": {"restriction": None, "rows_input": rows_input, "dropped": dropped},
            "options": {
                "cov_type": str(getattr(fit, "_cov_type", "")),
                "debiased": bool(getattr(fit, "_debiased", False)),
            },
        }
    )
    if effects:
        spec["options"]["drop_singletons"] = not bool(getattr(model, "_singletons", True))
        spec["options"]["drop_absorbed"] = bool(getattr(model, "_drop_absorbed", False))
    program_spec(spec, call, program)

    metrics: dict[str, Any] = {
        "nobs": int(fit.nobs),
        "df_residual": _num(fit.df_resid),
        "df_model": _num(fit.df_model),
        "r2": _num(fit.rsquared),
        "r2_between": _num(fit.rsquared_between),
        "r2_overall": _num(fit.rsquared_overall),
        "rss": _num(fit.resid_ss),
        "tss": _num(fit.total_ss),
        "sigma": _num(float(np.sqrt(fit.s2))),
        "log_lik": _num(fit.loglik),
        "conf_level": conf_level,
    }
    if effects:
        metrics["r2_within"] = _num(fit.rsquared_within)
        metrics["r2_inclusive"] = _num(fit.rsquared_inclusive)
        metrics["n_singletons"] = n_sing

    tests = []
    t = _wald(fit.f_statistic_robust, "model", "f" if V["type"] == "iid" else "wald", V["type"])
    if t:
        tests.append(t)
    if effects:
        t = _wald(getattr(fit, "f_pooled", None), "fixed_effects", "f")
        if t:
            t["options"] = {"vcov": "homoskedastic"}  # linearmodels' pooled F ignores cov_type
            tests.append(t)

    structures: dict[str, Any] = {"vcov": [V]}
    profiles = ["inference/0.1"]
    if effects:
        structures["fixed_effects"] = [{k: v for k, v in fe.items() if v is not None} for fe in fes]
        profiles.append("linear-fe/0.1")
    msgs = []
    if weighted:
        msgs.append(
            {
                "level": "info",
                "code": "unnamed_variable",
                "source": "estrec",
                "message": "linearmodels doesn't keep the weights' name",
            }
        )
    return frame(
        estimator={"family": "linear", "method": "wls" if weighted else "ols"},
        responses=[str(model.dependent.vars[0])],
        profiles=profiles,
        specification=spec,
        metrics=metrics,
        parameters=parameters(terms, *est),
        structures=structures,
        software_list=software("linearmodels", _DEPS),
        data_entry={"role": "estimation", "rows": rows_input},
        tests=tests,
        messages=msgs,
        identifying=identifying,
        publication=publication,
        data_info=data_info,
    )


# ---- IV2SLS, IVLIML, IVGMM, OLS (IV2SLS without endogenous), AbsorbingLS ----


def _absorbed_df(fit) -> int | None:
    """The absorbed df linearmodels' debiased covariance subtracted (AbsorbingLS only)."""
    model = fit.model
    if not hasattr(model, "_absorbed_df"):
        return 0
    try:
        from linearmodels.iv.covariance import (
            ClusteredCovariance,
            HeteroskedasticCovariance,
            HomoskedasticCovariance,
            KernelCovariance,
        )

        cls = {
            "unadjusted": HomoskedasticCovariance,
            "homoskedastic": HomoskedasticCovariance,
            "robust": HeteroskedasticCovariance,
            "heteroskedastic": HeteroskedasticCovariance,
            "clustered": ClusteredCovariance,
            "kernel": KernelCovariance,
        }[str(fit.cov_type)]
        return int(model._absorbed_df(cls, fit.cov_config.get("clusters")))
    except (ImportError, KeyError, AttributeError, TypeError, ValueError):
        return None


def _iv_vcov(fit, terms, cluster, data, gmm: bool) -> tuple[dict, list[str]]:
    V = np.asarray(fit.cov, dtype=float)
    ct = str(fit.cov_type)
    cfg = dict(fit.cov_config or {})
    debiased = bool(fit.debiased)
    df_t = fit.df_resid if debiased else None
    conv = f"linearmodels debiased={debiased}"
    extra = _absorbed_df(fit) if debiased else 0
    k_txt = "K" if not extra else (f"K - {extra}" if extra is not None else "K - absorbed df")
    if gmm:
        # IVGMM's covariance depends on its weighting matrix as well; recorded by name
        tt = f"{ct} (GMM, weight_type {getattr(fit, 'weight_type', None) or cfg.get('weight_type', '')})".strip()
        return vcov(
            terms, V, {"robust": "HC0", "unadjusted": "iid"}.get(ct, ct), conv, None, tool_type=tt, df_t=df_t
        ), []
    if ct in ("unadjusted", "homoskedastic"):
        f = f"sigma^2 = RSS / (N - {k_txt})" if debiased else "sigma^2 = RSS / N"
        return vcov(terms, V, "iid", conv, f, df_t=df_t), []
    if ct in ("robust", "heteroskedastic"):
        f = f"N / (N - {k_txt})" if debiased else "none"
        return vcov(terms, V, "HC1" if debiased else "HC0", conv, f, tool_type="robust", df_t=df_t), []
    if ct == "clustered":
        cols = _split_clusters(cfg.get("clusters"))
        names = _cluster_names(cols, cluster, data)
        f = f"G / (G - 1) * (N - 1) / (N - {k_txt})" if debiased else "none"
        if len(cols) > 1:
            return (
                vcov(
                    terms,
                    V,
                    "twoway",
                    conv,
                    f"V(A) + V(B) - V(A and B), each times {f}",
                    tool_type="clustered",
                    cluster=names,
                    n_clusters={nm: nunique(c) for nm, c in zip(names, cols)},
                    df_t=df_t,
                ),
                names,
            )
        return (
            vcov(
                terms,
                V,
                "CRV1" if debiased else "CRV0",
                conv,
                f,
                tool_type="clustered",
                cluster=names,
                n_clusters={names[0]: nunique(cols[0])},
                df_t=df_t,
            ),
            names,
        )
    if ct == "kernel":
        tt = f"kernel ({cfg.get('kernel', '')}, bandwidth {cfg.get('bandwidth')})"
        f = f"N / (N - {k_txt})" if debiased else "none"
        return vcov(terms, V, "HAC", conv, f, tool_type=tt, df_t=df_t), []
    return vcov(terms, V, ct, conv, None, df_t=df_t), []


def iv_record(
    fit,
    data=None,
    *,
    cluster=None,
    call: str | None = None,
    conf_level: float = 0.95,
    identifying: bool = True,
    publication: dict | None = None,
    program: str | dict | None = None,
    data_info: dict | None = None,
) -> dict:
    """The estrec record for a linearmodels IV2SLS, IVLIML, IVGMM or AbsorbingLS fit."""
    model = fit.model
    mname = type(model).__name__
    absorbing = mname == "AbsorbingLS"
    terms = [str(t) for t in fit.params.index]
    est = _inference(fit, conf_level)
    V, clusters = _iv_vcov(fit, terms, cluster, data, gmm=mname == "IVGMM")
    endog = [] if absorbing else [str(c) for c in model.endog.cols]
    instruments = [] if absorbing else [str(c) for c in model.instruments.cols]
    is_iv = bool(endog)

    n_used = int(fit.nobs)
    drop_locs = getattr(model, "_drop_locs", None)
    if drop_locs is None:
        n_miss = 0
    else:
        dl = np.asarray(drop_locs)
        n_miss = int(dl.sum()) if dl.dtype == bool else len(dl)
    rows_input = n_used + n_miss
    dropped: dict[str, int] = {"missing": n_miss}
    if data is not None and len(data) > rows_input:
        dropped["other"] = len(data) - rows_input
        rows_input = len(data)

    spec: dict[str, Any] = {}
    if getattr(model, "formula", None):
        spec["formula"] = {"text": str(model.formula), "syntax": "linearmodels"}
    weighted = bool(getattr(model, "_is_weighted", False))
    spec["terms"] = terms
    if is_iv:
        spec["endogenous"] = endog
        spec["instruments"] = instruments
    fes = []
    if absorbing:
        cat = model._absorb_inter.cat if getattr(model, "_absorb_inter", None) is not None else None
        if cat is not None:
            for c in cat.columns:
                fes.append({"kind": "object", "name": str(c), "levels": nunique(cat[c])})
        if getattr(model, "_interactions", None):
            fes.append({"kind": "object", "name": "(interactions)"})
        spec["fixed_effects"] = [fe["name"] for fe in fes]
    spec.update(
        {
            "weights": {"variable": "(weights)", "type": "analytic"} if weighted else None,
            "clusters": clusters,
            "sample": {"restriction": None, "rows_input": rows_input, "dropped": dropped},
            "options": {"cov_type": str(fit.cov_type), "debiased": bool(fit.debiased)},
        }
    )
    if absorbing:
        spec["options"]["drop_singletons"] = False
    program_spec(spec, call, program)

    metrics: dict[str, Any] = {
        "nobs": n_used,
        "df_residual": _num(fit.df_resid),
        "df_model": _num(fit.df_model),
        "r2": _num(fit.rsquared),
        "adj_r2": _num(fit.rsquared_adj),
        "rss": _num(fit.resid_ss),
        "tss": _num(fit.total_ss),
        "sigma": _num(float(np.sqrt(fit.s2))),
        "conf_level": conf_level,
    }
    if absorbing:
        metrics["r2_absorbed"] = _num(fit.absorbed_rsquared)
        metrics["df_absorbed"] = _num(fit.df_absorbed)
        metrics["n_singletons"] = 0
    if mname == "IVLIML":
        metrics["kappa"] = _num(float(fit.kappa))

    tests = []
    t = _wald(fit.f_statistic, "model", "f" if V["type"] == "iid" else "wald", V["type"])
    if t:
        tests.append(t)
    structures: dict[str, Any] = {"vcov": [V]}
    if is_iv:
        diag = fit.first_stage.diagnostics
        per = []
        for en in endog:
            row = diag.loc[en]
            per.append(
                {
                    "endogenous": en,
                    "r2": _num(float(row["rsquared"])),
                    "partial_r2": _num(float(row["partial.rsquared"])),
                    "shea_partial_r2": _num(float(row["shea.rsquared"])),
                }
            )
            dist = str(row["f.dist"])
            ft: dict[str, Any] = {
                "category": "first_stage",
                "name": "f" if V["type"] == "iid" else "wald",
                "origin": "estimation",
                "component": "first_stage",
                "response": en,
                "statistic": _num(float(row["f.stat"])),
            }
            inner = dist[dist.find("(") + 1 : dist.rfind(")")].split(",")
            if dist.startswith("F"):
                ft.update({"distribution": "F", "df1": _num(float(inner[0])), "df2": _num(float(inner[1]))})
            else:
                ft.update({"distribution": "chi2", "df": _num(float(inner[0]))})
            ft["p_value"] = _num(float(row["f.pval"]))
            ft["vcov"] = V["type"]
            tests.append(ft)
        structures["first_stage"] = {"kind": "object", "per_endogenous": per}
    if absorbing:
        structures["fixed_effects"] = fes

    method = {"IV2SLS": "2sls", "IVLIML": "liml", "IVGMM": "gmm", "AbsorbingLS": "ols"}.get(mname, "ols")
    if not is_iv and mname == "IV2SLS":
        method = "ols"
    profiles = ["inference/0.1"]
    if is_iv:
        profiles.append("iv/0.1")
    if absorbing:
        profiles.append("linear-fe/0.1")
    entry: dict[str, Any] = {"role": "estimation", "rows": rows_input}
    if data is not None:
        entry["columns"] = [str(c) for c in data.columns]
    msgs = []
    if absorbing:
        msgs.append(
            {
                "level": "info",
                "code": "singletons_kept",
                "source": "linearmodels",
                "message": "AbsorbingLS doesn't drop singletons",
            }
        )
    return frame(
        estimator={"family": "linear", "method": ("w" + method if weighted and method == "ols" else method)},
        responses=[str(model.dependent.cols[0])],
        profiles=profiles,
        specification=spec,
        metrics=metrics,
        parameters=parameters(terms, *est),
        structures=structures,
        software_list=software("linearmodels", _DEPS),
        data_entry=entry,
        tests=tests,
        messages=msgs,
        identifying=identifying,
        publication=publication,
        data_info=data_info,
    )


def from_linearmodels(fit, data=None, **kwargs) -> dict:
    """The estrec record for a linearmodels fit: PanelOLS, PooledOLS, AbsorbingLS, IV2SLS,
    IVLIML or IVGMM. Keyword arguments go to `panel_record` or `iv_record`."""
    name = type(getattr(fit, "model", None)).__name__
    if name in ("PanelOLS", "PooledOLS"):
        return panel_record(fit, data, **kwargs)
    if name in ("IV2SLS", "IVLIML", "IVGMM", "AbsorbingLS"):
        return iv_record(fit, data, **kwargs)
    raise NotImplementedError(
        f"estrec writes linearmodels PanelOLS, PooledOLS, AbsorbingLS, IV2SLS, IVLIML and IVGMM fits, not {name}"
    )


__all__ = ["from_linearmodels", "iv_record", "panel_record"]
