"""statsmodels and linearmodels -> records: the numbers are the fit's, every record validates,
and each recorded small-sample formula reproduces the tool's vcov when applied to a sandwich
rebuilt here from scratch (LSDV for the fixed-effect models, explicit 2SLS for IV). R checks
(when Rscript with fixest and sandwich is available) compare estimates and SEs across tools."""

from __future__ import annotations

import json
import shutil
import subprocess
import warnings

import numpy as np
import pytest

import estrec as ef

pd = pytest.importorskip("pandas")


def _errors(rec):
    return [str(i) for i in ef.validate(rec) if i.level == "error"]


def _col(rec, k):
    return [p.get(k) for p in rec["parameters"]]


def _V(rec, i=0):
    return np.asarray(rec["structures"]["vcov"][i]["data"], dtype=float)


def _meat(X, e, g):
    m = np.zeros((X.shape[1], X.shape[1]))
    for lev in np.unique(g):
        s = X[g == lev].T @ e[g == lev]
        m += np.outer(s, s)
    return m


def _dummies(*cols):
    out = []
    for j, c in enumerate(cols):
        dm = pd.get_dummies(pd.Series(c).astype("category")).to_numpy(dtype=float)
        out.append(dm if j == 0 else dm[:, 1:])
    return np.hstack(out)


def _partial(X, D):
    return X - D @ np.linalg.lstsq(D, X, rcond=None)[0]


@pytest.fixture(scope="module")
def cs():
    rng = np.random.default_rng(42)
    n = 400
    d = pd.DataFrame(
        {
            "x": rng.normal(size=n),
            "z": rng.normal(size=n),
            "g": rng.integers(0, 30, n),
            "h": rng.integers(0, 6, n),
            "f": rng.choice(list("abc"), n),
            "w": rng.uniform(0.5, 2, n),
        }
    )
    d["y"] = 1 + d.x - 0.5 * d.z + rng.normal(size=n)
    d["c"] = rng.poisson(np.exp(0.2 + 0.3 * d.x))
    d["b"] = (rng.random(n) < 1 / (1 + np.exp(-0.5 * d.x))).astype(int)
    d.loc[7, "z"] = np.nan
    return d


# ---------------------------------------------------------------- statsmodels

sm = pytest.importorskip("statsmodels.api")
smf = pytest.importorskip("statsmodels.formula.api")


def test_ols_iid(cs):
    fit = smf.ols("y ~ x + z + C(f)", cs).fit()
    rec = ef.from_statsmodels(fit, cs, identifying=False)
    assert not _errors(rec)
    assert rec["meta"]["profiles"] == ["inference/0.1"]
    assert rec["meta"]["estimator"] == {"family": "linear", "method": "ols"}
    assert _col(rec, "estimate") == pytest.approx(fit.params.to_numpy(), rel=1e-14)
    assert _col(rec, "std_error") == pytest.approx(fit.bse.to_numpy(), rel=1e-14)
    assert _col(rec, "p_value") == pytest.approx(fit.pvalues.to_numpy(), rel=1e-12)
    v = rec["structures"]["vcov"][0]
    assert v["type"] == "iid" and v["df_t"] == fit.df_resid
    assert rec["parameters"][0]["canonical"]["name"] == "(Intercept)"
    assert rec["parameters"][1]["canonical"]["factors"] == [{"variable": "f", "level": "b"}]
    assert rec["specification"]["sample"]["dropped"] == {"missing": 1}
    assert rec["specification"]["sample"]["rows_input"] == len(cs)
    m = rec["metrics"]
    assert m["r2"] == pytest.approx(fit.rsquared) and m["sigma"] == pytest.approx(np.sqrt(fit.mse_resid))
    t = rec["tests"][0]
    assert t["name"] == "f" and t["statistic"] == pytest.approx(fit.fvalue) and t["df2"] == fit.df_resid


def test_ols_cluster_formula(cs):
    d = cs.dropna()
    fit = smf.ols("y ~ x + z", d).fit(cov_type="cluster", cov_kwds={"groups": d.g})
    rec = ef.from_statsmodels(fit, d, identifying=False)
    assert not _errors(rec)
    v = rec["structures"]["vcov"][0]
    assert v["type"] == "CRV1" and v["cluster"] == ["g"] and v["n_clusters"] == {"g": d.g.nunique()}
    assert v["ssc"]["formula"] == "G / (G - 1) * (N - 1) / (N - K)"
    assert "df_t" not in v  # z tests unless use_t
    X = np.column_stack([np.ones(len(d)), d.x, d.z])
    e = fit.resid.to_numpy()
    B = np.linalg.inv(X.T @ X)
    N, K, G = len(d), 3, d.g.nunique()
    assert _V(rec) == pytest.approx(
        G / (G - 1) * (N - 1) / (N - K) * B @ _meat(X, e, d.g.to_numpy()) @ B, rel=1e-10
    )


def test_wls_names_weights_from_data(cs):
    d = cs.dropna()
    fit = smf.wls("y ~ x", d, weights=d.w).fit(cov_type="HC1")
    rec = ef.from_statsmodels(fit, d, identifying=False)
    assert not _errors(rec)
    assert rec["specification"]["weights"] == {"variable": "w", "type": "analytic"}
    assert rec["structures"]["vcov"][0]["type"] == "HC1"


def test_glm_hc_is_hc0(cs):
    """statsmodels computes HC0 for a GLM whatever HCn is asked for: the record says so."""
    f1 = smf.glm("c ~ x", cs, family=sm.families.Poisson(), exposure=cs.w).fit(cov_type="HC1")
    f0 = smf.glm("c ~ x", cs, family=sm.families.Poisson(), exposure=cs.w).fit(cov_type="HC0")
    rec = ef.from_statsmodels(f1, cs, identifying=False)
    assert not _errors(rec)
    v = rec["structures"]["vcov"][0]
    assert v["type"] == "HC0" and v["tool_type"] == "HC1"
    assert _col(rec, "std_error") == pytest.approx(f0.bse.to_numpy(), rel=1e-14)
    assert rec["meta"]["estimator"] == {
        "family": "glm",
        "method": "irls",
        "distribution": "poisson",
        "link": "log",
    }
    assert rec["specification"]["offset"] == {"variable": "w", "exposure": True}
    assert rec["structures"]["numerics"]["converged"] is True
    assert rec["metrics"]["deviance"] == pytest.approx(f1.deviance)


def test_discrete(cs):
    fit = smf.logit("b ~ x + z", cs).fit(disp=False)
    rec = ef.from_statsmodels(fit, cs, identifying=False)
    assert not _errors(rec)
    assert rec["meta"]["profiles"] == ["inference/0.1", "glm/0.1"]
    assert rec["structures"]["vcov"][0]["type"] == "oim"
    t = rec["tests"][0]
    assert t["name"] == "likelihood_ratio" and t["statistic"] == pytest.approx(fit.llr) and t["df"] == 2
    assert rec["metrics"]["pseudo_r2"] == pytest.approx(fit.prsquared)
    assert rec["structures"]["numerics"]["iterations"] == fit.mle_retvals["iterations"]
    nb = smf.negativebinomial("c ~ x", cs).fit(disp=False)
    r2 = ef.from_statsmodels(nb, cs, identifying=False)
    assert not _errors(r2)
    assert r2["parameters"][-1]["term"] == "alpha" and r2["parameters"][-1]["component"] == "auxiliary"
    pr = smf.probit("b ~ x", cs).fit(disp=False, cov_type="cluster", cov_kwds={"groups": cs.g})
    r3 = ef.from_statsmodels(pr, cs, identifying=False)
    assert r3["meta"]["estimator"]["link"] == "probit" and r3["structures"]["vcov"][0]["type"] == "CRV1"


def test_cluster_names_needed(cs):
    d = cs.dropna()
    fit = smf.ols("y ~ x", d).fit(cov_type="cluster", cov_kwds={"groups": d.g.to_numpy()})
    with pytest.raises(ValueError, match="cluster"):
        ef.from_statsmodels(fit)
    assert ef.from_statsmodels(fit, d)["structures"]["vcov"][0]["cluster"] == ["g"]
    assert ef.from_statsmodels(fit, cluster="firm")["structures"]["vcov"][0]["cluster"] == ["firm"]


def test_statsmodels_refuses_others(cs):
    fit = smf.quantreg("y ~ x", cs.dropna()).fit()
    with pytest.raises(NotImplementedError):
        ef.from_statsmodels(fit)


# ---------------------------------------------------------------- linearmodels

lm = pytest.importorskip("linearmodels")


@pytest.fixture(scope="module")
def panel():
    rng = np.random.default_rng(7)
    N, T = 40, 5
    idx = pd.MultiIndex.from_product([range(N), range(T)], names=["firm", "year"])
    p = pd.DataFrame(index=idx)
    p["x"] = rng.normal(size=N * T) + np.repeat(rng.normal(size=N), T)
    p["z"] = rng.normal(size=N * T)
    p["y"] = p.x - 0.5 * p.z + np.repeat(rng.normal(size=N), T) + rng.normal(size=N * T)
    return p


def test_panelols_twoway_fe_cluster(panel):
    fit = lm.PanelOLS.from_formula("y ~ x + z + EntityEffects + TimeEffects", panel).fit(
        cov_type="clustered", cluster_entity=True
    )
    rec = ef.from_linearmodels(fit, identifying=False)
    assert not _errors(rec)
    assert rec["meta"]["profiles"] == ["inference/0.1", "linear-fe/0.1"]
    fes = rec["structures"]["fixed_effects"]
    assert [(f["name"], f["levels"]) for f in fes] == [("firm", 40), ("year", 5)]
    assert rec["specification"]["options"]["drop_singletons"] is False
    v = rec["structures"]["vcov"][0]
    assert v["cluster"] == ["firm"] and v["type"] == "CRV1" and v["df_t"] == fit.df_resid
    assert _col(rec, "p_value") == pytest.approx(fit.pvalues.to_numpy(), rel=1e-12)
    # recorded factor x the plain cluster sandwich (LSDV) = linearmodels' vcov
    d = panel.reset_index()
    D = _dummies(d.firm, d.year)
    X = _partial(d[["x", "z"]].to_numpy(), D)
    yt = _partial(d[["y"]].to_numpy(), D).ravel()
    e = yt - X @ np.asarray(fit.params)
    B = np.linalg.inv(X.T @ X)
    factor = next(iter(v["ssc"]["factors"].values()))
    assert _V(rec) == pytest.approx(factor * B @ _meat(X, e, d.firm.to_numpy()) @ B, rel=1e-8)
    names = {(t["category"], t["name"]) for t in rec["tests"]}
    assert names == {("model", "wald"), ("fixed_effects", "f")}


def test_panelols_singletons(panel):
    p = panel.drop(index=[(0, y) for y in range(1, 5)])  # firm 0 keeps one row
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        fit = lm.PanelOLS.from_formula("y ~ x + EntityEffects", p, singletons=False).fit()
    rec = ef.from_linearmodels(fit, identifying=False)
    assert not _errors(rec)
    assert (
        rec["metrics"]["n_singletons"] == 1 and rec["specification"]["sample"]["dropped"]["singletons"] == 1
    )
    assert rec["specification"]["options"]["drop_singletons"] is True
    assert rec["metrics"]["nobs"] == len(p) - 1


def test_iv2sls_cluster_formula(panel):
    rng = np.random.default_rng(3)
    d = panel.reset_index()
    d["z1"] = rng.normal(size=len(d))
    d["z2"] = rng.normal(size=len(d))
    d["xe"] = d.x + d.z1 + 0.5 * d.z2 + rng.normal(size=len(d))
    fit = lm.IV2SLS.from_formula("y ~ 1 + z + [xe ~ z1 + z2]", d).fit(
        cov_type="clustered", clusters=d.firm, debiased=True
    )
    rec = ef.from_linearmodels(fit, d, identifying=False)
    assert not _errors(rec)
    assert rec["meta"]["profiles"] == ["inference/0.1", "iv/0.1"]
    assert rec["specification"]["endogenous"] == ["xe"] and rec["specification"]["instruments"] == [
        "z1",
        "z2",
    ]
    v = rec["structures"]["vcov"][0]
    assert v["type"] == "CRV1" and v["cluster"] == ["firm"]
    assert v["ssc"]["formula"] == "G / (G - 1) * (N - 1) / (N - K)"
    X = np.column_stack([np.ones(len(d)), d.z, d.xe])
    Z = np.column_stack([np.ones(len(d)), d.z, d.z1, d.z2])
    Xh = Z @ np.linalg.lstsq(Z, X, rcond=None)[0]
    e = d.y.to_numpy() - X @ np.asarray(fit.params)
    B = np.linalg.inv(Xh.T @ Xh)
    N, K, G = len(d), 3, d.firm.nunique()
    assert _V(rec) == pytest.approx(
        G / (G - 1) * (N - 1) / (N - K) * B @ _meat(Xh, e, d.firm.to_numpy()) @ B, rel=1e-8
    )
    fs = [t for t in rec["tests"] if t["category"] == "first_stage"]
    assert len(fs) == 1 and fs[0]["response"] == "xe"
    per = rec["structures"]["first_stage"]["per_endogenous"][0]
    assert per["partial_r2"] == pytest.approx(
        float(fit.first_stage.diagnostics.loc["xe", "partial.rsquared"])
    )


def test_absorbing_formula(panel):
    d = panel.reset_index()
    fit = lm.AbsorbingLS(d.y, d[["x", "z"]], absorb=d[["firm", "year"]].astype("category")).fit(
        cov_type="clustered", clusters=d.firm, debiased=True
    )
    rec = ef.from_linearmodels(fit, d, identifying=False)
    assert not _errors(rec)
    assert [(f["name"], f["levels"]) for f in rec["structures"]["fixed_effects"]] == [
        ("firm", 40),
        ("year", 5),
    ]
    v = rec["structures"]["vcov"][0]
    D = _dummies(d.firm, d.year)
    X = _partial(d[["x", "z"]].to_numpy(), D)
    e = _partial(d[["y"]].to_numpy(), D).ravel() - X @ np.asarray(fit.params)
    B = np.linalg.inv(X.T @ X)
    N, K, G = len(d), 2, d.firm.nunique()
    extra = int(v["ssc"]["formula"].rsplit("- ", 1)[1].rstrip(")"))
    assert _V(rec) == pytest.approx(
        G / (G - 1) * (N - 1) / (N - K - extra) * B @ _meat(X, e, d.firm.to_numpy()) @ B, rel=1e-8
    )


def test_linearmodels_refuses_others(panel):
    fit = lm.RandomEffects.from_formula("y ~ 1 + x", panel).fit()
    with pytest.raises(NotImplementedError):
        ef.from_linearmodels(fit)


# ---------------------------------------------------------------- against R


def test_against_r(cs, panel, tmp_path):
    rscript = shutil.which("Rscript")
    if not rscript:
        pytest.skip("Rscript not found")
    probe = subprocess.run(
        [
            rscript,
            "-e",
            "quit(status = !all(sapply(c('fixest', 'sandwich', 'jsonlite'), requireNamespace, quietly = TRUE)))",
        ],
        check=False,
    )
    if probe.returncode:
        pytest.skip("R packages fixest, sandwich, jsonlite needed")
    d = cs.dropna()
    d.to_csv(tmp_path / "cs.csv", index=False)
    panel.reset_index().to_csv(tmp_path / "p.csv", index=False)
    (tmp_path / "fit.R").write_text(
        "a <- commandArgs(TRUE); d <- read.csv(a[1]); p <- read.csv(a[2])\n"
        "o <- lm(y ~ x + z, d); g <- glm(c ~ x, poisson, d)\n"
        "fe <- fixest::feols(y ~ x + z | firm + year, p)\n"
        "cat(jsonlite::toJSON(list(\n"
        "  ols_crv1 = unname(sqrt(diag(sandwich::vcovCL(o, cluster = ~g, type = 'HC1')))),\n"
        "  glm_b = unname(coef(g)), glm_hc0 = unname(sqrt(diag(sandwich::vcovHC(g, type = 'HC0')))),\n"
        "  fe_b = unname(coef(fe))), digits = NA))\n"
    )
    out = subprocess.run(
        [rscript, "--vanilla", str(tmp_path / "fit.R"), str(tmp_path / "cs.csv"), str(tmp_path / "p.csv")],
        capture_output=True,
        text=True,
        check=False,
    )
    if out.returncode:
        pytest.skip(f"R failed: {out.stderr[-300:]}")
    r = json.loads(out.stdout)
    o = ef.from_statsmodels(smf.ols("y ~ x + z", d).fit(cov_type="cluster", cov_kwds={"groups": d.g}), d)
    assert _col(o, "std_error") == pytest.approx(r["ols_crv1"], rel=1e-10)  # CRV1 = sandwich HC1
    g = ef.from_statsmodels(smf.glm("c ~ x", d, family=sm.families.Poisson()).fit(cov_type="HC1"), d)
    assert _col(g, "estimate") == pytest.approx(r["glm_b"], rel=1e-8)
    assert _col(g, "std_error") == pytest.approx(
        r["glm_hc0"], rel=1e-6
    )  # recorded HC0 is HC0 (IRLS stops differ)
    fe = ef.from_linearmodels(
        lm.PanelOLS.from_formula("y ~ x + z + EntityEffects + TimeEffects", panel).fit()
    )
    assert _col(fe, "estimate") == pytest.approx(r["fe_b"], rel=1e-10)
