"""statsmodels ConditionalLogit -> conditional-logit/0.1 records: the numbers are the fit's, the
dropped groups are counted, and the estimates equal R's survival::clogit (exact likelihood) on
the same data when Rscript with survival is available."""

from __future__ import annotations

import json
import shutil
import subprocess
import warnings

import numpy as np
import pytest

import estrec as ef

pytest.importorskip("statsmodels")
pd = pytest.importorskip("pandas")
import statsmodels.api as sm
from statsmodels.discrete.conditional_models import ConditionalLogit


@pytest.fixture(scope="module")
def data():
    """40 groups of 3-5 rows; group 0 all 0s and group 1 all 1s; some groups have 2 cases."""
    rng = np.random.default_rng(20261217)
    g = np.repeat(np.arange(40), rng.integers(3, 6, 40))
    n = len(g)
    d = pd.DataFrame(
        {"grp": g, "x1": rng.normal(size=n), "x2": rng.normal(size=n), "k": rng.integers(0, 3, n)}
    )
    eta = 0.8 * d.x1 - 0.5 * d.x2 + 0.3 * d.k
    d["y"] = (rng.random(n) < 1 / (1 + np.exp(-eta))).astype(int)
    d.loc[d.grp == 0, "y"] = 0
    d.loc[d.grp == 1, "y"] = 1
    for gg in range(2, 40):  # every other group has both outcomes
        rows = d.index[d.grp == gg]
        if d.y[rows].nunique() == 1:
            d.loc[rows[0], "y"] = 1 - d.y[rows[0]]
    return d


def _fit(d, formula="y ~ 0 + x1 + x2 + k"):
    # Newton: fit() ignores solver options, and its default BFGS stops at gtol 1e-5, ~1e-4 off R
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        return ConditionalLogit.from_formula(formula, groups="grp", data=d).fit(method="newton", disp=False)


def _errors(rec):
    return [i for i in ef.validate(rec) if i.level == "error"]


def test_conditional_logit(data):
    fit = _fit(data)
    rec = ef.from_statsmodels(fit, data, identifying=False)
    assert not _errors(rec)
    assert rec["meta"]["profiles"] == ["inference/0.1", "conditional-logit/0.1"]
    assert rec["meta"]["estimator"]["family"] == "conditional_logit"
    spec = rec["specification"]
    assert spec["groups"] == ["grp"]  # found in data
    assert spec["options"] == {"likelihood": "exact", "drop_uninformative": True, "optimizer": "newton"}
    assert spec["formula"]["text"] == "y ~ 0 + x1 + x2 + k"
    n0 = int((data.grp <= 1).sum())
    m = rec["metrics"]
    assert m["nobs"] == len(data) - n0 == fit.nobs
    assert m["n_dropped_uninformative"] == n0 and m["n_groups_dropped"] == 2 and m["n_groups"] == 38
    assert m["n_events"] == int(data.y[data.grp > 1].sum())
    assert spec["sample"] == {"restriction": None, "rows_input": len(data), "dropped": {"uninformative": n0}}
    assert m["log_lik"] == pytest.approx(fit.llf, rel=1e-14)
    assert m["log_lik_null"] == pytest.approx(fit.model.loglike(np.zeros(3)), rel=1e-14)
    b = [p["estimate"] for p in rec["parameters"]]
    assert b == pytest.approx(np.asarray(fit.params), rel=1e-14)
    assert [p["std_error"] for p in rec["parameters"]] == pytest.approx(np.asarray(fit.bse), rel=1e-12)
    assert [p["p_value"] for p in rec["parameters"]] == pytest.approx(np.asarray(fit.pvalues), rel=1e-10)
    ci = np.asarray(fit.conf_int())
    assert [p["conf_low"] for p in rec["parameters"]] == pytest.approx(ci[:, 0], rel=1e-12)
    assert [p["term"] for p in rec["parameters"]] == ["x1", "x2", "k"]
    grp = rec["structures"]["groups"]
    assert grp["n"] == 38 and grp["multiple_positive"] is True
    assert rec["structures"]["vcov"][0]["type"] == "oim"
    assert rec["meta"]["messages"][0]["code"] == "uninformative_groups"


def test_groups_name_and_arrays(data):
    d = data[data.grp > 1].reset_index(drop=True)
    fit = ConditionalLogit(d.y, d[["x1", "x2"]], groups=d.grp.to_numpy()).fit(disp=False)
    rec = ef.from_statsmodels(fit, groups="grp")
    assert not _errors(rec)
    assert rec["specification"]["groups"] == ["grp"] and "formula" not in rec["specification"]
    assert rec["metrics"]["n_dropped_uninformative"] == 0 and "messages" not in rec["meta"]
    with pytest.raises(ValueError, match="groups"):
        ef.from_statsmodels(fit)


def test_other_models_refused(data):
    fit = sm.Logit(data.y, sm.add_constant(data[["x1"]])).fit(disp=False)
    with pytest.raises(NotImplementedError, match="ConditionalLogit"):
        ef.from_statsmodels(fit, data)


def test_equals_survival_clogit(data, tmp_path):
    """Same data, exact conditional likelihood: statsmodels and R agree on the estimates and
    the log-likelihood; R keeps the all-0 and all-1 groups in n, statsmodels drops them."""
    rscript = shutil.which("Rscript")
    if not rscript:
        pytest.skip("Rscript not found")
    probe = subprocess.run(
        [rscript, "-e", "quit(status = !requireNamespace('survival', quietly = TRUE))"], check=False
    )
    if probe.returncode:
        pytest.skip("R package survival not installed")
    data.to_csv(tmp_path / "d.csv", index=False)
    script = tmp_path / "fit.R"
    script.write_text(
        "d <- read.csv(commandArgs(TRUE)[1])\n"
        "library(survival); m <- clogit(y ~ x1 + x2 + k + strata(grp), data = d)\n"
        "cat(jsonlite::toJSON(list(b = unname(coef(m)), se = unname(sqrt(diag(m$var))), "
        "ll = m$loglik, n = m$n), digits = NA))\n"
    )
    out = subprocess.run(
        [rscript, "--vanilla", str(script), str(tmp_path / "d.csv")],
        capture_output=True,
        text=True,
        check=False,
    )
    if out.returncode:
        pytest.skip(f"R failed: {out.stderr[-300:]}")
    r = json.loads(out.stdout)
    rec = ef.from_statsmodels(_fit(data), data, identifying=False)
    assert [p["estimate"] for p in rec["parameters"]] == pytest.approx(r["b"], rel=1e-5)
    assert [p["std_error"] for p in rec["parameters"]] == pytest.approx(r["se"], rel=1e-4)
    assert rec["metrics"]["log_lik"] == pytest.approx(r["ll"][1], rel=1e-9)
    assert rec["metrics"]["log_lik_null"] == pytest.approx(r["ll"][0], rel=1e-9)
    assert r["n"][0] == rec["metrics"]["nobs"] + rec["metrics"]["n_dropped_uninformative"]
