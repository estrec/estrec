# Profile `conditional-logit/0.1`

Status: draft. Schema: [`schema/profiles/conditional-logit-0.1.json`](../../schema/profiles/conditional-logit-0.1.json).
Kind: standard. Builds on the core only.

Conditional (fixed-effects) logit: the likelihood conditional on the number of positive
outcomes in each group, so the group effects drop out and are never estimated. Surveyed
2026-10-25: from source, R `survival::clogit` 3.8-13 (therneau/survival @ b76de62; it is a
`coxph` fit) and statsmodels 0.15.0 `ConditionalLogit`; Stata `clogit` from its help file and
`xtlogit, fe` from its documentation.

Not for unconditional fixed-effects logit (fixest `feglm`, pyfixest `feglm`, `bife`), which
estimates the group effects and has the incidental-parameters bias: those records claim
[`glm/0.1`](glm.md). Choice-model front ends with the same likelihood (Stata `cmclogit`,
`asclogit`; R `mlogit`) were not surveyed.

### Estimated as Poisson with group fixed effects

With exactly one positive outcome in each group (a choice among alternatives, a matched case
with its controls), Poisson regression with one fixed effect per group has the same estimates
as the conditional logit, and its model-based variance is the conditional logit's: concentrating
out the group effects leaves the multinomial (conditional) likelihood (Ted, 2026-12-17). Such
a record keeps the estimator that ran (`meta.estimator` a Poisson GLM, claiming `glm/0.1`) and
also claims this profile with `specification.options.route: "poisson_fe"`. Then:

- `specification.groups` is the fixed effect, the only one;
- `likelihood` is `exact`, and `drop_uninformative` is true: groups with no positive outcome
  are dropped as separated (fixest, ppmlhdfe), as Stata and statsmodels drop them;
- `structures.groups` is required, with `multiple_positive: false`: every group left has
  exactly one positive outcome, and the outcome is 0/1. Writers add the claim only when asked,
  and check this on the estimation sample first, refusing otherwise. With several positives in
  a group, Poisson with group effects is no longer the conditional logit.

Two numbers differ from a conditional-logit tool's although the model is the same:

- **Variance.** The Hessian is the conditional logit's, but the Poisson tool's small-sample
  factor may count the group effects: fixest's default `ssc()` multiplies the model-based
  variance by (N − 1)/(N − K) with K including every group, which with many small groups
  inflates it a lot (four alternatives per group: about 4/3). `vcov = "iid", ssc = ssc(adj =
  FALSE)` gives the conditional logit's (checked against `survival::clogit`); `fixef.K =
  "none"` still leaves (N − 1)/(N − K) with K the regressors. Robust and clustered variances follow the
  Poisson tool's conventions too (fixest clusters on the first fixed effect by default). The
  vcov's `ssc` says which factor was applied.
- **Log-likelihood.** `metrics.log_lik` is the tool's Poisson log-likelihood. With one
  positive outcome per group it is the conditional log-likelihood minus one per group, so the
  conditional one is `log_lik + n_groups`; writers record the tool's value, not this sum.
`route` is `conditional_mle` (or absent) for the conditional-likelihood tools above.

## Requirements

- `specification.groups`: the grouping the likelihood conditions on.
- `specification.options.likelihood`: `exact`, or R's tied-event approximations `breslow`
  and `efron`.
- `specification.options.drop_uninformative`: whether all-0 and all-1 groups were dropped.
- With `specification.options.route: "poisson_fe"`: `drop_uninformative` true and
  `structures.groups.multiple_positive` false (above).
- `estimate`, `std_error` and `p_value` on every row that isn't dropped.
- `metrics.nobs`.
- A default vcov with `type` and `ssc.convention`.

`metrics.log_lik` and `structures.groups` are **expected**, and `metrics.n_groups` when the
tool reports one (Stata's `clogit` doesn't; Ted, 2026-11-07). Convergence
is vocabulary only (below).

### Two settings that change results without changing the model

- **Uninformative groups.** A group whose outcomes are all 0 or all 1 adds nothing to the
  conditional likelihood. Stata and statsmodels drop it (and its rows leave `nobs`); R keeps it
  in `n`. Same estimates, different `nobs`: `drop_uninformative` records which, and
  `n_dropped_uninformative` / `n_groups_dropped` how many.
- **Likelihood.** `survival::clogit` defaults to the exact likelihood, like Stata and
  statsmodels, but `method = "approximate"` (Breslow) or `"efron"` give different estimates
  when groups have several positive outcomes. Robust variances (`cluster()`) and weights
  aren't available with `"exact"` in R.

## Names

| Name | Stata `clogit` | Stata `xtlogit, fe` | `survival::clogit` | statsmodels |
|---|---|---|---|---|
| `specification.groups` | `group()`, `e(group)` | panel variable, `e(ivar)` | `strata()` term | `groups` |
| `options.likelihood` | exact | exact | `method` (`"exact"`) | exact |
| `options.drop_uninformative` | true | true | false | true (warning) |
| `options.route` | `conditional_mle` | `conditional_mle` | `conditional_mle` | `conditional_mle` |
| `options.optimizer` | `technique()` (`nr`) | `technique()` | Newton-Raphson | `fit(method=)` (`"BFGS"`) |
| `metrics.nobs` | `e(N)` | `e(N)` | `n` | `nobs` |
| `metrics.n_groups` | — | `e(N_g)` | strata (not stored) | `n_groups` |
| `metrics.n_events` | | | `nevent` | |
| `metrics.n_dropped_uninformative`, `n_groups_dropped` | `e(N_drop)`, `e(N_group_drop)` | `e(N_drop)`, `e(N_group_drop)` | 0 (kept) | warning text only |
| `metrics.log_lik` | `e(ll)` | `e(ll)` | `loglik[2]` | `llf` |
| `metrics.log_lik_null` (all coefficients 0) | `e(ll_0)` | `e(ll_0)` | `loglik[1]` | `loglike(zeros)` (not stored) |
| `metrics.pseudo_r2` | `e(r2_p)` | | | |
| `tests`: category `model`, `name` `likelihood_ratio`, `wald` or `score` | `e(chi2)`, `e(chi2type)` | `e(chi2)` | `summary()`: `logtest`, `waldtest`, `sctest` | |
| `structures.groups.size` | | `e(g_min)`, `e(g_avg)`, `e(g_max)` | | summary group sizes |
| `structures.groups.multiple_positive` | `e(multiple)` | | | |
| `structures.numerics.converged` | `e(converged)` | `e(converged)` | warning only | not kept |
| `structures.numerics.iterations` | `e(ic)` | `e(ic)` | `iter` (max `iter.max` 20) | |

statsmodels' `ConditionalLogit.fit` documents `mle_retvals`, but its `ConditionalResults` don't
keep it, so the convergence flag is lost; R's `coxph` only warns ("Ran out of iterations and did
not converge"). That's why convergence isn't required here, unlike [`glm/0.1`](glm.md).

## Writers

Stata (`clogit`), R (`to_estimation()` on a `survival::clogit` fit) and Python
(`estrec.from_statsmodels()` on a `ConditionalLogit` fit) write records that claim this profile,
and R's fixest writer does for a `fepois` fit with `to_estimation(fit, conditional_logit = TRUE)`
(route `poisson_fe`).
R's robust and clustered variances are coxph's sandwich with no small-sample factor (`HC0`,
`CRV0`); Stata's `vce(robust)` clusters on the groups with G/(G-1) (`CRV1`). SAS `PROC LOGISTIC`
with `STRATA`, SPSS `COXREG` with strata and `xtlogit, fe` aren't written yet.

## Example

[`schema/examples/conditional-logit.estrec.json`](../../schema/examples/conditional-logit.estrec.json):
a real statsmodels run on R's `infert` matched case-control data (83 strata, each with one case and one or two
controls). The estimates (spontaneous 1.986, induced 1.409) match `survival::clogit` on
the same data.
