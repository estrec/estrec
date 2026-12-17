# estrec for SAS

Writes SAS procedure results as [estrec](https://estrec.org) records: a JSON file for one
estimation run, saying what was estimated, what came out, and how it ran.

```sas
filename estrec url "https://raw.githubusercontent.com/estrec/estrec/main/sas/estrec.sas";
%include estrec;

%estrec_begin;
proc logistic data=mydata;
  class grp / param=ref ref=first;
  model y(event='1') = grp x / covb;
run;
%estrec_end(out=/path/fit.estrec.json);
```

`%estrec_begin` opens an ODS document; your output still goes to your usual destinations.
`%estrec_end` writes one record per supported procedure run in between (numbered
`fit-1.estrec.json`, `fit-2.estrec.json`, ... when there are several) and notes the
procedures it skipped. Options: `TITLE=`, `IDENTIFYING=YES` (also records the data set name), `STRATA=` (the stratum
variables of a conditional logistic regression).

| Procedure | Profiles | Ask for | Covariance recorded |
|---|---|---|---|
| REG | inference | `MODEL / COVB` (and `HCC HCCMETHOD= ACOV` for robust) | iid; HC0-HC3 as a second matrix with ACOV |
| GLM | inference | `MODEL / SOLUTION` | none printed: variances only (squared SEs) |
| SURVEYREG | inference | `MODEL / SOLUTION COVB` | cluster only: CRV1; strata or weights: Taylor |
| LOGISTIC | inference, glm | `MODEL / COVB` | iid |
| LOGISTIC with `STRATA` | inference, conditional-logit | `MODEL / COVB`; name the stratum variables with `%estrec_end(..., strata=)` (SAS doesn't print them; else `(strata)`) | oim |
| SURVEYLOGISTIC | inference, glm | `MODEL / COVB` | cluster only: CRV1; strata or weights: Taylor |
| GENMOD | inference, glm | `MODEL / COVB`; with `REPEATED ... / COVB` (GEE) | iid; GEE: cluster sandwich, no G/(G-1) |
| MIXED | mixed (and inference with `COVTEST`) | `MODEL / SOLUTION COVB`, `COVTEST` | model-based; per-coefficient df (DDFM) |
| GLIMMIX | mixed (and inference when the variance components have SEs) | `MODEL / SOLUTION COVB` | model-based |
| PANEL (SAS/ETS) | inference | | model-based; FIXONE/FIXTWO levels recorded as (cross section), (time period) |
| SYSLIN (SAS/ETS) | inference | `2SLS` | 2SLS; the record has no list of endogenous variables or instruments |

**PROCESS** (Andrew F. Hayes's macro for mediation, moderation and conditional process
models) is recorded too: put `%estrec_begin` / `%estrec_end` around `%process`. estrec doesn't
include PROCESS: get it from https://www.afhayes.com/download.html.

```sas
%include "process.sas";
%estrec_begin;
%process(data=mydata, y=y, x=x1, m=x2, w=z, model=7, seed=20261114);
%estrec_end(out=/path/model7.estrec.json);
```

PROCESS for SAS prints with PROC IML, and its matrices reach the ODS document at full
precision. The record is the one estrec for SPSS and R write for the same model: each
equation's coefficients (`response`), the direct, indirect, total and conditional effects
(`indirect: X1 -> X2 -> Y, at Z = 0.028`) and indices of moderated mediation as `mediation`
rows, the model tests, each equation's R² and MSE in `structures.equations`, and the bootstrap
settings. Names are as PROCESS prints them (upper case). Checked with PROCESS 5.1.1; another
version gets a `process_version_unchecked` warning.

Notes:

- **Precision.** SAS formats print at most about 15 significant digits, so numbers are
  written to 15 (PROC JSON would give 12). They're written in the RFC 8785 form, so the
  record's core digest, computed in SAS, agrees with other tools'.
- **Digest.** SAS computes it with `HASHING_FILE`, which needs OpenSSL. On Linux, if the log
  says "no core digest", start SAS with `LD_LIBRARY_PATH` including the system library
  folder (e.g. `/usr/lib/x86_64-linux-gnu`), or add the digest later with the Python
  `estrec` package.
- **Text.** Records are UTF-8; in a non-UTF-8 session (Windows SAS is often WLATIN1) text
  is converted with KCVT.
- **Convergence.** LOGISTIC's default criterion (GCONV=1E-8) stops earlier than R's glm;
  its estimates differ from glm's around the 4th or 5th significant digit. The record keeps
  SAS's numbers.

Tests: `tests/test_sas.py` (runs SAS in batch on `tests/data/writers_probe.csv`). `dev/`
holds the probe that captured each procedure's ODS tables.
