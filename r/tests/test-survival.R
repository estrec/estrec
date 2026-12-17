# Base-R tests (no testthat) for survival::clogit records. Records are also checked with the
# reference validator when the `estrec` CLI is on PATH or ESTREC_VALIDATOR names it.
if (!requireNamespace("survival", quietly = TRUE)) quit(save = "no")
library(estrec)
library(survival)

validator <- Sys.getenv("ESTREC_VALIDATOR", Sys.which("estrec"))
out <- tempfile("estrec"); dir.create(out)
check <- function(rec, name) {
  path <- write_estimation(rec, file.path(out, paste0(name, ".estrec.json")))
  if (nzchar(validator)) {
    res <- system2(validator, c("validate", path), stdout = TRUE, stderr = TRUE)
    status <- attr(res, "status")
    if (!is.null(status) && status != 0) stop(name, " failed validation:\n", paste(res, collapse = "\n"))
  }
  invisible(path)
}
eq <- function(a, b, tol = 1e-12) stopifnot(isTRUE(all.equal(as.numeric(a), as.numeric(b), tolerance = tol)))
col <- function(rec, k) vapply(rec$parameters, function(p) p[[k]] %||% NA_real_, 0)
`%||%` <- function(a, b) if (is.null(a)) b else a
test <- function(rec, name) Filter(function(t) t$name == name, rec$tests)[[1]]

# infert: 83 matched sets, 1 case and 1-2 controls each; a missing x and a collinear term
set.seed(3)
d <- infert
d$x <- rnorm(nrow(d)); d$x[5] <- NA; d$x2 <- 2 * d$x

# exact likelihood: estimates, SEs, z tests, Wald CIs, the model tests and the groups
m <- clogit(case ~ spontaneous + induced + x + x2 + strata(stratum), data = d)
r <- to_estimation(m)
check(r, "clogit")
s <- summary(m)
ct <- s$coefficients[!is.na(coef(m)), , drop = FALSE]
stopifnot(identical(r$meta$profiles, I(c("inference/0.1", "conditional-logit/0.1"))),
          r$meta$estimator$family == "conditional_logit", identical(r$meta$responses, I("case")),
          identical(r$specification$groups, I("stratum")),
          identical(r$specification$options, list(likelihood = "exact", drop_uninformative = FALSE,
                                                  optimizer = "newton_raphson")),
          r$parameters[[4]]$term == "x2", r$parameters[[4]]$dropped == "collinear")
eq(col(r, "estimate")[1:3], ct[, "coef"]); eq(col(r, "std_error")[1:3], ct[, "se(coef)"])
eq(col(r, "statistic")[1:3], ct[, "z"]); eq(col(r, "p_value")[1:3], ct[, "Pr(>|z|)"])
ci <- confint(m)[1:3, ]
eq(col(r, "conf_low")[1:3], ci[, 1]); eq(col(r, "conf_high")[1:3], ci[, 2])
eq(unlist(r$structures$vcov[[1]]$data), m$var[1:3, 1:3])
stopifnot(r$structures$vcov[[1]]$type == "oim", length(r$structures$vcov) == 1L,
          r$metrics$nobs == 247, r$metrics$n_events == 82, r$metrics$n_groups == 83,
          r$specification$sample$rows_input == 248, r$specification$sample$dropped$missing == 1,
          r$structures$groups$n == 83, r$structures$groups$size$min == 2,
          r$structures$groups$size$max == 3, !r$structures$groups$multiple_positive,
          r$structures$numerics$iterations == m$iter)
eq(r$metrics$log_lik, m$loglik[2]); eq(r$metrics$log_lik_null, m$loglik[1])
for (k in list(c("likelihood_ratio", "logtest"), c("wald", "waldtest"), c("score", "sctest"))) {
  t <- test(r, k[1])
  eq(t$statistic, s[[k[2]]][["test"]]); eq(t$df, s[[k[2]]][["df"]]); eq(t$p_value, s[[k[2]]][["pvalue"]])
  stopifnot(t$distribution == "chi2", t$category == "model")
}

# the published infert estimates (statsmodels gives the same; see the conditional-logit example)
r <- to_estimation(clogit(case ~ spontaneous + induced + strata(stratum), data = infert))
eq(col(r, "estimate"), c(1.9858764924846355, 1.409012462314131), 1e-6)

# several cases per group, Efron ties, clustered on the groups within a subset; a group of all
# 0s stays in n (drop_uninformative: false)
d2 <- infert
d2$case[d2$stratum == 2] <- 1; d2$case[d2$stratum == 3] <- 0
m <- clogit(case ~ spontaneous + induced + strata(stratum), data = d2, method = "efron",
            cluster = stratum, subset = age > 25)
r <- to_estimation(m)
check(r, "clogit_efron_cluster")
ct <- summary(m)$coefficients
v <- r$structures$vcov
stopifnot(r$specification$options$likelihood == "efron", r$structures$groups$multiple_positive,
          v[[1]]$type == "CRV0", identical(v[[1]]$cluster, I("stratum")), v[[1]]$default,
          v[[1]]$n_clusters$stratum == length(unique(d2$stratum[d2$age > 25])),
          v[[2]]$type == "oim", !v[[2]]$default, identical(r$specification$clusters, I("stratum")),
          r$metrics$nobs == sum(d2$age > 25), r$specification$sample$rows_input == nrow(d2),
          r$specification$sample$dropped$restriction == sum(d2$age <= 25),
          test(r, "wald")$vcov == "CRV0")
eq(col(r, "std_error"), ct[, "robust se"]); eq(col(r, "p_value"), ct[, "Pr(>|z|)"])
eq(unlist(v[[2]]$data), m$naive.var)

# Breslow ("approximate") with robust = TRUE: HC0 on the rows
m <- clogit(case ~ spontaneous + induced + strata(stratum), data = d2, method = "approximate",
            robust = TRUE)
r <- to_estimation(m)
check(r, "clogit_breslow_robust")
stopifnot(r$specification$options$likelihood == "breslow", r$structures$vcov[[1]]$type == "HC0",
          is.null(r$structures$vcov[[1]]$cluster))
eq(col(r, "std_error"), summary(m)$coefficients[, "robust se"])

# a formula passed by name, a factor, and strata() of two variables
f <- case ~ spontaneous + factor(education) + strata(stratum, parity)
r <- to_estimation(clogit(f, data = infert))
check(r, "clogit_named_formula")
stopifnot(identical(r$specification$groups, I(c("stratum", "parity"))),
          r$specification$formula$text == "case ~ spontaneous + factor(education) + strata(stratum, parity)",
          r$parameters[[2]]$canonical$factors[[1]]$variable == "education")
cat("test-survival.R: ok\n")
