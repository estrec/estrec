# survival::clogit fits -> records claiming inference/0.1 and conditional-logit/0.1. Written
# against survival 3.5-3.8. A clogit fit is a coxph fit on Surv(rep(1, N), case) with the
# groups as strata; its userCall is the clogit() call as written.
#
# R keeps groups whose outcomes are all 0 or all 1 in n (drop_uninformative: false), unlike
# Stata and statsmodels: same estimates, larger nobs. method = "approximate" is coxph's
# Breslow approximation and "efron" Efron's; both differ from the exact likelihood when a group
# has several positive outcomes. With robust = TRUE or cluster() (not with method "exact"),
# fit$var is coxph's sandwich, with no small-sample factor: HC0 per row, CRV0 on the clusters;
# the model-based variance (naive.var) follows as a second vcov. Tests are summary()'s: the
# likelihood-ratio, Wald and score tests that every coefficient is zero, all chi2.

to_estimation.clogit <- function(fit, data = NULL, conf_level = 0.95, tests = NULL, title = NULL,
                                 notes = NULL, tags = NULL, publication = NULL, call = TRUE,
                                 identifying = TRUE, digest = NULL, level = NULL, purpose = NULL,
                                 program = NULL, data_info = NULL, ...) {
  tests_expr <- substitute(tests); tests_env <- parent.frame()
  level <- .est_resolve_level(level, purpose)
  uc <- fit$userCall %||% fit$call
  ufml <- .sv_user_formula(fit, uc)
  if (is.null(data)) data <- .sv_data(fit, uc)

  b_all <- stats::coef(fit)
  aliased <- names(b_all)[is.na(b_all)]
  terms <- setdiff(names(b_all), aliased)
  robust <- !is.null(fit$naive.var)
  V <- fit$var
  dimnames(V) <- list(names(b_all), names(b_all))
  V <- V[terms, terms, drop = FALSE]

  # The rows used, their groups and outcomes (model.frame re-evaluates the call on its data)
  mf <- tryCatch(stats::model.frame(fit), error = function(e) NULL)
  sidx <- attr(stats::terms(fit), "specials")$strata
  groups_vars <- .sv_strata_vars(fit, sidx)
  gs <- NULL
  if (!is.null(mf) && length(sidx) == 1L) {
    g <- mf[[sidx]]
    y <- as.matrix(mf[[1L]])
    ev <- y[, ncol(y)]
    pos <- tapply(ev, g, sum)
    size <- as.numeric(table(droplevels(as.factor(g))))
    gs <- list(n = length(size), size = list(min = min(size), mean = mean(size), max = max(size)),
               multiple_positive = any(pos > 1, na.rm = TRUE))
  }

  # Parameters, from fit$var (the sandwich when robust)
  b <- b_all[terms]
  se <- sqrt(diag(V))
  stat <- b / se
  p <- 2 * stats::pnorm(-abs(stat))
  crit <- stats::qnorm(1 - (1 - conf_level) / 2)
  parameters <- lapply(terms, function(t) list(
    term = t, canonical = .st_canonical(fit, t),
    estimate = .est_num(b[[t]]), std_error = .est_num(se[[t]]),
    statistic = .est_num(stat[[t]]), p_value = .est_num(p[[t]]),
    conf_low = .est_num(b[[t]] - crit * se[[t]]), conf_high = .est_num(b[[t]] + crit * se[[t]])))
  parameters <- c(parameters, lapply(aliased, function(t)
    list(term = t, canonical = .st_canonical(fit, t), dropped = "collinear")))

  # vcovs: the default (fit$var), then the model-based one when the default is robust
  mat <- function(M) list(kind = "matrix", labels = I(terms),
                          data = lapply(seq_len(nrow(M)), function(i) I(unname(M[i, ]))))
  cl_vars <- if (robust && !is.null(uc$cluster)) all.vars(uc$cluster)
  oim <- list(type = "oim", ssc = list(convention = "survival",
                                       formula = "none (inverse of the observed information)"))
  if (!robust) {
    vcovs <- list(c(mat(V), oim, list(default = TRUE)))
  } else {
    rob <- if (length(cl_vars))
      .est_compact(list(type = "CRV0", tool_type = "robust (cluster)", cluster = I(cl_vars),
                        n_clusters = .sv_n_clusters(fit, data, uc, cl_vars),
                        ssc = list(convention = "survival",
                                   formula = "none: grouped dfbeta sandwich, no small-sample factor")))
    else list(type = "HC0", tool_type = "robust",
              ssc = list(convention = "survival", formula = "none: dfbeta sandwich, no small-sample factor"))
    if (!is.null(rob$n_clusters)) {
      rob$n_clusters_min <- min(unlist(rob$n_clusters))
      rob <- rob[c("type", "tool_type", "cluster", "n_clusters", "n_clusters_min", "ssc")]
    }
    NV <- fit$naive.var
    dimnames(NV) <- list(names(b_all), names(b_all))
    vcovs <- list(c(mat(V), rob, list(default = TRUE)),
                  c(mat(NV[terms, terms, drop = FALSE]), list(type = "oim", tool_type = "naive.var"),
                    oim["ssc"], list(default = FALSE)))
  }

  # Sample: rows in, missing, subset
  n_miss <- length(fit$na.action)
  restriction <- if (!is.null(uc$subset)) paste("subset:", paste(deparse(uc$subset), collapse = ""))
  dropped <- list()
  rows_input <- fit$n + n_miss
  messages <- list()
  if (!is.null(data) && nrow(data) < rows_input) {
    warning("`data` has ", nrow(data), " rows but the fit used ", rows_input,
            "; it isn't the fit's data and is left out of the sample counts", call. = FALSE)
    data <- NULL
  }
  if (!is.null(data)) {
    extra <- nrow(data) - rows_input
    if (extra > 0) dropped[[if (!is.null(restriction)) "restriction" else "other"]] <- extra
    rows_input <- nrow(data)
  } else if (!is.null(restriction)) {
    messages <- list(list(level = "warning", code = "sample_unclassified", source = "estrec",
      message = "the data the model was fitted on wasn't available: rows_input counts the rows after the subset; pass `data` to count the subset's rows"))
  }
  dropped$missing <- n_miss

  ll <- fit$loglik
  null_at_zero <- is.null(uc$init) || all(eval(uc$init, environment(ufml) %||% globalenv()) == 0)
  metrics <- .est_compact(list(
    nobs = fit$n, n_groups = gs$n, n_events = as.integer(fit$nevent),
    n_dropped_uninformative = 0L, n_groups_dropped = 0L,
    log_lik = .est_num(ll[length(ll)]),
    log_lik_null = if (length(ll) == 2L && null_at_zero) .est_num(ll[1L]),
    conf_level = conf_level))

  method <- switch(fit$method, exact = "exact", breslow = "breslow", efron = "efron", fit$method)
  text <- paste(deparse(ufml, width.cutoff = 500L), collapse = "")
  spec <- .est_compact(list(
    formula = list(text = text, syntax = "R"),
    terms = I(terms),
    groups = I(groups_vars),
    weights = if (!is.null(uc$weights)) list(variable = paste(deparse(uc$weights), collapse = "")),
    clusters = I(cl_vars %||% character(0)),
    sample = .est_compact(list(restriction = restriction, rows_input = rows_input, dropped = dropped)),
    options = list(likelihood = method, drop_uninformative = FALSE, optimizer = "newton_raphson")))
  if (is.null(spec$sample$restriction)) spec$sample["restriction"] <- list(NULL)
  if (is.null(spec$weights)) spec["weights"] <- list(NULL)
  if (isTRUE(call)) spec$call <- paste(deparse(uc, width.cutoff = 500L), collapse = " ")
  if (!is.null(program)) spec$program <- .est_program(program)

  structures <- list(vcov = vcovs)
  if (!is.null(gs)) structures$groups <- c(list(kind = "object"), gs)
  structures$numerics <- .est_compact(list(
    kind = "object", iterative = TRUE, algorithm = "newton_raphson",
    iterations = as.integer(fit$iter), collinear_terms = if (length(aliased)) I(aliased)))

  # summary()'s model tests; the Wald test uses fit$var, so the robust one when robust
  smry <- summary(fit)
  chi <- function(x, name, vcov = NULL) if (!is.null(x) && is.finite(x[["test"]]))
    .est_compact(list(category = "model", name = name, origin = "estimation",
                      statistic = .est_num(x[["test"]]), distribution = "chi2",
                      df = .est_num(x[["df"]]), p_value = .est_num(x[["pvalue"]]), vcov = vcov))
  st_tests <- .est_compact(list(
    chi(smry$logtest, "likelihood_ratio"),
    chi(smry$waldtest, "wald", vcovs[[1]]$type),
    chi(smry$sctest, "score")))

  provenance <- list(
    software = .est_software("survival"),
    environment = .est_environment(),
    data = list(.st_data_input(list(call = uc), data, data_info)))
  if (identifying) {
    provenance$agent <- .est_agent()
    provenance$execution <- list(invocation = list(argv = I(commandArgs())))
  }
  if (length(aliased))
    messages <- c(messages, list(list(level = "info", code = "collinear", source = "survival",
                  message = paste("collinear terms dropped:", paste(aliased, collapse = ", ")))))

  meta <- .est_compact(list(
    id = .est_uuid(), created = .est_now(), status = "ok",
    estimator = list(family = "conditional_logit", method = "conditional_mle",
                     distribution = "binomial", link = "logit"),
    responses = I(all.vars(ufml[[2]])),
    profiles = I(c("inference/0.1", "conditional-logit/0.1")),
    title = title %||% if (level >= 3L) text, tags = if (length(tags)) I(tags),
    notes = notes, producer = estrec_info()))
  if (length(messages)) meta$messages <- messages

  rec <- list(schema = "estrec/0.1", meta = meta, specification = spec, metrics = metrics,
              parameters = parameters, structures = structures)
  if (length(st_tests))
    rec$tests <- lapply(seq_along(st_tests), function(i) c(list(id = paste0("t", i)), st_tests[[i]]))
  rec$provenance <- provenance
  if (!is.null(publication)) rec$publication <- publication
  rec <- .est_at_level(rec, level, purpose)
  rec <- .st_user_tests(rec, tests, tests_expr, tests_env)
  .est_add_digest(rec, digest)
}

# The clogit() formula as written; a formula passed by name is looked up where clogit ran
.sv_user_formula <- function(fit, uc) {
  f <- uc$formula %||% uc[[2L]]
  if (is.call(f) && identical(f[[1L]], as.name("~"))) return(stats::as.formula(f, env = environment(fit$formula)))
  ff <- tryCatch(eval(f, environment(fit$formula) %||% globalenv()), error = function(e) NULL)
  if (inherits(ff, "formula")) return(ff)
  stop("can't find the clogit() formula: pass it written out in the call", call. = FALSE)
}

.sv_data <- function(fit, uc) {
  if (is.null(uc$data)) return(NULL)
  d <- tryCatch(eval(uc$data, environment(fit$formula) %||% globalenv()), error = function(e) NULL)
  if (is.data.frame(d)) d
}

# The variables inside strata(): unnamed arguments only (na.group, shortlabel, sep are options)
.sv_strata_vars <- function(fit, sidx) {
  if (length(sidx) != 1L)
    stop("estrec expects one strata() term in a clogit formula", call. = FALSE)
  e <- attr(stats::terms(fit), "variables")[[sidx + 1L]]
  args <- as.list(e)[-1L]
  nm <- names(args) %||% rep("", length(args))
  unique(unlist(lapply(args[nm == ""], all.vars)))
}

.sv_n_clusters <- function(fit, data, uc, cl_vars) {
  if (is.null(data) || !all(cl_vars %in% names(data))) return(NULL)
  # model.frame subsets first, then na.action drops rows of the subset (by position)
  keep <- tryCatch({
    rows <- seq_len(nrow(data))
    if (!is.null(uc$subset)) rows <- rows[which(eval(uc$subset, data, environment(fit$formula)))]
    if (length(fit$na.action)) rows <- rows[-as.integer(unclass(fit$na.action))]
    rows
  }, error = function(e) NULL)
  if (is.null(keep) || length(keep) != fit$n) return(NULL)
  out <- lapply(cl_vars, function(v) length(unique(data[[v]][keep])))
  names(out) <- cl_vars
  out
}
