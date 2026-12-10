// SPDX-License-Identifier: MIT
// Copyright (c) 2026 Ted Matherly and the estrec contributors
//
// Views of estimation records and table specs (spec/table.md) for the browser viewer and for
// node. The same rules as the Python reference (estrec.views and .table): tidy,
// glance, another vcov in the record, and building and rendering a table spec.
(function (root, factory) {
  if (typeof module === "object" && module.exports) module.exports = factory();
  else root.EstTable = factory();
})(typeof self !== "undefined" ? self : this, function () {
  "use strict";

  const TABLE_SCHEMA = "estrec-table/0.1";
  const DEFAULT_STARS = [0.1, 0.05, 0.01];
  const TABLE_METRICS = ["nobs", "r2", "adj_r2", "r2_within", "adj_r2_within", "pseudo_r2", "aic", "bic", "log_lik", "f_stat", "rmse"];
  const STAT_LABELS = {
    nobs: "N", r2: "R²", adj_r2: "Adj. R²", r2_within: "Within R²", adj_r2_within: "Adj. within R²",
    pseudo_r2: "Pseudo R²", aic: "AIC", bic: "BIC", log_lik: "Log lik.", rmse: "RMSE", f_stat: "F",
  };

  // lines under each estimate (spec/table.md section 5)
  const NAMED_LINES = { std_error: "({std_error})", statistic: "({statistic})", p_value: "[{p_value}]", conf_int: "[{conf_low}, {conf_high}]" };
  const PLACEHOLDERS = ["estimate", "std_error", "statistic", "p_value", "conf_low", "conf_high", "star_p"];
  const PLACEHOLDER = /\{([^{}]*)\}/g;
  const NAMED_NOTES = { std_error: "Standard errors in parentheses.", statistic: "Test statistics in parentheses.", p_value: "p-values in brackets.", conf_int: "Confidence intervals in brackets." };
  const WORDS = { estimate: "estimate", std_error: "standard error", statistic: "test statistic", p_value: "p-value", conf_low: "lower bound", conf_high: "upper bound", star_p: "p-value of the stars" };

  const SPARK_COLOR = "#2b5f8e";
  const SPARK_SCALES = ["column", "row", "table"];
  const SPARK_PLACES = ["below", "beside"];
  const SPARK_ALIGNS = ["estimate", "middle"];
  const SPARK_TEXT = "[{conf_low}, {conf_high}]";
  const isObj = (x) => x !== null && typeof x === "object" && !Array.isArray(x);

  function lineItems(spec) {
    const unc = spec.uncertainty === undefined ? "std_error" : spec.uncertainty;
    if (unc === null) return [];
    return Array.isArray(unc) ? unc : [unc];
  }

  // names become templates; a sparkline becomes {sparkline: {color, scale, place, align}} with defaults
  function uncertaintyLines(spec) {
    return lineItems(spec).map((x) => {
      if (isObj(x)) {
        const sp = x.sparkline || {};
        return { sparkline: { color: sp.color !== undefined ? sp.color : SPARK_COLOR, scale: sp.scale !== undefined ? sp.scale : "column", place: sp.place !== undefined ? sp.place : "below", align: sp.align !== undefined ? sp.align : "estimate" } };
      }
      return NAMED_LINES[x] || x;
    });
  }

  function lineIssues(spec) {
    const unc = spec.uncertainty === undefined ? "std_error" : spec.uncertainty;
    if (unc === null) return [];
    const items = Array.isArray(unc) ? unc : [unc];
    const out = [];
    let beside = 0;
    items.forEach((x, j) => {
      const path = Array.isArray(unc) ? `uncertainty[${j}]` : "uncertainty";
      if (isObj(x)) {
        const sp = x.sparkline;
        if (Object.keys(x).join() !== "sparkline" || !isObj(sp)) { out.push(issue("error", path, 'an object line is {"sparkline": {color, scale}}')); return; }
        if ("color" in sp && !(typeof sp.color === "string" && /^#[0-9a-fA-F]{6}$/.test(sp.color))) out.push(issue("error", `${path}.sparkline.color`, "a colour as #rrggbb"));
        if ("scale" in sp && !SPARK_SCALES.includes(sp.scale)) out.push(issue("error", `${path}.sparkline.scale`, "'column', 'row' or 'table'"));
        if ("place" in sp && !SPARK_PLACES.includes(sp.place)) out.push(issue("error", `${path}.sparkline.place`, "'below' or 'beside'"));
        else if (sp.place === "beside" && ++beside > 1) out.push(issue("error", `${path}.sparkline.place`, "one sparkline at most is beside the estimates"));
        if ("align" in sp && !SPARK_ALIGNS.includes(sp.align)) out.push(issue("error", `${path}.sparkline.align`, "'estimate' or 'middle'"));
      } else if (typeof x !== "string") out.push(issue("error", path, "a name, a template string or a sparkline"));
      else if (x in NAMED_LINES) return;
      else if (!x.includes("{")) out.push(issue("error", path, `'${x}' is neither a name (${Object.keys(NAMED_LINES).join(", ")}) nor a template`));
      else {
        const names = [...x.matchAll(PLACEHOLDER)].map((m) => m[1]);
        const bad = names.filter((n) => !PLACEHOLDERS.includes(n));
        if (bad.length) out.push(issue("error", path, `unknown placeholder {${bad[0]}}; use ${PLACEHOLDERS.join(", ")}`));
        else if (!names.length) out.push(issue("error", path, "a template needs at least one placeholder"));
      }
    });
    return out;
  }

  function uncertaintyNote(spec, lines) {
    const unc = spec.uncertainty === undefined ? "std_error" : spec.uncertainty;
    if (unc === null || !lines.length) return null;
    if (typeof unc === "string" && NAMED_NOTES[unc]) return NAMED_NOTES[unc];
    const parts = lines.map((t) => isObj(t) ? "confidence interval drawn as a line, the estimate as a dot, 0 as a grey rule" : t.replace("{conf_low}, {conf_high}", "confidence interval").replace(PLACEHOLDER, (_, n) => WORDS[n] || n));
    return "Under each estimate: " + parts.join("; ") + ".";
  }

  // ------------------------------------------------------------ distributions

  const LANCZOS = [0.99999999999980993, 676.5203681218851, -1259.1392167224028, 771.32342877765313,
    -176.61502916214059, 12.507343278686905, -0.13857109526572012, 9.9843695780195716e-6, 1.5056327351493116e-7];

  function lgamma(x) {
    if (x < 0.5) return Math.log(Math.PI / Math.abs(Math.sin(Math.PI * x))) - lgamma(1 - x);
    x -= 1;
    let a = LANCZOS[0];
    const t = x + 7.5;
    for (let i = 1; i < 9; i++) a += LANCZOS[i] / (x + i);
    return 0.5 * Math.log(2 * Math.PI) + (x + 0.5) * Math.log(t) - t + Math.log(a);
  }

  // erfc to near double precision: a positive series for erf below 2.5, a continued fraction above
  function erfc(x) {
    if (x < 0) return 2 - erfc(-x);
    if (x < 2.5) {
      let term = x, sum = x;
      for (let n = 1; n < 200; n++) {
        term *= (2 * x * x) / (2 * n + 1);
        sum += term;
        if (term < sum * 1e-17) break;
      }
      return 1 - (2 / Math.sqrt(Math.PI)) * Math.exp(-x * x) * sum;
    }
    // Lentz: erfc(x) = exp(-x^2)/sqrt(pi) / (x + (1/2)/(x + 1/(x + (3/2)/(x + ...))))
    const tiny = 1e-300;
    let f = x, c = x, d = 0;
    for (let n = 1; n < 500; n++) {
      const a = n / 2;
      d = x + a * d; d = Math.abs(d) < tiny ? tiny : d; d = 1 / d;
      c = x + a / c; c = Math.abs(c) < tiny ? tiny : c;
      const delta = c * d;
      f *= delta;
      if (Math.abs(delta - 1) < 1e-16) break;
    }
    return Math.exp(-x * x) / Math.sqrt(Math.PI) / f;
  }

  function betacf(a, b, x) {
    const tiny = 1e-300;
    const qab = a + b, qap = a + 1, qam = a - 1;
    let c = 1, d = 1 - (qab * x) / qap;
    d = 1 / (Math.abs(d) > tiny ? d : tiny);
    let h = d;
    for (let m = 1; m < 10000; m++) {
      const m2 = 2 * m;
      let aa = (m * (b - m) * x) / ((qam + m2) * (a + m2));
      d = 1 + aa * d; d = 1 / (Math.abs(d) > tiny ? d : tiny);
      c = 1 + aa / c; c = Math.abs(c) > tiny ? c : tiny;
      h *= d * c;
      aa = (-(a + m) * (qab + m) * x) / ((a + m2) * (qap + m2));
      d = 1 + aa * d; d = 1 / (Math.abs(d) > tiny ? d : tiny);
      c = 1 + aa / c; c = Math.abs(c) > tiny ? c : tiny;
      const delta = d * c;
      h *= delta;
      if (Math.abs(delta - 1) < 1e-15) break;
    }
    return h;
  }

  function lgammaRatioHalf(a) {
    if (a < 50) return lgamma(a + 0.5) - lgamma(a);
    return 0.5 * Math.log(a) - 1 / (8 * a) + 1 / (192 * a ** 3) - 1 / (640 * a ** 5);
  }

  function betaincHalf(a, x, logx, log1mx) {
    // I_x(a, 1/2)
    if (x <= 0) return 0;
    if (x >= 1) return 1;
    const lbt = lgammaRatioHalf(a) - lgamma(0.5) + a * logx + 0.5 * log1mx;
    if (x < (a + 1) / (a + 2.5)) return (Math.exp(lbt) * betacf(a, 0.5, x)) / a;
    return 1 - (Math.exp(lbt) * betacf(0.5, a, 1 - x)) / 0.5;
  }

  // P(|T| > |t|) for Student's t on df (normal when df is null or infinite)
  function twoSidedP(stat, df) {
    if (stat === null || stat === undefined || Number.isNaN(stat)) return NaN;
    const t = Math.abs(stat);
    if (!Number.isFinite(t)) return 0;
    if (df === null || df === undefined || !Number.isFinite(df)) return erfc(t / Math.SQRT2);
    if (t === 0) return 1;
    if (df >= 1e4) {
      // Hill (1970), ACM Algorithm 395
      const a = df - 0.5, b = 48 * a * a;
      let y = a * Math.log1p((t * t) / df);
      y = (((((-0.4 * y - 3.3) * y - 24) * y - 85.5) / (0.8 * y * y + 100 + b) + y + 3) / b + 1) * Math.sqrt(y);
      return erfc(y / Math.SQRT2);
    }
    const r = (t * t) / df;
    return betaincHalf(df / 2, 1 / (1 + r), -Math.log1p(r), Math.log(r) - Math.log1p(r));
  }

  // the normal quantile: Acklam's approximation with one Halley step on erfc
  function qnorm(p) {
    const a = [-3.969683028665376e1, 2.209460984245205e2, -2.759285104469687e2, 1.38357751867269e2, -3.066479806614716e1, 2.506628277459239];
    const b = [-5.447609879822406e1, 1.615858368580409e2, -1.556989798598866e2, 6.680131188771972e1, -1.328068155288572e1];
    const c = [-7.784894002430293e-3, -3.223964580411365e-1, -2.400758277161838, -2.549732539343734, 4.374664141464968, 2.938163982698783];
    const d = [7.784695709041462e-3, 3.224671290700398e-1, 2.445134137142996, 3.754408661907416];
    const lo = 0.02425;
    let x;
    if (p < lo) {
      const q = Math.sqrt(-2 * Math.log(p));
      x = (((((c[0] * q + c[1]) * q + c[2]) * q + c[3]) * q + c[4]) * q + c[5]) / ((((d[0] * q + d[1]) * q + d[2]) * q + d[3]) * q + 1);
    } else if (p <= 1 - lo) {
      const q = p - 0.5, r = q * q;
      x = ((((((a[0] * r + a[1]) * r + a[2]) * r + a[3]) * r + a[4]) * r + a[5]) * q) / (((((b[0] * r + b[1]) * r + b[2]) * r + b[3]) * r + b[4]) * r + 1);
    } else {
      const q = Math.sqrt(-2 * Math.log(1 - p));
      x = -(((((c[0] * q + c[1]) * q + c[2]) * q + c[3]) * q + c[4]) * q + c[5]) / ((((d[0] * q + d[1]) * q + d[2]) * q + d[3]) * q + 1);
    }
    const e = 0.5 * erfc(-x / Math.SQRT2) - p;
    const u = e * Math.sqrt(2 * Math.PI) * Math.exp((x * x) / 2);
    return x - u / (1 + (x * u) / 2);
  }

  function criticalValue(level, df) {
    const alpha = 1 - level;
    const z = qnorm(1 - alpha / 2);
    if (df === null || df === undefined || !Number.isFinite(df)) return z;
    let lo = z, hi = Math.max(2 * z, 1);
    while (twoSidedP(hi, df) > alpha) hi *= 2;
    for (let i = 0; i < 200; i++) {
      const mid = (lo + hi) / 2;
      if (twoSidedP(mid, df) > alpha) lo = mid; else hi = mid;
      if (hi - lo < 1e-14 * hi) break;
    }
    return (lo + hi) / 2;
  }

  // ------------------------------------------------------------ record views

  function num(v) {
    if (v && typeof v === "object" && !Array.isArray(v)) v = v.value;
    if (v === null || v === undefined || typeof v === "boolean") return NaN;
    if (typeof v === "number") return v;
    if (typeof v === "string") return v === "NaN" ? NaN : v === "Inf" ? Infinity : v === "-Inf" ? -Infinity : NaN;
    return NaN;
  }

  function metricValue(v) {
    if (v && typeof v === "object" && !Array.isArray(v)) return "value" in v ? v.value : undefined;
    if (v === "NaN" || v === "Inf" || v === "-Inf") return num(v);
    return v;
  }

  function vcovs(rec) {
    const v = (rec.structures || {}).vcov;
    if (v === undefined || v === null) return [];
    return Array.isArray(v) ? v : [v];
  }

  function clusterList(v) {
    const cl = v.cluster || [];
    return typeof cl === "string" ? [cl] : cl;
  }

  function vcovLabel(v) {
    const cl = clusterList(v);
    return cl.length ? "by: " + cl.join(" & ") : String(v.type || "?");
  }

  function pickVcov(rec, sel) {
    const vs = vcovs(rec);
    if (sel === null || sel === undefined || sel === "") return vs.find((v) => v.default === true) || null;
    if (typeof sel === "number") {
      if (sel < 0 || sel >= vs.length) throw new Error(`the record has ${vs.length} vcov`);
      return vs[sel];
    }
    const hits = vs.filter((v) => [v.type, vcovLabel(v), clusterList(v).join(" & ")].includes(sel));
    if (!hits.length) throw new Error(`no vcov '${sel}'; the record has: ` + vs.map((v) => `${v.type} (${vcovLabel(v)})`).join(", "));
    if (hits.length > 1) throw new Error(`vcov '${sel}' matches ${hits.length} matrices; pick one by position`);
    return hits[0];
  }

  const PARAM = ["estimate", "std_error", "statistic", "p_value", "conf_low", "conf_high"];

  function tidy(rec, opts) {
    opts = opts || {};
    const component = opts.component === undefined ? null : opts.component;
    const rows = [];
    for (const p of rec.parameters || []) {
      const comp = p.component === undefined ? null : p.component;
      if (component === null && comp !== null) continue;
      if (component !== null && component !== "all") {
        const want = Array.isArray(component) ? component : [component];
        if (!want.includes(comp)) continue;
      }
      if (p.dropped !== undefined && p.dropped !== null && !opts.dropped) continue;
      const row = { term: p.term };
      for (const k of ["response", "component", "dropped", "mediation"]) if (p[k] !== undefined && p[k] !== null) row[k] = p[k];
      for (const k of PARAM) row[k] = num(p[k]);
      rows.push(row);
    }
    const sel = opts.vcov === undefined ? null : opts.vcov;
    const v = pickVcov(rec, sel);
    const recompute = sel !== null && sel !== "" && !(v || {}).default;
    let dft = num((v || {}).df_t);
    dft = Number.isNaN(dft) ? null : dft;
    if (recompute) {
      if (v.kind === "link") throw new Error(`this vcov is in attachment '${v.attachment}'`);
      const labels = v.labels || v.row_labels || [];
      const diag = new Map(labels.map((l, i) => [l, num(v.data[i][i])]));
      for (const r of rows) {
        const vv = diag.has(r.term) ? diag.get(r.term) : NaN;
        const se = vv >= 0 ? Math.sqrt(vv) : NaN;
        r.std_error = se;
        r.statistic = se ? r.estimate / se : NaN;
        r.p_value = twoSidedP(r.statistic, dft);
      }
    }
    const level = num((rec.metrics || {}).conf_level);
    const want = opts.confLevel !== undefined && opts.confLevel !== null ? opts.confLevel : Number.isNaN(level) ? 0.95 : level;
    if (recompute || Number.isNaN(level) || Math.abs(want - level) > 1e-12 || rows.every((r) => Number.isNaN(r.conf_low))) {
      const q = criticalValue(want, dft);
      for (const r of rows) {
        r.conf_low = r.estimate - q * r.std_error;
        r.conf_high = r.estimate + q * r.std_error;
      }
    }
    return rows;
  }

  function glance(rec, opts) {
    opts = opts || {};
    const which = opts.metrics || "table";
    let ms = {};
    for (const [k, v] of Object.entries(rec.metrics || {})) if (k !== "conf_level") ms[k] = v;
    if (which === "table") {
      if (!("rmse" in ms) && "rss" in ms && "nobs" in ms) {
        const n = num(ms.nobs);
        ms.rmse = n > 0 ? Math.sqrt(num(ms.rss) / n) : NaN;
      }
      const kept = {};
      for (const k of TABLE_METRICS) if (k in ms) kept[k] = ms[k];
      ms = kept;
    }
    const out = {};
    for (const [k, v] of Object.entries(ms)) {
      if (v && typeof v === "object" && !Array.isArray(v) && !("value" in v)) continue;
      out[k] = metricValue(v);
    }
    const v = pickVcov(rec, opts.vcov === undefined ? null : opts.vcov);
    if (v) out.vcov_type = vcovLabel(v);
    const fes = (rec.specification || {}).fixed_effects;
    if (fes && fes.length) out.fixed_effects = fes.slice();
    return out;
  }

  // ------------------------------------------------------------ canonical JSON and hashes

  // RFC 8785: ECMAScript number and string forms, keys sorted by UTF-16 code units
  function canonicalJSON(v) {
    if (v === null || typeof v !== "object") return JSON.stringify(v);
    if (Array.isArray(v)) return "[" + v.map(canonicalJSON).join(",") + "]";
    const keys = Object.keys(v).filter((k) => v[k] !== undefined).sort();
    return "{" + keys.map((k) => JSON.stringify(k) + ":" + canonicalJSON(v[k])).join(",") + "}";
  }

  async function sha256Hex(text) {
    const subtle = (typeof crypto !== "undefined" && crypto.subtle) || (typeof require === "function" ? require("crypto").webcrypto.subtle : null);
    if (!subtle) return null;
    const buf = await subtle.digest("SHA-256", new TextEncoder().encode(text));
    return Array.from(new Uint8Array(buf)).map((b) => b.toString(16).padStart(2, "0")).join("");
  }

  const recordSha256 = (rec) => sha256Hex(canonicalJSON(rec));

  // ------------------------------------------------------------ table specs

  // the test labelled key, else the first named key; for a column of one equation (response),
  // tests of another equation are passed over; a column of effect rows (mediation) has none
  function equations(rec) {
    const eq = (rec.structures || {}).equations;
    return isObj(eq) && Array.isArray(eq.per_response) ? eq.per_response.filter(isObj) : [];
  }

  // the fit statistics of a column's equation (structures.equations): the entry with the
  // column's response and component; null for a column without response
  function equationFit(rec, col) {
    if (!col.response || col.mediation === true) return null;
    const comp = col.component === undefined ? null : col.component;
    const e = equations(rec).find((x) => x.response === col.response && (x.component === undefined ? null : x.component) === comp);
    if (!e) return null;
    const out = {};
    for (const [k, v] of Object.entries(e)) {
      if (k === "response" || k === "component" || (isObj(v) && !("value" in v))) continue;
      out[k] = metricValue(v);
    }
    return out;
  }

  function findTest(rec, key, col) {
    col = col || {};
    if (col.mediation === true) return null;
    let tests = rec.tests || [];
    if (col.response) {
      tests = tests.filter((t) => t.response === undefined || t.response === null ||
        (t.response === col.response && (t.component === undefined ? null : t.component) === (col.component === undefined ? null : col.component)));
    }
    return tests.find((t) => t.label === key) || tests.find((t) => t.name === key) || null;
  }

  function fixed(x, digits) {
    if (x === null || x === undefined || Number.isNaN(x)) return "";
    if (!Number.isFinite(x)) return x > 0 ? "Inf" : "-Inf";
    let s = x.toFixed(digits);
    if (s.startsWith("-") && Number(s) === 0) s = s.slice(1);
    return s;
  }

  function statValue(x, digits, thousands) {
    if (x === null || x === undefined) return "";
    if (typeof x === "boolean") return x ? "Yes" : "No";
    if (typeof x === "string") return x;
    if (Number.isNaN(x)) return "";
    if (Number.isFinite(x) && Number.isInteger(x) && Math.abs(x) < 1e15) {
      const s = Math.abs(x).toString().replace(/\B(?=(\d{3})+(?!\d))/g, thousands);
      return (x < 0 ? "-" : "") + s;
    }
    return fixed(x, digits);
  }

  function pValue(p, digits, style) {
    if (p === null || p === undefined || Number.isNaN(p)) return "";
    if (style === "less_than" && p < 10 ** -digits) return "<" + fixed(10 ** -digits, digits);
    return fixed(p, digits);
  }

  function fill(template, row, digits, pDigits, pStyle, missing) {
    const vals = {};
    for (const m of template.matchAll(PLACEHOLDER)) {
      const x = row[m[1]];
      if (x === null || x === undefined || Number.isNaN(x)) return missing;
      vals[m[1]] = m[1] === "p_value" || m[1] === "star_p" ? pValue(x, pDigits, pStyle) : fixed(x, digits);
    }
    return template.replace(PLACEHOLDER, (_, n) => vals[n]);
  }

  function starsFor(p, thresholds, symbols) {
    if (p === null || p === undefined || Number.isNaN(p)) return "";
    let out = "";
    thresholds.forEach((t, i) => { if (p < t) out = symbols[i]; });
    return out;
  }

  function issue(level, path, message) { return { level, path, message }; }

  // records: Map of meta.id -> {record, member, source}; also keyed "source\u0000id"
  function indexRecords(items) {
    const idx = new Map();
    for (const it of items) {
      const id = ((it.record || {}).meta || {}).id;
      if (!id) continue;
      if (it.source && !idx.has(it.source + "\u0000" + id)) idx.set(it.source + "\u0000" + id, it);
      if (!idx.has(id)) idx.set(id, it);
    }
    return idx;
  }

  function lookup(idx, col) {
    return (col.source && idx.get(col.source + "\u0000" + col.record)) || idx.get(col.record) || null;
  }

  // column groups (spec/table.md 3.2): a label over columns [first, last], numbered from 1 as
  // the (1), (2) headings; ranges in the table and not overlapping
  function spannerIssues(spec, n) {
    const sp = spec.spanners;
    if (sp === undefined || sp === null) return [];
    if (!Array.isArray(sp)) return [issue("error", "spanners", "a list of {label, columns: [first, last]}")];
    const out = [];
    const taken = new Map();
    sp.forEach((g, j) => {
      const path = `spanners[${j}]`;
      if (!g || typeof g !== "object" || typeof g.label !== "string") { out.push(issue("error", path, "a column group needs a `label` (text)")); return; }
      const c = g.columns;
      const ok = Array.isArray(c) && c.length === 2 && c.every((x) => Number.isInteger(x));
      if (!ok || !(1 <= c[0] && c[0] <= c[1] && c[1] <= n)) { out.push(issue("error", `${path}.columns`, `[first, last], column numbers from 1 to ${n}`)); return; }
      for (let k = c[0]; k <= c[1]; k++) {
        if (taken.has(k)) { out.push(issue("error", `${path}.columns`, `column ${k} is in spanners[${taken.get(k)}] too`)); break; }
        taken.set(k, j);
      }
    });
    if (sp.length && Array.isArray(spec.head) && !spec.head.includes("spanner")) out.push(issue("warning", "spanners", "not shown: `head` has no 'spanner' row"));
    return out;
  }

  // a panel's own settings, each the top level's unless it sets it (spec/table.md 4.1)
  const PANEL_FIELDS = ["rows", "keep", "drop", "keep_unlisted", "estimate", "uncertainty"];

  function columnIssues(cols, ids, path) {
    const out = [];
    cols.forEach((c, i) => {
      if (!c || !c.record) out.push(issue("error", `${path}[${i}]`, "a column needs `record` (a meta.id)"));
      else if (c.source !== undefined && c.source !== null && !ids.includes(c.source)) out.push(issue("error", `${path}[${i}].source`, `no source '${c.source}'`));
      if (c && "mediation" in c && typeof c.mediation !== "boolean") out.push(issue("error", `${path}[${i}].mediation`, "true or false"));
      if (c && "significance" in c) out.push(...sigIssues(c.significance, `${path}[${i}].significance`));
    });
    return out;
  }
  // keep/drop patterns, lines and `estimate` of the top level or (pre "panels[k].") a panel as
  // it sees the spec; `only` limits a panel's checks to the fields it sets
  function blockIssues(spec, pre, only) {
    const out = [];
    for (const key of ["keep", "drop"]) {
      if (only && !only.includes(key)) continue;
      (spec[key] || []).forEach((p, j) => {
        try { new RegExp(p); } catch (e) { out.push(issue("error", `${pre}${key}[${j}]`, `pattern doesn't compile: ${e.message}`)); }
      });
    }
    if (!only || only.includes("uncertainty")) out.push(...lineIssues(spec).map((x) => issue(x.level, pre + x.path, x.message)));
    if (!only || only.includes("estimate") || only.includes("uncertainty")) {
      if ("estimate" in spec && typeof spec.estimate !== "boolean") out.push(issue("error", `${pre}estimate`, "true or false"));
      else if (spec.estimate === false && !uncertaintyLines(spec).length) out.push(issue("error", `${pre}estimate`, "with no estimate and no lines, terms have nothing to show"));
    }
    return out;
  }
  const statsIssues = (stats, n, path) => stats.flatMap((s, j) => (s && s.values && s.values.length !== n ? [issue("error", `${path}[${j}].values`, `${s.values.length} values for ${n} columns`)] : []));

  // significance (spec/table.md 5.1): "p_value_adjusted", "resampling", {test, value} or null
  const SIG_ROW = ["p_value_adjusted", "resampling"];
  function sigIssues(sig, path) {
    if (sig === undefined || sig === null || SIG_ROW.includes(sig)) return [];
    if (sig && typeof sig === "object" && !Array.isArray(sig) && typeof sig.test === "string" && Object.keys(sig).every((k) => k === "test" || k === "value")) {
      const v = sig.value === undefined ? "p_value" : sig.value;
      return v === "p_value" || v === "p_value_adjusted" ? [] : [issue("error", `${path}.value`, "'p_value' or 'p_value_adjusted'")];
    }
    return [issue("error", path, "'p_value_adjusted', 'resampling', or {test, value}")];
  }
  // the p-value a column's stars use: its own significance, else the table's
  const sigOf = (spec, col) => ("significance" in col ? col.significance : spec.significance === undefined ? null : spec.significance);
  // the p-value for row r's stars and {star_p}: the coefficient's; the row's adjusted or
  // resampling p-value; or the named test's about this term alone. null when missing
  function sigP(sig, r, c) {
    let x;
    if (sig === null || sig === undefined) x = r.p_value;
    else if (sig === "p_value_adjusted") x = r.p_value_adjusted;
    else if (sig === "resampling") x = r.resampling_p_value;
    else {
      let tests = (c.found.record.tests || []).filter((t) => Array.isArray(t.terms) && t.terms.length === 1 && t.terms[0] === r.term);
      if (c.spec.response) tests = tests.filter((t) => t.response === undefined || t.response === null || t.response === c.spec.response);
      const t = tests.find((t) => t.label === sig.test) || tests.find((t) => t.name === sig.test);
      x = t ? t[sig.value || "p_value"] : undefined;
    }
    x = x === undefined || x === null ? NaN : num(x);
    return Number.isNaN(x) ? null : x;
  }
  function sigWhat(sig) {
    if (sig === "p_value_adjusted") return "adjusted p-value";
    if (sig === "resampling") return "resampling p-value";
    return `${sig.test} test` + (sig.value === "p_value_adjusted" ? " adjusted p-value" : "");
  }
  function sigDesc(sig) {
    if (sig === null || sig === undefined) return "the coefficients' p-values";
    if (sig === "p_value_adjusted") return "p-values adjusted for multiple testing";
    if (sig === "resampling") return "resampling p-values";
    return `the ${sig.test} test's${sig.value === "p_value_adjusted" ? " adjusted" : ""} p-values`;
  }
  // what the stars' p-values are when some column doesn't use the coefficients' own
  function sigNote(views) {
    const by = new Map();
    for (const v of views) v.columns.forEach((c, j) => {
      const d = sigDesc(sigOf(v, c));
      if (!by.has(d)) by.set(d, []);
      if (!by.get(d).includes(`(${j + 1})`)) by.get(d).push(`(${j + 1})`);
    });
    const keys = [...by.keys()];
    if (keys.length === 1 && keys[0] === sigDesc(null)) return "";
    if (keys.length === 1) return `; stars from ${keys[0]}`;
    return "; stars from " + keys.map((d) => `${d} in ${by.get(d).join(", ")}`).join("; ");
  }

  // the table's blocks of estimates, each the spec as that block sees it: without panels, the
  // spec; else one per panel, with its label, columns, rows, keep, drop, keep_unlisted,
  // estimate and uncertainty where it sets them, and only its own stats
  function panelSpecs(spec) {
    if (!spec.panels || !spec.panels.length) return [spec];
    return spec.panels.map((pn) => {
      const v = Object.assign({}, spec);
      delete v.panels;
      for (const f of [...PANEL_FIELDS, "columns"]) if (f in pn) v[f] = pn[f];
      v.stats = pn.stats || [];
      v.panel_label = pn.label === undefined ? "" : pn.label;
      return v;
    });
  }

  // rows no record has a term for, and stats no record has (warnings), among `recs`
  function recordWarnings(rows, stats, recs, pre) {
    const out = [];
    const terms = new Set(recs.flatMap((r) => (r.parameters || []).map((p) => p.term)));
    rows.forEach((row, j) => {
      const names = row.terms || [row.term];
      if (!row.reference && !names.some((n) => terms.has(n))) out.push(issue("warning", `${pre}rows[${j}]`, `no column has ${names.join(", ")}`));
    });
    stats.forEach((s, j) => {
      if ("metric" in s) {
        const ok = recs.some((r) => s.metric in (r.metrics || {}) || (s.metric === "rmse" && "rss" in (r.metrics || {})) || equations(r).some((e) => s.metric in e));
        if (!ok) out.push(issue("warning", `${pre}stats[${j}]`, `no record has metric '${s.metric}'`));
      } else if ("fixed_effect" in s) {
        if (!recs.some((r) => ((r.specification || {}).fixed_effects || []).includes(s.fixed_effect))) out.push(issue("warning", `${pre}stats[${j}]`, `no record has fixed effect '${s.fixed_effect}'`));
      } else if ("test" in s) {
        if (!recs.some((r) => findTest(r, s.test))) out.push(issue("warning", `${pre}stats[${j}]`, `no record has test '${s.test}'`));
      }
    });
    return out;
  }

  function validateTable(spec, idx) {
    const out = [];
    if (spec.schema !== TABLE_SCHEMA) out.push(issue("error", "schema", `expected '${TABLE_SCHEMA}'`));
    const cols = Array.isArray(spec.columns) ? spec.columns : [];
    if (!cols.length) out.push(issue("error", "columns", "at least one column"));
    const ids = (spec.sources || []).map((s) => s.id);
    for (const d of new Set(ids.filter((x, i) => ids.indexOf(x) !== i))) out.push(issue("error", "sources", `duplicate source id '${d}'`));
    out.push(...columnIssues(cols, ids, "columns"));
    out.push(...blockIssues(spec, "", null));
    if (spec.head !== undefined && spec.head !== null) {
      if (!Array.isArray(spec.head)) out.push(issue("error", "head", "a list of 'number', 'response', 'label', 'spanner'"));
      else {
        const labels = rowLabels(spec);
        const seen = [];
        spec.head.forEach((k, j) => {
          if (k && typeof k === "object" && !Array.isArray(k)) {
            if (Object.keys(k).join() !== "row" || typeof k.row !== "string" || !k.row) out.push(issue("error", `head[${j}]`, "a term heading row is {'row': '<row label>'}"));
            else if (!labels.has(k.row)) out.push(issue("error", `head[${j}]`, `no estimate row is labelled '${k.row}'`));
            else if (seen.includes(k.row)) out.push(issue("error", `head[${j}]`, `the row '${k.row}' appears twice`));
            else seen.push(k.row);
          } else if (!HEAD_KINDS.includes(k)) out.push(issue("error", `head[${j}]`, `'${k}' is not one of 'number', 'response', 'label', 'spanner' or {'row': ...}`));
          else if (spec.head.indexOf(k) !== j) out.push(issue("error", `head[${j}]`, `'${k}' appears twice`));
        });
      }
    }
    out.push(...spannerIssues(spec, cols.length));
    out.push(...sigIssues(spec.significance, "significance"));
    out.push(...statsIssues(spec.stats || [], cols.length, "stats"));
    let panels = spec.panels;
    if (panels !== undefined && panels !== null) {
      if (!Array.isArray(panels) || !panels.length) { out.push(issue("error", "panels", "a list of at least one panel")); panels = []; }
      panels.forEach((pn, k) => {
        const pre = `panels[${k}]`;
        if (!pn || typeof pn !== "object" || Array.isArray(pn)) { out.push(issue("error", pre, "a panel is an object with a `label`")); return; }
        if (typeof pn.label !== "string") out.push(issue("error", `${pre}.label`, "a panel needs a `label` (text)"));
        if ("columns" in pn) {
          const pc = pn.columns;
          if (!Array.isArray(pc) || pc.length !== cols.length) out.push(issue("error", `${pre}.columns`, `${Array.isArray(pc) ? pc.length : 0} columns; the table has ${cols.length}`));
          else out.push(...columnIssues(pc, ids, `${pre}.columns`));
        }
        const view = Object.assign({}, spec);
        for (const f of PANEL_FIELDS) if (f in pn) view[f] = pn[f];
        out.push(...blockIssues(view, `${pre}.`, PANEL_FIELDS.filter((f) => f in pn)));
        out.push(...statsIssues(pn.stats || [], cols.length, `${pre}.stats`));
      });
    }
    if (!idx) return out;
    const find = (list, path) => {
      const recs = [];
      list.forEach((c, i) => {
        if (!c || !c.record) return;
        const f = lookup(idx, c);
        if (!f) { out.push(issue("error", `${path}[${i}]`, `record ${c.record} not found`)); return; }
        recs.push(f.record);
        if (c.vcov !== undefined && c.vcov !== null) {
          try { pickVcov(f.record, c.vcov); } catch (e) { out.push(issue("warning", `${path}[${i}].vcov`, e.message)); }
        }
      });
      return recs;
    };
    const top = find(cols, "columns");
    const ps = (Array.isArray(panels) ? panels : []).filter((p) => p && typeof p === "object" && !Array.isArray(p));
    if (!ps.length) { out.push(...recordWarnings(spec.rows || [], spec.stats || [], top, "")); return out; }
    const every = [...top], inherit = [];
    ps.forEach((pn, k) => {
      const own = Array.isArray(pn.columns) ? find(pn.columns, `panels[${k}].columns`) : top;
      every.push(...own);
      if ("rows" in pn) out.push(...recordWarnings(pn.rows || [], [], own, `panels[${k}].`));
      else inherit.push(...own);
      out.push(...recordWarnings([], pn.stats || [], own, `panels[${k}].`));
    });
    if (inherit.length) out.push(...recordWarnings(spec.rows || [], [], inherit, ""));
    out.push(...recordWarnings([], spec.stats || [], every, ""));
    return out;
  }

  // Check columns' sha256 pins (async: hashing)
  async function checkPins(spec, idx) {
    const out = [];
    const all = [...(spec.columns || []).map((c, i) => [`columns[${i}]`, c]),
      ...(spec.panels || []).flatMap((p, k) => (p && Array.isArray(p.columns) ? p.columns.map((c, i) => [`panels[${k}].columns[${i}]`, c]) : []))];
    for (const [path, c] of all) {
      if (!c || !c.sha256) continue;
      const f = lookup(idx, c);
      if (!f) continue;
      const h = await recordSha256(f.record);
      if (h && h !== c.sha256) out.push(issue("warning", `${path}.sha256`, "the record has changed since the table was made"));
    }
    return out;
  }

  const HEAD_KINDS = ["number", "response", "label", "spanner"];
  const REFERENCE_TEXT = "—"; // a reference row's text with "reference": true
  const DEFAULT_HEAD = ["number", "response"];

  // A column's dependent variable: its `response`, else the one response its rows share (a
  // first stage's endogenous variable), else the record's `meta.responses`; then relabelled.
  // A column's rows: the record's tidy rows for its vcov and component, then those of its
  // response; mediation true keeps only effect rows (parameters[*].mediation), false leaves them out
  function columnRows(record, c) {
    let rows = tidy(record, { vcov: c.vcov, component: c.component });
    // the rows' other p-values (spec/table.md 5.1), from the parameters tidy() kept, in order
    const comp = c.component === undefined ? null : c.component;
    const kept = (record.parameters || []).filter((p) => (p.component === undefined ? null : p.component) === comp && (p.dropped === undefined || p.dropped === null));
    if (kept.length === rows.length) rows.forEach((r, i) => {
      r.p_value_adjusted = num(kept[i].p_value_adjusted);
      r.resampling_p_value = num((kept[i].resampling || {}).p_value);
    });
    if (c.mediation === true) return rows.filter((r) => r.mediation !== undefined);
    if (c.mediation === false) rows = rows.filter((r) => r.mediation === undefined);
    if (c.response) rows = rows.filter((r) => r.response === c.response);
    return rows;
  }

  const EFFECTS_HEADING = "Effects";

  // the columns that show a mediation record the way PROCESS lays it out: one per equation
  // (each response with coefficient rows, in meta.responses order) and one of the effect rows;
  // a record without effect rows, or with one equation's coefficients at most, gets one column
  function mediationColumns(record) {
    const rid = record.meta.id;
    const rows = tidy(record);
    if (!rows.some((r) => r.mediation !== undefined)) return [{ record: rid }];
    const eqs = [];
    for (const r of rows) if (r.mediation === undefined && r.response && !eqs.includes(r.response)) eqs.push(r.response);
    const order = ((record.meta || {}).responses || []).map(String);
    const pos = (x) => (order.includes(x) ? order.indexOf(x) : order.length);
    eqs.sort((a, b) => pos(a) - pos(b));
    if (eqs.length < 2) return [{ record: rid }];
    const med = ((record.specification || {}).mediation) || {};
    const mediators = (med.mediators || []).map(String);
    const outcome = med.outcome, treat = med.treatment;
    const eq = (y) => {
      const c = { record: rid, response: y, mediation: false };
      const role = mediators.includes(y) ? "Mediator" : outcome != null && y === String(outcome) ? "Outcome" : null;
      if (role) c.header = role;
      return c;
    };
    const eff = { record: rid, mediation: true };
    if (treat && outcome) eff.header = `${treat} \u2192 ${outcome}`;
    return [...eqs.map(eq), eff];
  }

  // (a column of effect rows is headed "Effects")
  function columnResponse(c, record, rows, labels) {
    let name = c.response;
    if (!name && c.mediation === true) name = EFFECTS_HEADING;
    if (!name) {
      const named = [...new Set(rows.filter((r) => r.response).map((r) => r.response))].sort();
      if (named.length === 1) name = named[0];
    }
    if (!name) name = ((record.meta || {}).responses || []).map(String).join(", ");
    return String(Object.prototype.hasOwnProperty.call(labels, name) ? labels[name] : name);
  }

  // The heading rows, top to bottom (spec `head`); a response or label row that would be
  // empty in every column is left out.
  // the heading rows, top to bottom (spec head; with column groups, by default spanner,
  // number, response); a spanner row has each group's label in its first column and
  // spans [{label, first, last}] with columns counted from 0
  // each listed estimate row's label (its label, else its first term) -> its terms: the top
  // level's rows, then each panel's; the first row with a label wins (spec 3.1)
  function rowLabels(spec) {
    const out = new Map();
    for (const b of [spec, ...(Array.isArray(spec.panels) ? spec.panels : [])]) {
      for (const row of (b && Array.isArray(b.rows) ? b.rows : [])) {
        if (!row || typeof row !== "object") continue;
        const names = row.terms || (row.term ? [row.term] : []);
        const label = row.label || names[0];
        if (label && !out.has(label)) out.set(label, names.map(String));
      }
    }
    return out;
  }

  function headRows(spec, cols) {
    const out = [];
    const groups = spec.spanners || [];
    for (const kind of spec.head || [...(groups.length ? ["spanner"] : []), ...DEFAULT_HEAD]) {
      if (kind === "spanner") {
        if (!groups.length) continue;
        const cells = cols.map(() => "");
        const spans = [];
        for (const g of groups.slice().sort((a, b) => a.columns[0] - b.columns[0])) {
          const first = g.columns[0] - 1, last = g.columns[1] - 1;
          cells[first] = g.label;
          spans.push({ label: g.label, first, last });
        }
        out.push({ kind: "spanner", cells, spans });
        continue;
      }
      if (kind && typeof kind === "object") {
        // the term each column shows on that row: the first of the row's terms it has
        const names = rowLabels(spec).get(kind.row) || [];
        out.push({ kind: "row", row: kind.row, cells: cols.map((c) => names.find((n) => c.order.includes(n)) || "") });
        continue;
      }
      const cells = cols.map((c) => c[kind]);
      if (kind !== "number" && !cells.some(Boolean)) continue;
      out.push({ kind, cells });
    }
    return out;
  }

  function sparkMark(r) {
    const v = [r.conf_low, r.estimate, r.conf_high];
    if (v.some((x) => typeof x !== "number" || !Number.isFinite(x))) return null;
    return { low: v[0], estimate: v[1], high: v[2] };
  }

  // each mark's axis [lo, hi], holding 0: shared down a column, along a row or across the
  // table (the line's scale), among sparkline lines with the same scale. A cell without an
  // interval (a term the column lacks, or a reference row's) takes its group's axis, for its
  // 0 rule; in a group with no intervals it is left blank (null)
  function sparkDomains(rows) {
    const groups = new Map();
    rows.forEach((r, i) => {
      const sp = r.sparkline;
      if (!sp) return;
      sp.marks.forEach((m, j) => {
        if (!m) return;
        const key = sp.scale + "/" + { column: j, row: i, table: 0 }[sp.scale];
        if (!groups.has(key)) groups.set(key, []);
        groups.get(key).push([i, j, m]);
      });
    });
    for (const ms of groups.values()) {
      const real = ms.map((x) => x[2]).filter((m) => "estimate" in m);
      if (!real.length) { for (const [i, j] of ms) rows[i].sparkline.marks[j] = null; continue; }
      let lo = Math.min(0, ...real.map((m) => m.low));
      let hi = Math.max(0, ...real.map((m) => m.high));
      if (lo === hi) { lo = -1; hi = 1; }
      for (const [, , m] of ms) m.domain = [lo, hi];
    }
  }

  function sparkDark(color) {
    return "#" + [1, 3, 5].map((k) => Math.floor(parseInt(color.slice(k, k + 2), 16) * 13 / 20).toString(16).padStart(2, "0")).join("");
  }

  const SPARK_W = 80, SPARK_H = 16;
  const HALO = 'style="stroke:var(--bg,#ffffff)"';

  // where 0, the low end, the estimate and the high end fall across the 80-pixel width, in
  // tenths of a pixel, rounded half up with integers so every renderer draws the same
  // across the drawing's width: 80 pixels unless a Word table's width sets it
  function sparkX(m, v, width) {
    const w = width === undefined ? SPARK_W : width;
    const [lo, hi] = m.domain;
    const pad = 4;
    return Math.floor((pad + (v - lo) / (hi - lo) * (w - 2 * pad)) * 10 + 0.5);
  }
  function sparkXs(m, width) {
    return [0, m.low, m.estimate, m.high].map((v) => sparkX(m, v, width));
  }
  // where 0 falls: all a cell without an interval needs
  const sparkX0 = (m, width) => sparkX(m, 0, width);
  const tenths = (n) => `${Math.floor(n / 10)}.${n % 10}`;
  // (a + 2b) / 3 tenths in hundredths, rounded half up: a quadratic's control point as a cubic's
  const third = (a, b) => { const n = Math.floor((20 * (a + 2 * b) + 3) / 6); return `${Math.floor(n / 100)}.${String(n % 100).padStart(2, "0")}`; };
  const tikzRGB = (c) => { const [r, g, b] = [1, 3, 5].map((k) => parseInt(c.slice(k, k + 2), 16)); return `{rgb,255:red,${r};green,${g};blue,${b}}`; };
  const TIKZ_NOTE = "% Sparklines are TikZ pictures (\\usepackage{tikz}), drawn for 12pt rows (10pt type, \\arraystretch 1) so a column of them joins";

  // the SVG's marks in TikZ (1 px = 0.75 pt), y up from the baseline: the 0 rule over a
  // 12 pt row (-4.8 to 11.2), the interval at 3.2. A cell without an interval has the rule
  // alone, a reference row's a hollow dot at 0. rows > 1 (beside, centred on the term's rows)
  // keeps the picture's size to its row but draws the rule down through the rows below and
  // the marks at their middle; ruleOnly draws only the rule
  function sparkTikz(m, color, rows, ruleOnly) {
    if (!m) return "";
    const n = rows === undefined ? 1 : rows;
    const top = 112, bottom = 112 - 160 * n, mid = 112 - 80 * n;
    const x0 = tenths(sparkX0(m));
    const c = tikzRGB(color), d = tikzRGB(sparkDark(color));
    const y = sparkY(mid);
    let out = "\\tikz[x=.75pt,y=.75pt,baseline=0pt]{\\useasboundingbox (0,-4.8) rectangle (80,11.2);" +
      `\\draw[line width=.75pt,color=${tikzRGB("#555555")}] (${x0},${sparkY(bottom)}) -- (${x0},${sparkY(top)});`;
    if (ruleOnly) {
      // the rule only
    } else if ("estimate" in m) {
      const [, nl, ne, nh] = sparkXs(m);
      const [xl, xe, xh] = [nl, ne, nh].map(tenths);
      const a = third(nl, ne), b = third(nh, ne);
      const up = sparkY(mid + 40), down = sparkY(mid - 40);
      out += `\\fill[color=${c},fill opacity=.22] (${xl},${y}) .. controls (${a},${up}) and (${b},${up}) .. (${xh},${y})` +
        ` .. controls (${b},${down}) and (${a},${down}) .. (${xl},${y}) -- cycle;` +
        `\\draw[line width=.975pt,line cap=round,color=${c}] (${xl},${y}) -- (${xh},${y});` +
        `\\filldraw[fill=${c},draw=white,line width=.675pt] (${xl},${y}) circle[radius=1.425pt];` +
        `\\filldraw[fill=${c},draw=white,line width=.675pt] (${xh},${y}) circle[radius=1.425pt];` +
        `\\filldraw[fill=${d},draw=white,line width=.825pt] (${xe},${y}) circle[radius=2.175pt];`;
    } else if (m.reference) {
      out += `\\filldraw[fill=white,draw=${d},line width=.9pt] (${x0},${y}) circle[radius=1.95pt];`;
    }
    return out + "}";
  }

  const sparkY = (n) => (n < 0 ? "-" : "") + tenths(Math.abs(n));
  // the band, the line and the dots of one interval, centred at yt tenths of a pixel
  function sparkMarks(xl, xe, xh, yt, color) {
    const y = sparkY(yt), top = sparkY(yt - 60), bottom = sparkY(yt + 60);
    return `<path d="M${xl} ${y}Q${xe} ${top} ${xh} ${y}Q${xe} ${bottom} ${xl} ${y}Z" fill="${color}" fill-opacity="0.22"/>` +
      `<line x1="${xl}" y1="${y}" x2="${xh}" y2="${y}" stroke="${color}" stroke-width="1.3" stroke-linecap="round"/>` +
      `<circle cx="${xl}" cy="${y}" r="1.9" fill="${color}" stroke-width="0.9" ${HALO}/>` +
      `<circle cx="${xh}" cy="${y}" r="1.9" fill="${color}" stroke-width="0.9" ${HALO}/>` +
      `<circle cx="${xe}" cy="${y}" r="2.9" fill="${sparkDark(color)}" stroke-width="1.1" ${HALO}/>`;
  }

  // a reference row's mark: a hollow dot at 0 in the estimate dot's colour
  const sparkRing = (x0, yt, color) =>
    `<circle cx="${x0}" cy="${sparkY(yt)}" r="2.6" stroke="${sparkDark(color)}" stroke-width="1.2" style="fill:var(--bg,#ffffff)"/>`;
  const sparkLabel = (m, label) => label || (m.reference ? "reference or omitted" : "");
  // a cell's drawing: the interval's marks, a reference row's dot, or nothing (the rule alone)
  function sparkCell(m, width, yt, color) {
    if ("estimate" in m) {
      const [x0, xl, xe, xh] = sparkXs(m, width).map(tenths);
      return [x0, sparkMarks(xl, xe, xh, yt, color)];
    }
    const x0 = tenths(sparkX0(m, width));
    return [x0, m.reference ? sparkRing(x0, yt, color) : ""];
  }

  // height: the image's (pixels); the marks sit halfway down, or mid tenths of a pixel down
  function sparkSVG(m, color, label, height, mid, style, width) {
    if (!m) return "";
    const H = height === undefined ? SPARK_H : height;
    const Wd = width === undefined ? SPARK_W : width;
    const lab = sparkLabel(m, label);
    const [x0, marks] = sparkCell(m, Wd, mid === undefined || mid === null ? H * 5 : mid, color);
    return `<svg xmlns="http://www.w3.org/2000/svg" width="${Wd}" height="${H}" viewBox="0 0 ${Wd} ${H}" ` +
      (marks ? 'role="img"' : 'aria-hidden="true"') +
      (lab && marks ? ` aria-label="${escHTML(lab)}"` : "") + (style ? ` style="${style}"` : "") + ">" +
      `<line x1="${x0}" y1="0" x2="${x0}" y2="${H}" stroke="#555555" stroke-width="1"/>` +
      marks + "</svg>";
  }

  // only the 0 rule, for a term's other rows: an image height pixels tall, or (none) an SVG
  // filling its position:relative cell
  function sparkRule(m, height, width) {
    if (!m) return "";
    const Wd = width === undefined ? SPARK_W : width;
    const x0 = tenths(sparkX0(m, Wd));
    if (height === undefined || height === null) {
      return `<svg xmlns="http://www.w3.org/2000/svg" width="${SPARK_W}" height="100%" aria-hidden="true" style="position:absolute;top:0;left:calc(50% - 40px)">` +
        `<line x1="${x0}" y1="0" x2="${x0}" y2="100%" stroke="#555555" stroke-width="1"/></svg>`;
    }
    return `<svg xmlns="http://www.w3.org/2000/svg" width="${Wd}" height="${height}" viewBox="0 0 ${Wd} ${height}">` +
      `<line x1="${x0}" y1="0" x2="${x0}" y2="${height}" stroke="#555555" stroke-width="1"/></svg>`;
  }

  // a sparkline beside the estimates: as tall as its cell (the term's rows), the 0 rule its
  // full height and the marks halfway down, so a column of them joins into one axis
  function sparkSVGTall(m, color, label) {
    if (!m) return "";
    const lab = sparkLabel(m, label);
    const [x0, marks] = sparkCell(m, SPARK_W, 0, color);
    return `<svg xmlns="http://www.w3.org/2000/svg" width="${SPARK_W}" height="100%" ` +
      (marks ? 'role="img"' : 'aria-hidden="true"') +
      (lab && marks ? ` aria-label="${escHTML(lab)}"` : "") +
      ' style="position:absolute;top:0;left:calc(50% - 40px);overflow:visible">' +
      `<line x1="${x0}" y1="0" x2="${x0}" y2="100%" stroke="#555555" stroke-width="1"/>` +
      (marks ? '<svg y="50%" overflow="visible">' + marks + "</svg>" : "") + "</svg>";
  }

  const b64 = (s) => (typeof btoa === "function" ? btoa(s) : Buffer.from(s, "ascii").toString("base64"));

  function sparkImg(m, color, label, height, mid, ruleOnly, width) {
    if (!m) return "";
    const H = height === undefined ? SPARK_H : height;
    const Wd = width === undefined ? SPARK_W : width;
    const rule = ruleOnly || (!("estimate" in m) && !m.reference);
    const svg = rule ? sparkRule(m, H, Wd) : sparkSVG(m, color, "", H, mid, undefined, Wd);
    return `<img width="${Wd}" height="${H}" style="display:block;margin:0 auto;vertical-align:middle" alt="${rule ? "" : escHTML(sparkLabel(m, label))}" src="data:image/svg+xml;base64,${b64(svg)}">`;
  }

  function htmlCell(r, j) {
    const sp = r.sparkline;
    if (!sp) return `<td>${escHTML(r.cells[j])}</td>`;
    return `<td class="spark">${sparkSVG(sp.marks[j], sp.color, r.cells[j])}</td>`;
  }

  function buildTable(spec, idx) {
    const issues = validateTable(spec, idx);
    const errors = issues.filter((i) => i.level === "error");
    if (errors.length) throw new Error(errors.map((i) => `${i.path}: ${i.message}`).join("; "));
    const fmt = spec.format || {};
    const digits = fmt.digits !== undefined ? fmt.digits : 3;
    const stars = spec.stars || [];
    const symbols = fmt.star_symbols || stars.map((_, i) => "*".repeat(i + 1));
    const ctx = {
      idx, fmt, digits, stars, symbols,
      thousands: fmt.thousands !== undefined ? fmt.thousands : ",",
      missing: fmt.missing !== undefined ? fmt.missing : "",
      pDigits: fmt.p_digits !== undefined ? fmt.p_digits : digits,
      pStyle: fmt.p_style || "fixed",
      labels: spec.response_labels || {},
      sigMissing: new Map(),
    };
    const cols = makeColumns(spec.columns, ctx);
    const rows = [];
    const views = panelSpecs(spec);
    for (const v of views) {
      const pcols = v.columns !== spec.columns ? makeColumns(v.columns, ctx) : cols;
      if ("panel_label" in v) rows.push({ label: v.panel_label, cells: cols.map(() => ""), kind: "panel" });
      rows.push(...termRows(v, pcols, ctx));
      rows.push(...statRows(v.stats || [], pcols, ctx));
    }
    if (spec.panels && spec.panels.length) {
      const tail = statRows(spec.stats || [], cols, ctx);
      if (tail.length) tail[0].rule = true;
      rows.push(...tail);
    }
    const notes = (spec.notes || []).slice();
    if (stars.length && views.some((v) => v.estimate !== false)) notes.push(stars.map((t, i) => `${symbols[i]} p < ${t}`).join(", ") + sigNote(views));
    for (const v of views) {
      const note = uncertaintyNote(v, uncertaintyLines(v));
      if (note && !notes.includes(note)) notes.push(note);
    }
    return {
      title: spec.title === undefined ? null : spec.title,
      head: headRows(spec, cols),
      header: cols.map((c) => c.number),
      column_records: cols.map((c) => c.found.record.meta.id),
      rows,
      notes,
      warnings: [...issues.filter((i) => i.level === "warning").map((i) => `warning: ${i.path}: ${i.message}`),
        ...[...ctx.sigMissing.values()].map((m) => `warning: significance: column (${m.j + 1})${m.pl ? ` in ${m.pl}` : ""}: no ${sigWhat(m.sig)} for ${m.terms.join(", ")}; shown without stars`)],
    };
  }

  function makeColumns(columns, ctx) {
    return columns.map((c, i) => {
      const f = lookup(ctx.idx, c);
      const rows = columnRows(f.record, c);
      const label = c.header !== undefined ? c.header : (f.member || {}).label || (f.record.meta || {}).title || "";
      return {
        spec: c, found: f, tidy: new Map(rows.map((r) => [r.term, r])), order: rows.map((r) => r.term),
        number: `(${i + 1})`, response: columnResponse(c, f.record, rows, ctx.labels), label,
      };
    });
  }

  // a block's estimate rows and the lines under them (the whole table's, or a panel's);
  // sparkline axes are shared within the block
  function termRows(spec, cols, ctx) {
    const { digits, missing, stars, symbols, pDigits, pStyle } = ctx;
    const lines = uncertaintyLines(spec);
    const showEst = spec.estimate !== false;
    const listed = [];
    const taken = new Set();
    for (const row of spec.rows || []) {
      const names = row.terms || [row.term];
      const ref = row.reference === true ? REFERENCE_TEXT : row.reference || null;
      listed.push([row.label || names[0], names, ref]);
      names.forEach((n) => taken.add(n));
    }
    if (spec.keep_unlisted !== false) {
      const keep = (spec.keep || []).map((p) => new RegExp(p));
      const drop = (spec.drop || []).map((p) => new RegExp(p));
      const seen = [];
      for (const c of cols) {
        for (const t of c.order) {
          if (taken.has(t) || seen.includes(t)) continue;
          if (keep.length && !keep.some((k) => k.test(t))) continue;
          if (drop.some((d) => d.test(t))) continue;
          seen.push(t);
        }
      }
      for (const t of seen) listed.push([t, [t], null]);
    }

    const rows = [];
    for (const [label, names, ref] of listed) {
      const est = [];
      const below = lines.map(() => []);
      const marks = lines.map(() => []);
      const refs = []; // the columns showing the reference text
      cols.forEach((c, j) => {
        const n = names.find((x) => c.tidy.has(x));
        let r = n === undefined ? null : c.tidy.get(n);
        if (!r) {
          // a sparkline keeps its 0 rule (and a reference row's, a hollow dot at 0)
          est.push(ref === null ? missing : ref);
          if (ref !== null) refs.push(j);
          lines.forEach((t, k) => {
            below[k].push(ref === null ? missing : "");
            marks[k].push(isObj(t) ? (ref !== null ? { reference: true } : {}) : null);
          });
          return;
        }
        const sig = sigOf(spec, c.spec);
        const sp = sigP(sig, r, c);
        if (sp === null && sig !== null && stars.length && showEst) {
          const key = JSON.stringify([spec.panel_label === undefined ? null : spec.panel_label, j, JSON.stringify(sig)]);
          if (!ctx.sigMissing.has(key)) ctx.sigMissing.set(key, { pl: spec.panel_label, j, sig, terms: [] });
          ctx.sigMissing.get(key).terms.push(r.term);
        }
        r = Object.assign({}, r, { star_p: sp });
        est.push(fixed(r.estimate, digits) + starsFor(sp, stars, symbols));
        lines.forEach((t, k) => {
          if (isObj(t)) { below[k].push(fill(SPARK_TEXT, r, digits, pDigits, pStyle, missing)); marks[k].push(sparkMark(r)); }
          else below[k].push(fill(t, r, digits, pDigits, pStyle, missing));
        });
      });
      const block = [];
      if (showEst) block.push({ label, cells: est, kind: "estimate" });
      lines.forEach((t, k) => {
        const row = { label: "", cells: below[k], kind: "uncertainty" };
        if (isObj(t)) row.sparkline = Object.assign({}, t.sparkline, { marks: marks[k] });
        block.push(row);
      });
      // without the estimate, a term's first line opens its block and carries its label
      Object.assign(block[0], { label, kind: "estimate" });
      for (const j of refs) block[0].cells[j] = ref;
      rows.push(...block);
    }
    sparkDomains(rows);
    return rows;
  }

  function statRows(stats, cols, ctx) {
    const { fmt, digits, thousands, missing, pDigits, pStyle } = ctx;
    const rows = [];
    for (const s of stats) {
      const d = s.digits !== undefined ? s.digits : digits;
      let cells = [], label;
      if ("values" in s) {
        cells = s.values.map(String);
        label = s.label;
      } else if ("metric" in s) {
        const m = s.metric;
        label = s.label || STAT_LABELS[m] || m;
        for (const c of cols) {
          const g = glance(c.found.record, { vcov: c.spec.vcov, metrics: "all" });
          if (m === "rmse" && !("rmse" in g)) g.rmse = glance(c.found.record, { metrics: "table" }).rmse;
          const eq = equationFit(c.found.record, c.spec);
          const v = eq && m in eq ? eq[m] : g[m];
          cells.push(v === undefined || v === null ? missing : statValue(v, d, thousands));
        }
      } else if ("vcov" in s) {
        label = s.label || (s.vcov === "type" ? "Std. errors" : "Clusters");
        for (const c of cols) {
          const v = pickVcov(c.found.record, c.spec.vcov);
          if (!v) cells.push(missing);
          else if (s.vcov === "type") cells.push(vcovLabel(v));
          else {
            const n = v.n_clusters && typeof v.n_clusters === "object" ? Object.values(v.n_clusters) : [];
            cells.push(n.map((x) => statValue(x, 0, thousands)).join(" / ") || missing);
          }
        }
      } else if ("fixed_effect" in s) {
        label = s.label || `FE: ${s.fixed_effect}`;
        const yes = fmt.fe_yes !== undefined ? fmt.fe_yes : "Y", no = fmt.fe_no !== undefined ? fmt.fe_no : "N";
        for (const c of cols) cells.push(((c.found.record.specification || {}).fixed_effects || []).includes(s.fixed_effect) ? yes : no);
      } else if ("test" in s) {
        label = s.label || s.test;
        const which = s.value || "statistic";
        for (const c of cols) {
          const t = findTest(c.found.record, s.test, c.spec);
          const v = t ? num(t[which]) : NaN;
          if (Number.isNaN(v)) cells.push(missing);
          else if (which === "p_value") cells.push(pValue(v, s.digits !== undefined ? s.digits : pDigits, pStyle));
          else cells.push(fixed(v, d));
        }
      }
      rows.push({ label, cells, kind: "stat" });
    }

    return rows;
  }

  // ------------------------------------------------------------ rendering

  const LATEX = { "&": "\\&", "%": "\\%", $: "\\$", "#": "\\#", _: "\\_", "{": "\\{", "}": "\\}", "~": "\\textasciitilde{}", "^": "\\textasciicircum{}", "\\": "\\textbackslash{}" };
  const tex = (s) => Array.from(String(s)).map((ch) => LATEX[ch] || ch).join("");
  const escHTML = (s) => String(s).replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;").replace(/"/g, "&quot;").replace(/'/g, "&#x27;");

  function renderMarkdown(t) {
    const esc = (s) => String(s).replace(/\\/g, "\\\\").replace(/\|/g, "\\|").replace(/\*/g, "\\*");
    const lines = [];
    if (t.title) lines.push(`**${esc(t.title)}**`, "");
    const n = t.header.length;
    const head = t.head.length ? t.head.map((h) => h.cells) : [Array(n).fill("")];
    // Markdown has one heading row: the first; the others open the body
    lines.push("| | " + head[0].map(esc).join(" | ") + " |");
    lines.push("|---|" + "---:|".repeat(n));
    for (const cells of head.slice(1)) lines.push("| | " + cells.map(esc).join(" | ") + " |");
    for (const r of t.rows) {
      if (r.kind === "panel") lines.push(`| *${esc(r.label)}* | ` + r.cells.map(() => "").join(" | ") + " |");
      else lines.push(`| ${esc(r.label)} | ` + r.cells.map(esc).join(" | ") + " |");
    }
    if (t.notes.length) lines.push("", ...t.notes.map((n) => `${esc(n)}  `));
    return lines.join("\n").replace(/\s+$/, "") + "\n";
  }

  const latexCells = (r, e) => (r.sparkline ? r.sparkline.marks.map((m) => sparkTikz(m, r.sparkline.color)) : r.cells.map(e));

  // row i's cells with a sparkline beside the estimates: each column's own cell, then its
  // drawing (level with the estimate: marks in the first row, the 0 rule in the others;
  // centred: the first row's picture draws down through the term's rows, the others empty
  // there); rows outside a term's block span both columns
  function latexBeside(t, plan, i, e) {
    const rows = t.rows;
    const own = latexCells(rows[i], e);
    if (plan.start.has(i) || plan.inside.has(i)) {
      const k = plan.start.has(i) ? plan.start.get(i)[0] : plan.inside.get(i);
      const sp = rows[k].sparkline;
      let side;
      if (plan.align === "estimate") side = sp.marks.map((m) => sparkTikz(m, sp.color, 1, !plan.start.has(i)));
      else if (plan.start.has(i)) side = sp.marks.map((m) => sparkTikz(m, sp.color, plan.start.get(i)[1]));
      else side = own.map(() => "");
      return own.map((a, j) => `${a} & ${side[j]}`);
    }
    return own.map((x) => `\\multicolumn{2}{c}{${x}}`);
  }

  // a spanner row as [label, columns spanned] cells left to right; columns outside a group are
  // blank cells of one column
  function spannerCells(h, n) {
    const starts = new Map(h.spans.map((g) => [g.first, g]));
    const out = [];
    for (let j = 0; j < n;) {
      const g = starts.get(j);
      if (g) { out.push([g.label, g.last - g.first + 1]); j = g.last + 1; }
      else { out.push(["", 1]); j++; }
    }
    return out;
  }

  function renderLatex(t, opts) {
    const e = opts && opts.escape === false ? (s) => String(s) : tex;
    const n = t.header.length;
    const plan = besidePlan(t);
    const lines = t.rows.some((r) => r.sparkline) ? [TIKZ_NOTE] : [];
    lines.push("\\begin{table}[htbp]", "\\centering");
    if (t.title) lines.push(`\\caption{${e(t.title)}}`);
    lines.push(`\\begin{tabular}{l${(plan ? "cc" : "c").repeat(n)}}`, "\\toprule");
    const per = plan ? 2 : 1;
    for (const h of t.head) {
      if (h.kind === "spanner") {
        lines.push(" & " + spannerCells(h, n).map(([label, k]) => (label || per > 1 ? `\\multicolumn{${k * per}}{c}{${e(label)}}` : "")).join(" & ") + " \\\\");
        lines.push(h.spans.map((g) => `\\cmidrule(lr){${2 + g.first * per}-${1 + (g.last + 1) * per}}`).join(" "));
        continue;
      }
      lines.push(" & " + h.cells.map((x) => (plan ? `\\multicolumn{2}{c}{${e(x)}}` : e(x))).join(" & ") + " \\\\");
    }
    lines.push("\\midrule");
    let prev = null;
    t.rows.forEach((r, i) => {
      if (plan && plan.skip.has(i)) return;
      const kind = rowKind(t, plan, i);
      if (kind === "panel") {
        if (prev !== null) lines.push("\\midrule");
        lines.push(`\\multicolumn{${t.header.length * (plan ? 2 : 1) + 1}}{l}{\\textit{${e(r.label)}}} \\\\`);
        prev = kind;
        return;
      }
      if (kind === "stat" && (prev !== "stat" || r.rule)) lines.push("\\midrule");
      const label = plan && plan.label.has(i) ? plan.label.get(i) : r.label;
      const cells = plan ? latexBeside(t, plan, i, e) : latexCells(r, e);
      lines.push(`${e(label)} & ` + cells.join(" & ") + " \\\\");
      prev = kind;
    });
    lines.push("\\bottomrule", "\\end{tabular}");
    if (t.notes.length) lines.push("\\par\\smallskip{\\footnotesize " + t.notes.map(e).join(" ") + "}");
    lines.push("\\end{table}");
    return lines.join("\n") + "\n";
  }

  // a table with a sparkline beside the estimates (HTML, Word, LaTeX): each data column gets a
  // second column, and each term's drawing is one cell there spanning its other rows
  function besidePlan(t) {
    const rows = t.rows;
    const isSide = (r) => !!(r.sparkline && r.sparkline.place === "beside");
    if (!rows.some(isSide)) return null;
    const align = rows.find(isSide).sparkline.align || "estimate";
    const plan = { align, start: new Map(), skip: new Set(), inside: new Map(), label: new Map() };
    let i = 0;
    while (i < rows.length) {
      if (rows[i].kind === "stat" || rows[i].kind === "panel") { i++; continue; }
      let j = i + 1;
      while (j < rows.length && rows[j].kind === "uncertainty") j++;
      const side = [], rest = [];
      for (let k = i; k < j; k++) (isSide(rows[k]) ? side : rest).push(k);
      if (side.length && rest.length) {
        plan.start.set(rest[0], [side[0], rest.length, j]);
        plan.skip.add(side[0]);
        rest.slice(1).forEach((k) => plan.inside.set(k, side[0]));
        if (side[0] === i) plan.label.set(rest[0], rows[i].label);
      }
      i = j;
    }
    return plan;
  }
  const rowKind = (t, plan, i) => (plan && plan.label.has(i) ? "estimate" : t.rows[i].kind);
  const SIDE_TD = 'style="position:relative;padding:0;width:80px;min-width:80px"';
  // level with the estimate: the cells keep the rows' vertical padding, so the marks sit on
  // the numbers' line, and the 0 rule fills the whole cell
  const SIDE_TD_ROW = 'style="position:relative;padding-left:0;padding-right:0;width:80px;min-width:80px"';

  function renderHTML(t) {
    const h = escHTML;
    const plan = besidePlan(t);
    const span = plan ? ' colspan="2"' : "";
    const out = ['<table class="estrec-table">'];
    if (t.title) out.push(`<caption>${h(t.title)}</caption>`);
    out.push("<thead>" + t.head.map((r) => `<tr class="head-${r.kind}"><th></th>` + (r.kind === "spanner"
      ? spannerCells(r, t.header.length).map(([label, k]) => `<th colspan="${k * (plan ? 2 : 1)}"` + (label ? ' class="spanner">' : ">") + `${h(label)}</th>`).join("")
      : r.cells.map((x) => `<th${span}>${h(x)}</th>`).join("")) + "</tr>").join("") + "</thead>");
    out.push("<tbody>");
    let prev = null;
    const rows = t.rows;
    rows.forEach((r, i) => {
      if (plan && plan.skip.has(i)) return;
      const kind = rowKind(t, plan, i);
      if (kind === "panel") {
        out.push(`<tr class="panel${prev !== null ? " panel-rule" : ""}"><th colspan="${t.header.length * (plan ? 2 : 1) + 1}" style="text-align:left;font-style:italic">${escHTML(r.label)}</th></tr>`);
        prev = kind;
        return;
      }
      const cls = kind + (kind === "stat" && (prev !== "stat" || r.rule) ? " first-stat" : "") + (r.sparkline ? " spark-row" : "");
      const label = plan && plan.label.has(i) ? plan.label.get(i) : r.label;
      let cells;
      if (plan && plan.align === "estimate" && (plan.start.has(i) || plan.inside.has(i))) {
        const k = plan.start.has(i) ? plan.start.get(i)[0] : plan.inside.get(i);
        const sp = rows[k].sparkline;
        cells = r.cells.map((_, j) => htmlCell(r, j) + `<td class="spark-side" ${SIDE_TD_ROW}>` + sparkRule(sp.marks[j]) +
          (plan.start.has(i) ? sparkSVG(sp.marks[j], sp.color, rows[k].cells[j], undefined, null, "display:block;margin:0 auto;position:relative") : "") + "</td>").join("");
      } else if (plan && plan.start.has(i)) {
        const [k, n, end] = plan.start.get(i);
        const sp = rows[k].sparkline;
        const side = "spark-side" + (end === rows.length ? " to-end" : "");
        cells = r.cells.map((_, j) => htmlCell(r, j) + `<td class="${side}" rowspan="${n}" ${SIDE_TD}>` + sparkSVGTall(sp.marks[j], sp.color, rows[k].cells[j]) + "</td>").join("");
      } else if (plan && !plan.inside.has(i)) {
        cells = r.cells.map((_, j) => htmlCell(r, j).replace("<td", '<td colspan="2"')).join("");
      } else cells = r.cells.map((_, j) => htmlCell(r, j)).join("");
      out.push(`<tr class="${cls}"><th>${h(label)}</th>` + cells + "</tr>");
      prev = kind;
    });
    out.push("</tbody>");
    if (t.notes.length) out.push(`<tfoot><tr><td colspan="${t.header.length * (plan ? 2 : 1) + 1}">` + t.notes.map(h).join("<br>") + "</td></tr></tfoot>");
    out.push("</table>");
    return out.join("\n") + "\n";
  }

  function renderCSV(t) {
    const q = (s) => (/[",\n\r]/.test(s) ? `"${String(s).replace(/"/g, '""')}"` : String(s));
    const lines = t.head.map((h) => ["", ...h.cells].map(q).join(","));
    for (const r of t.rows) lines.push([r.label, ...r.cells].map(q).join(","));
    return lines.join("\n") + "\n";
  }

  function renderText(t) {
    const n = t.header.length;
    const head = t.head.map((h) => ["", ...h.cells]);
    const body = t.rows.map((r) => [r.label, ...r.cells]);
    const plain = head.filter((_, k) => t.head[k].kind !== "spanner");
    const rows = [...plain, ...body, Array(n + 1).fill("")];
    const widths = rows[0].map((_, i) => Math.max(...rows.map((r) => r[i].length)));
    // a group's label fits over its columns (the last one widens if need be)
    for (const h of t.head) for (const g of h.spans || []) {
      let have = 2 * (g.last - g.first);
      for (let i = 1 + g.first; i <= 1 + g.last; i++) have += widths[i];
      widths[1 + g.last] += Math.max(0, g.label.length - have);
    }
    const line = (r) => r.map((c, i) => (i === 0 ? c.padEnd(widths[0]) : c.padStart(widths[i]))).join("  ").replace(/\s+$/, "");
    // each group's label centred over its columns, and a rule under it
    const spanner = (h) => {
      const top = [" ".repeat(widths[0])], under = [" ".repeat(widths[0])];
      let j = 1;
      for (const [label, k] of spannerCells(h, n)) {
        let w = 2 * (k - 1);
        for (let i = j; i < j + k; i++) w += widths[i];
        const pad = Math.max(0, w - label.length);
        top.push(" ".repeat(Math.floor(pad / 2)) + label + " ".repeat(pad - Math.floor(pad / 2)));
        under.push((label ? "-" : " ").repeat(w));
        j += k;
      }
      return [top.join("  ").replace(/\s+$/, ""), under.join("  ").replace(/\s+$/, "")];
    };
    const rule = widths.map((w) => "-".repeat(w)).join("  ");
    const out = [];
    if (t.title) out.push(t.title);
    t.head.forEach((h, k) => out.push(...(h.kind === "spanner" ? spanner(h) : [line(head[k])])));
    out.push(rule);
    let prev = null;
    t.rows.forEach((src, i) => {
      if (src.kind === "panel" && prev !== null) out.push(rule);
      if (src.kind === "stat" && (prev !== "stat" || src.rule)) out.push(rule);
      out.push(line(body[i]));
      prev = src.kind;
    });
    out.push(rule, ...t.notes);
    return out.join("\n") + "\n";
  }

  // Word: inline styles only (Word drops classes and style sheets when pasting), borders as a
  // journal table's three rules, numbers centred, no font family (the document's is kept).
  const WORD_RULE = "solid windowtext";
  const WORD_CELL = "padding:0 5.4pt;border:none;white-space:nowrap";

  // the font size goes on every cell: Word ignores the table's when pasting
  function wordCell(text, { left, top = "", bottom = "", padTop = "", raw = null, attrs = "", styleExtra = "", font = "10" }) {
    let style = WORD_CELL + `;font-size:${font}pt` + (left ? ";text-align:left" : ";text-align:center");
    if (top) style += `;border-top:${top} ${WORD_RULE}`;
    if (bottom) style += `;border-bottom:${bottom} ${WORD_RULE}`;
    if (padTop) style += `;padding-top:${padTop}`;
    return `<td${attrs} style="${style}${styleExtra}">${raw === null ? escHTML(text) : raw}</td>`;
  }

  // A whole HTML document that Word, Google Docs, LibreOffice and Excel paste or open as a
  // formatted table (the viewer's Copy for Word puts it on the clipboard). Options: width
  // (inches; fixes every column and draws the sparklines to fit), font (points, on every
  // cell; rows 1.2 x font), termSpace (0.3 x font above each term; by default only without
  // sparklines). With a sparkline beside the estimates, the rows are of exact height and the
  // drawings images of that height, so a column of them joins.
  // Column widths for a Word table `width` inches wide, in tenths of a point: the label column
  // as wide as its longest label (about 5 pt a character, plus padding), between 36 pt and 40%
  // of the table; the data columns share the rest. Beside the estimates, a data column splits
  // into the numbers (the longest, at least 20 pt) and the drawing (the rest, at least 24 pt).
  function wordWidths(t, plan, width, font) {
    if (font === undefined) font = 10;
    const total = Math.floor(width * 720 + 0.5);
    const n = t.header.length;
    const rows = t.rows;
    const lab = Math.max(0, ...rows.map((r) => r.label.length));
    const label = Math.min(Math.max(Math.floor(font * 5 + 0.5) * lab + 108, 360), Math.floor((total * 2) / 5));
    const col = Math.floor((total - label) / n);
    const out = { total, label: total - col * n, col, below_px: Math.max(Math.floor(((col - 108) * 4) / 30), 1) };
    if (plan) {
      const block = [...plan.start.keys(), ...plan.inside.keys()].map((i) => rows[i]);
      const numc = Math.max(0, ...block.flatMap((r) => r.cells.map((c) => c.length)));
      const num = col >= 440 ? Math.min(Math.max(Math.floor(font * 5.5 + 0.5) * numc + 108, 200), col - 240) : Math.floor(col / 2);
      Object.assign(out, { num, side: col - num, side_px: Math.max(Math.floor(((col - num) * 4) / 30), 1) });
    }
    return out;
  }
  const ptOf = (n) => `${Math.floor(n / 10)}.${n % 10}pt`;
  // pixels as points (x 0.75), exactly
  const pxPt = (px) => { const n = px * 75; return `${Math.floor(n / 100)}.${String(n % 100).padStart(2, "0")}pt`; };

  function renderWord(t, opts) {
    const h = escHTML;
    const plan = besidePlan(t);
    const span = plan ? ' colspan="2"' : "";
    const width = opts && opts.width;
    const font = opts && opts.font ? Number(opts.font) : 10;
    const fs = String(font);
    // the space above each term: by default none when the table has sparklines, so they join
    const termSpace = opts && opts.termSpace !== undefined && opts.termSpace !== null ? !!opts.termSpace : !t.rows.some((r) => r.sparkline);
    const linePx = Math.floor(font * 1.6 + 0.5);
    const padPx = termSpace ? Math.floor(font * 0.4 + 0.5) : 0;
    const W = width ? wordWidths(t, plan, width, font) : null;
    const wd = (n) => (W ? `;width:${ptOf(n)}` : "");
    const spw = W ? W.below_px : SPARK_W;
    const sidew = W && plan ? W.side_px : SPARK_W;
    const out = ["<!doctype html>", '<html><head><meta charset="utf-8">', `<title>${h(t.title || "Estimation table")}</title></head><body>`];
    if (t.title) out.push(`<p style="margin:0 0 6pt 0;font-size:${fs}pt"><b>${h(t.title)}</b></p>`);
    const fixed = W ? `;width:${ptOf(W.total)};table-layout:fixed` : "";
    out.push(`<table style="border-collapse:collapse;border:none;font-size:${fs}pt${fixed}">`);
    const nh = t.head.length;
    t.head.forEach((hr, k) => {
      const top = k === 0 ? "1.5pt" : "";
      const bottom = k === nh - 1 ? ".75pt" : "";
      if (hr.kind === "spanner") {
        const per = plan ? 2 : 1;
        const cells = [wordCell("", { left: true, top, bottom, styleExtra: W ? wd(W.label) : "", font: fs })];
        for (const [label, kk] of spannerCells(hr, t.header.length)) cells.push(wordCell(label, { left: false, top, bottom: label || bottom ? ".75pt" : "", attrs: kk * per > 1 ? ` colspan="${kk * per}"` : "", styleExtra: W ? wd(W.col * kk) : "", font: fs }));
        out.push("<tr>" + cells.join("") + "</tr>");
        return;
      }
      out.push("<tr>" + ["", ...hr.cells].map((x, i) => wordCell(x, { left: i === 0, top, bottom, attrs: i ? span : "", styleExtra: W ? wd(i ? W.col : W.label) : "", font: fs })).join("") + "</tr>");
    });
    const rows = t.rows;
    let prev = null;
    const last = rows.length - 1;
    const shown = rows.map((_, i) => i).filter((i) => !(plan && plan.skip.has(i)));
    const first = shown.length ? shown[0] : 0;
    // the space above a term; sparkline rows stay unpadded so they join
    const pads = (i) => padPx > 0 && rowKind(t, plan, i) === "estimate" && i > first && !rows[i].sparkline;
    const rowPx = (i) => linePx + (pads(i) ? padPx : 0);
    for (const i of shown) {
      const r = rows[i];
      const kind = rowKind(t, plan, i);
      let top = (kind === "stat" && (prev !== "stat" || r.rule)) || (kind === "panel" && prev !== null) ? ".75pt" : "";
      if (i === first && !nh) top = "1.5pt";
      const bottom = i === last ? "1.5pt" : "";
      if (kind === "panel") {
        out.push("<tr>" + wordCell("", { left: true, top, bottom, raw: `<i>${h(r.label)}</i>`, attrs: ` colspan="${t.header.length * (plan ? 2 : 1) + 1}"`, styleExtra: W ? wd(W.total) : "", font: fs }) + "</tr>");
        prev = kind;
        continue;
      }
      const sp = r.sparkline;
      const padTop = pads(i);
      const label = plan && plan.label.has(i) ? plan.label.get(i) : r.label;
      const exact = plan && (plan.start.has(i) || plan.inside.has(i));
      const tr = exact ? `<tr style="height:${pxPt(rowPx(i))};mso-height-rule:exactly">` : "<tr>";
      const cells = [];
      [label, ...r.cells].forEach((x, c) => {
        const raw = sp && c ? sparkImg(sp.marks[c - 1], sp.color, x, undefined, undefined, false, spw) : null;
        const many = plan && c && !plan.start.has(i) && !plan.inside.has(i);
        const cw = W ? wd(c === 0 ? W.label : plan && !many ? W.num : W.col) : "";
        cells.push(wordCell(x, { left: c === 0, top, bottom, padTop: padTop ? pxPt(padPx) : "", raw, attrs: many ? ' colspan="2"' : "", styleExtra: cw, font: fs }));
        if (plan && c && plan.align === "estimate" && (plan.start.has(i) || plan.inside.has(i))) {
          const k = plan.start.has(i) ? plan.start.get(i)[0] : plan.inside.get(i);
          const ssp = rows[k].sparkline;
          const px = rowPx(i);
          cells.push(wordCell("", { left: false, top, bottom, raw: sparkImg(ssp.marks[c - 1], ssp.color, rows[k].cells[c - 1], px, (px - linePx) * 10 + linePx * 5, !plan.start.has(i), sidew), styleExtra: ";padding:0;vertical-align:top" + (W ? wd(W.side) : ""), font: fs }));
        } else if (plan && c && plan.start.has(i)) {
          const [k, n, end] = plan.start.get(i);
          const ssp = rows[k].sparkline;
          let height = 0;
          for (let q = i; q < end; q++) if (!plan.skip.has(q)) height += rowPx(q);
          cells.push(wordCell("", { left: false, top, bottom: end === rows.length ? "1.5pt" : "", raw: sparkImg(ssp.marks[c - 1], ssp.color, rows[k].cells[c - 1], height, undefined, false, sidew), attrs: ` rowspan="${n}"`, styleExtra: ";padding:0;vertical-align:top" + (W ? wd(W.side) : ""), font: fs }));
        }
      });
      out.push(tr + cells.join("") + "</tr>");
      prev = kind;
    }
    out.push("</table>");
    for (const n of t.notes) out.push(`<p style="margin:3pt 0 0 0;font-size:${String(font - 1)}pt">${h(n)}</p>`);
    out.push("</body></html>");
    return out.join("\n") + "\n";
  }

  // ------------------------------------------------------------ .docx
  //
  // A Word file laid out as renderWord's paste, as WordprocessingML; the same bytes as Python's
  // render(t, "docx") (estrec/table.py, _render_docx). Sparklines are DrawingML shapes, one
  // inline group per drawing whose child coordinates are tenths of a pixel (the SVG's
  // integers); line widths in EMU (1 px = 9525). The zip is stored, dated 1980-01-01.

  const DX_NS = 'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main" '
    + 'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships" '
    + 'xmlns:wp="http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing" '
    + 'xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main" '
    + 'xmlns:wps="http://schemas.microsoft.com/office/word/2010/wordprocessingShape" '
    + 'xmlns:wpg="http://schemas.microsoft.com/office/word/2010/wordprocessingGroup" '
    + 'xmlns:mc="http://schemas.openxmlformats.org/markup-compatibility/2006"';
  const DX_XML = '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n';
  // line widths in EMU: 1, 1.3, 0.9, 1.1 and 1.2 px, rounded half up
  const DX_RULE = 9525, DX_LINE = 12383, DX_END = 8573, DX_EST = 10478, DX_RING = 11430;

  const dx = (s) => String(s).replace(/[\x00-\x08\x0b\x0c\x0e-\x1f]/g, "")
    .replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;").replace(/"/g, "&quot;");
  const dxLn = (w, color, cap) => color === null ? "<a:ln><a:noFill/></a:ln>"
    : `<a:ln w="${w}"` + (cap ? ' cap="rnd"' : "") + `><a:solidFill><a:srgbClr val="${color}"/></a:solidFill></a:ln>`;
  const dxFill = (color, alpha) => color === null ? "<a:noFill/>"
    : `<a:solidFill><a:srgbClr val="${color}">${alpha ? `<a:alpha val="${alpha}"/>` : ""}</a:srgbClr></a:solidFill>`;
  // one mark as a shape covering the whole drawing (w x h, its child coordinates), the mark a
  // path in those coordinates: every mark shares one frame, so Word can't place one a fraction
  // of a pixel off another (it did with a shape per mark, 2026-11-17, Mac Word)
  function dxShape(n, w, h, path, fill, ln, filled) {
    return `<wps:wsp><wps:cNvPr id="${n}" name="Shape ${n}"/><wps:cNvSpPr/><wps:spPr>`
      + `<a:xfrm><a:off x="0" y="0"/><a:ext cx="${w}" cy="${h}"/></a:xfrm>`
      + '<a:custGeom><a:avLst/><a:gdLst/><a:ahLst/><a:cxnLst/><a:rect l="0" t="0" r="r" b="b"/>'
      + `<a:pathLst><a:path w="${w}" h="${h}"` + (filled === false ? ' fill="none"' : "") + `>${path}</a:path></a:pathLst>`
      + `</a:custGeom>${fill}${ln}</wps:spPr><wps:bodyPr/></wps:wsp>`;
  }
  const dxPt = (x, y) => `<a:pt x="${x}" y="${y}"/>`;
  const dxSegment = (x1, y1, x2, y2) => `<a:moveTo>${dxPt(x1, y1)}</a:moveTo><a:lnTo>${dxPt(x2, y2)}</a:lnTo>`;
  // a circle of radius r about (x, y): a full arc from its rightmost point
  const dxCircle = (x, y, r) => `<a:moveTo>${dxPt(x + r, y)}</a:moveTo><a:arcTo wR="${r}" hR="${r}" stAng="0" swAng="21600000"/><a:close/>`;

  // a sparkline as an inline group of shapes (a run), drawn as sparkSVG / sparkRule draw it;
  // ids = [the document's last drawing id]
  function dxSpark(ids, m, color, label, height, mid, ruleOnly, width) {
    if (!m) return "";
    const H = height === undefined ? SPARK_H : height;
    const Wd = width === undefined ? SPARK_W : width;
    let rule = !!ruleOnly;
    if (!("estimate" in m) && !m.reference) rule = true;
    const nid = () => ++ids[0];
    const frame = nid();
    const ww = Wd * 10, hh = H * 10;
    const y = mid === undefined || mid === null ? H * 5 : mid;
    const c = color.slice(1).toUpperCase(), d = sparkDark(color).slice(1).toUpperCase();
    const x0 = sparkX0(m, Wd);
    const shape = (path, fill, ln, filled) => dxShape(nid(), ww, hh, path, fill, ln, filled);
    const dot = (x, r, fill, w, line) => shape(dxCircle(x, y, r), dxFill(fill), dxLn(w, line));
    const shapes = [shape(dxSegment(x0, 0, x0, hh), dxFill(null), dxLn(DX_RULE, "555555"), false)];
    if (!rule && "estimate" in m) {
      const [, xl, xe, xh] = sparkXs(m, Wd);
      if (xh > xl) {
        const band = `<a:moveTo>${dxPt(xl, y)}</a:moveTo>`
          + `<a:quadBezTo>${dxPt(xe, y - 60)}${dxPt(xh, y)}</a:quadBezTo>`
          + `<a:quadBezTo>${dxPt(xe, y + 60)}${dxPt(xl, y)}</a:quadBezTo><a:close/>`;
        shapes.push(shape(band, dxFill(c, 22000), dxLn(0, null)));
      }
      shapes.push(shape(dxSegment(xl, y, xh, y), dxFill(null), dxLn(DX_LINE, c, true), false));
      shapes.push(dot(xl, 19, c, DX_END, "FFFFFF"));
      shapes.push(dot(xh, 19, c, DX_END, "FFFFFF"));
      shapes.push(dot(xe, 29, d, DX_EST, "FFFFFF"));
    } else if (!rule) {
      shapes.push(dot(x0, 26, "FFFFFF", DX_RING, d));
    }
    const ex = Wd * 9525, ey = H * 9525;
    const descr = rule ? "" : dx(sparkLabel(m, label));
    return '<w:r><mc:AlternateContent><mc:Choice Requires="wpg"><w:drawing>'
      + `<wp:inline distT="0" distB="0" distL="0" distR="0"><wp:extent cx="${ex}" cy="${ey}"/>`
      + '<wp:effectExtent l="0" t="0" r="0" b="0"/>'
      + `<wp:docPr id="${frame}" name="Sparkline ${frame}" descr="${descr}"/><wp:cNvGraphicFramePr/>`
      + '<a:graphic><a:graphicData uri="http://schemas.microsoft.com/office/word/2010/wordprocessingGroup">'
      + "<wpg:wgp><wpg:cNvGrpSpPr/><wpg:grpSpPr>"
      + `<a:xfrm><a:off x="0" y="0"/><a:ext cx="${ex}" cy="${ey}"/>`
      + `<a:chOff x="0" y="0"/><a:chExt cx="${ww}" cy="${hh}"/></a:xfrm></wpg:grpSpPr>`
      + shapes.join("")
      + "</wpg:wgp></a:graphicData></a:graphic></wp:inline></w:drawing></mc:Choice>"
      + "<mc:Fallback/></mc:AlternateContent></w:r>";
  }

  function dxP(runs, sz, align, before, after, bold) {
    const b = bold ? "<w:b/>" : "";
    const rpr = `<w:rPr>${b}<w:sz w:val="${sz}"/><w:szCs w:val="${sz}"/></w:rPr>`;
    return `<w:p><w:pPr><w:spacing w:before="${before || 0}" w:after="${after || 0}"/><w:jc w:val="${align || "left"}"/>${rpr}</w:pPr>` + runs + "</w:p>";
  }
  function dxRun(text, sz, bold, italic) {
    if (!text) return "";
    const b = (bold ? "<w:b/>" : "") + (italic ? "<w:i/>" : "");
    return `<w:r><w:rPr>${b}<w:sz w:val="${sz}"/><w:szCs w:val="${sz}"/></w:rPr><w:t xml:space="preserve">${dx(text)}</w:t></w:r>`;
  }
  // a cell: width in twips (null: auto), borders top / bottom in eighths of a point, mar
  // [top, left, right] margins in twips instead of the table's
  function dxTc(body, { width, span = 1, vmerge = "", top = 0, bottom = 0, mar = null, valign = "center" }) {
    let pr = width !== null ? `<w:tcW w:w="${width}" w:type="dxa"/>` : '<w:tcW w:w="0" w:type="auto"/>';
    if (span > 1) pr += `<w:gridSpan w:val="${span}"/>`;
    if (vmerge) pr += vmerge === "restart" ? '<w:vMerge w:val="restart"/>' : "<w:vMerge/>";
    if (top || bottom) {
      pr += "<w:tcBorders>";
      if (top) pr += `<w:top w:val="single" w:sz="${top}" w:space="0" w:color="auto"/>`;
      if (bottom) pr += `<w:bottom w:val="single" w:sz="${bottom}" w:space="0" w:color="auto"/>`;
      pr += "</w:tcBorders>";
    }
    pr += "<w:noWrap/>";
    if (mar) pr += `<w:tcMar><w:top w:w="${mar[0]}" w:type="dxa"/><w:left w:w="${mar[1]}" w:type="dxa"/><w:right w:w="${mar[2]}" w:type="dxa"/></w:tcMar>`;
    pr += `<w:vAlign w:val="${valign}"/>`;
    return `<w:tc><w:tcPr>${pr}</w:tcPr>${body}</w:tc>`;
  }
  const dxRuleW = (pt) => ({ "1.5pt": 12, ".75pt": 6, "": 0 })[pt];

  function docxDocument(t, opts) {
    const plan = besidePlan(t);
    const width = opts && opts.width;
    const font = opts && opts.font ? Number(opts.font) : 10;
    const sz = Math.floor(font * 2 + 0.5);
    const linePx = Math.floor(font * 1.6 + 0.5);
    const termSpace = opts && opts.termSpace !== undefined && opts.termSpace !== null ? !!opts.termSpace : !t.rows.some((r) => r.sparkline);
    const padPx = termSpace ? Math.floor(font * 0.4 + 0.5) : 0;
    const W = width ? wordWidths(t, plan, width, font) : null;
    const spw = W ? W.below_px : SPARK_W;
    const sidew = W && plan ? W.side_px : SPARK_W;
    const rows = t.rows;
    const n = t.header.length;
    let grid = [];
    if (W) {
      grid = [W.label];
      for (let j = 0; j < n; j++) grid.push(...(plan ? [W.num, W.side] : [W.col]));
    } else { // a guide for the autofit table: about 5 pt a character, the drawings' width
      const lab = Math.max(0, ...rows.map((r) => r.label.length));
      const numc = Math.max(0, ...[...rows, ...t.head].flatMap((r) => r.cells.map((c) => c.length)));
      let num = Math.max(Math.floor(font * 5.5 + 0.5) * numc + 108, 200);
      if (rows.some((r) => r.sparkline && r.sparkline.place !== "beside")) num = Math.max(num, Math.floor(SPARK_W * 15 / 2) + 108);
      grid = [Math.max(Math.floor(font * 5 + 0.5) * lab + 108, 360)];
      for (let j = 0; j < n; j++) grid.push(...(plan ? [num, Math.floor(SPARK_W * 15 / 2)] : [num]));
    }
    grid = grid.map((g) => g * 2); // tenths of a point -> twips
    const tw = (k, span) => { if (!W) return null; let s = 0; for (let q = k; q < k + (span || 1); q++) s += grid[q]; return s; };
    const ids = [0];
    const body = [];
    if (t.title) body.push(dxP(dxRun(t.title, sz, true), sz, "left", 0, 120, true));
    const total = grid.reduce((a, b) => a + b, 0);
    const tblw = W ? `<w:tblW w:w="${total}" w:type="dxa"/>` : '<w:tblW w:w="0" w:type="auto"/>';
    const layout = W ? '<w:tblLayout w:type="fixed"/>' : "";
    const out = [`<w:tbl><w:tblPr>${tblw}${layout}`
      + '<w:tblCellMar><w:top w:w="0" w:type="dxa"/><w:left w:w="108" w:type="dxa"/>'
      + '<w:bottom w:w="0" w:type="dxa"/><w:right w:w="108" w:type="dxa"/></w:tblCellMar>'
      + '<w:tblLook w:val="0000" w:firstRow="0" w:lastRow="0" w:firstColumn="0" w:lastColumn="0" w:noHBand="1" w:noVBand="1"/>'
      + "</w:tblPr><w:tblGrid>" + grid.map((g) => `<w:gridCol w:w="${g}"/>`).join("") + "</w:tblGrid>"];
    const per = plan ? 2 : 1;
    const nh = t.head.length;
    t.head.forEach((hr, k) => {
      const top = k === 0 ? 12 : 0;
      const bottom = k === nh - 1 ? 6 : 0;
      const cells = [dxTc(dxP("", sz), { width: tw(0), top, bottom })];
      if (hr.kind === "spanner") {
        let col = 1;
        for (const [label, kk] of spannerCells(hr, n)) {
          cells.push(dxTc(dxP(dxRun(label, sz), sz, "center"), { width: tw(col, kk * per), span: kk * per, top, bottom: label || bottom ? 6 : 0 }));
          col += kk * per;
        }
        out.push("<w:tr><w:trPr><w:cantSplit/><w:tblHeader/></w:trPr>" + cells.join("") + "</w:tr>");
        return;
      }
      hr.cells.forEach((x, j) => cells.push(dxTc(dxP(dxRun(x, sz), sz, "center"), { width: tw(1 + per * j, per), span: per, top, bottom })));
      out.push("<w:tr><w:trPr><w:cantSplit/><w:tblHeader/></w:trPr>" + cells.join("") + "</w:tr>");
    });
    let prev = null;
    const last = rows.length - 1;
    const shown = rows.map((_, i) => i).filter((i) => !(plan && plan.skip.has(i)));
    const first = shown.length ? shown[0] : 0;
    const pads = (i) => padPx > 0 && rowKind(t, plan, i) === "estimate" && i > first && !rows[i].sparkline;
    const rowPx = (i) => linePx + (pads(i) ? padPx : 0);
    for (const i of shown) {
      const r = rows[i];
      const kind = rowKind(t, plan, i);
      let top = (kind === "stat" && (prev !== "stat" || r.rule)) || (kind === "panel" && prev !== null) ? ".75pt" : "";
      if (i === first && !nh) top = "1.5pt";
      const bottom = i === last ? "1.5pt" : "";
      const bt = dxRuleW(top), bb = dxRuleW(bottom);
      if (kind === "panel") {
        out.push("<w:tr><w:trPr><w:cantSplit/></w:trPr>" + dxTc(dxP(dxRun(r.label, sz, false, true), sz), { width: tw(0, grid.length), span: grid.length, top: bt, bottom: bb }) + "</w:tr>");
        prev = kind;
        continue;
      }
      const sp = r.sparkline;
      const mar = pads(i) ? [padPx * 15, 108, 108] : null;
      const label = plan && plan.label.has(i) ? plan.label.get(i) : r.label;
      const exact = plan && (plan.start.has(i) || plan.inside.has(i));
      const trpr = "<w:cantSplit/>" + (exact ? `<w:trHeight w:val="${rowPx(i) * 15}" w:hRule="exact"/>` : "");
      const cells = [dxTc(dxP(dxRun(label, sz), sz), { width: tw(0), top: bt, bottom: bb, mar })];
      r.cells.forEach((x, c) => {
        const col = 1 + per * c;
        const many = plan && !plan.start.has(i) && !plan.inside.has(i);
        const para = sp ? dxP(dxSpark(ids, sp.marks[c], sp.color, x, undefined, undefined, false, spw), 2, "center") : dxP(dxRun(x, sz), sz, "center");
        const span = many ? 2 : 1;
        cells.push(dxTc(para, { width: tw(col, span), span, top: bt, bottom: bb, mar }));
        if (plan && plan.align === "estimate" && (plan.start.has(i) || plan.inside.has(i))) {
          const k = plan.start.has(i) ? plan.start.get(i)[0] : plan.inside.get(i);
          const ssp = rows[k].sparkline;
          const px = rowPx(i);
          const drawing = dxSpark(ids, ssp.marks[c], ssp.color, rows[k].cells[c], px, (px - linePx) * 10 + linePx * 5, !plan.start.has(i), sidew);
          cells.push(dxTc(dxP(drawing, 2, "center"), { width: tw(col + 1), top: bt, bottom: bb, mar: [0, 0, 0], valign: "top" }));
        } else if (plan && plan.start.has(i)) {
          const [k, , end] = plan.start.get(i);
          const ssp = rows[k].sparkline;
          let height = 0;
          for (let q = i; q < end; q++) if (!plan.skip.has(q)) height += rowPx(q);
          const drawing = dxSpark(ids, ssp.marks[c], ssp.color, rows[k].cells[c], height, undefined, false, sidew);
          cells.push(dxTc(dxP(drawing, 2, "center"), { width: tw(col + 1), vmerge: "restart", top: bt, bottom: bb, mar: [0, 0, 0], valign: "top" }));
        } else if (plan && plan.align === "middle" && plan.inside.has(i)) {
          cells.push(dxTc(dxP("", 2), { width: tw(col + 1), vmerge: "continue", top: bt, bottom: bb, mar: [0, 0, 0] }));
        }
      });
      out.push(`<w:tr><w:trPr>${trpr}</w:trPr>` + cells.join("") + "</w:tr>");
      prev = kind;
    }
    out.push("</w:tbl>");
    body.push(out.join(""));
    const nsz = Math.floor((font - 1) * 2 + 0.5);
    for (const note of t.notes) body.push(dxP(dxRun(note, nsz), nsz, "left", 60));
    if (!t.notes.length) body.push(dxP("", sz)); // Word wants a paragraph between a table and the section's end
    const page = Math.max(12240, total + 2880);
    return DX_XML + `<w:document ${DX_NS}><w:body>` + body.join("")
      + `<w:sectPr><w:pgSz w:w="${page}" w:h="15840"/>`
      + '<w:pgMar w:top="1440" w:right="1440" w:bottom="1440" w:left="1440" w:header="720" w:footer="720" w:gutter="0"/>'
      + "</w:sectPr></w:body></w:document>";
  }

  const docxStyles = (sz) => DX_XML
    + '<w:styles xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
    + `<w:docDefaults><w:rPrDefault><w:rPr><w:sz w:val="${sz}"/><w:szCs w:val="${sz}"/></w:rPr></w:rPrDefault>`
    + '<w:pPrDefault><w:pPr><w:spacing w:after="0" w:line="240" w:lineRule="auto"/></w:pPr></w:pPrDefault></w:docDefaults>'
    + '<w:style w:type="paragraph" w:default="1" w:styleId="Normal"><w:name w:val="Normal"/><w:qFormat/></w:style>'
    + '<w:style w:type="table" w:default="1" w:styleId="TableNormal"><w:name w:val="Normal Table"/>'
    + '<w:uiPriority w:val="99"/><w:semiHidden/><w:unhideWhenUsed/><w:tblPr>'
    + '<w:tblInd w:w="0" w:type="dxa"/><w:tblCellMar><w:top w:w="0" w:type="dxa"/><w:left w:w="108" w:type="dxa"/>'
    + '<w:bottom w:w="0" w:type="dxa"/><w:right w:w="108" w:type="dxa"/></w:tblCellMar></w:tblPr></w:style>'
    + "</w:styles>";

  const DOCX_STATIC = [
    ["[Content_Types].xml", DX_XML
      + '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
      + '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
      + '<Default Extension="xml" ContentType="application/xml"/>'
      + '<Override PartName="/word/document.xml" '
      + 'ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/>'
      + '<Override PartName="/word/styles.xml" '
      + 'ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.styles+xml"/>'
      + "</Types>"],
    ["_rels/.rels", DX_XML
      + '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
      + '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" '
      + 'Target="word/document.xml"/></Relationships>'],
    ["word/_rels/document.xml.rels", DX_XML
      + '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
      + '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/styles" '
      + 'Target="styles.xml"/></Relationships>'],
  ];

  let CRC_TABLE = null;
  function crc32(bytes) {
    if (!CRC_TABLE) {
      CRC_TABLE = new Uint32Array(256);
      for (let n = 0; n < 256; n++) {
        let c = n;
        for (let k = 0; k < 8; k++) c = c & 1 ? 0xedb88320 ^ (c >>> 1) : c >>> 1;
        CRC_TABLE[n] = c >>> 0;
      }
    }
    let c = 0xffffffff;
    for (let i = 0; i < bytes.length; i++) c = CRC_TABLE[(c ^ bytes[i]) & 0xff] ^ (c >>> 8);
    return (c ^ 0xffffffff) >>> 0;
  }

  // a zip of [name, bytes] stored uncompressed, dated 1980-01-01, as Python's _zip_stored
  function zipStored(files) {
    const enc = new TextEncoder();
    const parts = [], central = [];
    let off = 0, clen = 0;
    for (const [name, data] of files) {
      const nb = enc.encode(name);
      const crc = crc32(data);
      const loc = new DataView(new ArrayBuffer(30));
      [[0, 0x04034b50, 4], [4, 20, 2], [6, 0, 2], [8, 0, 2], [10, 0, 2], [12, 0x21, 2], [14, crc, 4], [18, data.length, 4], [22, data.length, 4], [26, nb.length, 2], [28, 0, 2]]
        .forEach(([p, v, s]) => (s === 4 ? loc.setUint32(p, v, true) : loc.setUint16(p, v, true)));
      const cen = new DataView(new ArrayBuffer(46));
      [[0, 0x02014b50, 4], [4, 20, 2], [6, 20, 2], [8, 0, 2], [10, 0, 2], [12, 0, 2], [14, 0x21, 2], [16, crc, 4], [20, data.length, 4], [24, data.length, 4], [28, nb.length, 2], [30, 0, 2], [32, 0, 2], [34, 0, 2], [36, 0, 2], [38, 0, 4], [42, off, 4]]
        .forEach(([p, v, s]) => (s === 4 ? cen.setUint32(p, v, true) : cen.setUint16(p, v, true)));
      parts.push(new Uint8Array(loc.buffer), nb, data);
      central.push(new Uint8Array(cen.buffer), nb);
      off += 30 + nb.length + data.length;
      clen += 46 + nb.length;
    }
    const end = new DataView(new ArrayBuffer(22));
    [[0, 0x06054b50, 4], [4, 0, 2], [6, 0, 2], [8, files.length, 2], [10, files.length, 2], [12, clen, 4], [16, off, 4], [20, 0, 2]]
      .forEach(([p, v, s]) => (s === 4 ? end.setUint32(p, v, true) : end.setUint16(p, v, true)));
    const all = [...parts, ...central, new Uint8Array(end.buffer)];
    const out = new Uint8Array(all.reduce((a, b) => a + b.length, 0));
    let p = 0;
    for (const b of all) { out.set(b, p); p += b.length; }
    return out;
  }

  // A Word file (Uint8Array) of the table as renderWord lays it out, with the same options;
  // sparklines are Word drawing shapes
  function renderDocx(t, opts) {
    const font = opts && opts.font ? Number(opts.font) : 10;
    const sz = Math.floor(font * 2 + 0.5);
    const enc = new TextEncoder();
    const parts = [...DOCX_STATIC, ["word/document.xml", docxDocument(t, opts)], ["word/styles.xml", docxStyles(sz)]];
    return zipStored(parts.map(([name, text]) => [name, enc.encode(text)]));
  }

  const RENDERERS = { text: renderText, markdown: renderMarkdown, latex: renderLatex, html: renderHTML, csv: renderCSV, word: renderWord, docx: renderDocx };

  function render(t, format, opts) {
    const f = RENDERERS[format || "text"];
    if (!f) throw new Error("format is one of " + Object.keys(RENDERERS).join(", "));
    return f(t, opts);
  }

  // ------------------------------------------------------------ redaction

  const CORE = ["meta", "specification", "metrics", "parameters", "structures"];

  // A copy of a record without the fields at `paths` (DEFAULT_IDENTIFYING syntax: dotted, with
  // [*] for every list item), plus a history entry naming them, as the Python reference's
  // redact() does. Paths in the sections the core digest covers are left alone.
  function redactRecord(rec, paths, by) {
    const out = JSON.parse(JSON.stringify(rec));
    const changed = [];
    for (const pattern of paths) {
      const parts = pattern.replace(/\[\*\]/g, ".[*]").split(".").filter(Boolean);
      if (!parts.length || CORE.includes(parts[0])) continue;
      const walk = (node, i, prefix) => {
        if (node === null || typeof node !== "object") return;
        const part = parts[i];
        if (part === "[*]") {
          if (!Array.isArray(node)) return;
          node.forEach((x, k) => walk(x, i + 1, `${prefix}[${k}]`));
          return;
        }
        if (Array.isArray(node) || !(part in node)) return;
        const path = prefix ? `${prefix}.${part}` : part;
        if (i === parts.length - 1) { delete node[part]; changed.push(path); }
        else walk(node[part], i + 1, path);
      };
      walk(out, 0, "");
    }
    if (changed.length) {
      out.history = out.history || [];
      out.history.push({ when: new Date().toISOString().replace(/\.\d+Z$/, "Z"), by: by || { name: "estrec viewer", version: "0.1" }, action: "redacted", method: "removed", fields: changed.sort() });
    }
    return { record: out, removed: changed };
  }

  // ------------------------------------------------------------ the web page

  // The spec to publish: estrec.org rebuilds the table from the spec and the bare records,
  // without the collections they came from, so a column labelled by its collection member
  // (member.label) gets that label written into its `header`, and the published table's
  // headings match the viewer's.
  function publishSpec(spec, idx) {
    const out = JSON.parse(JSON.stringify(spec));
    for (const c of out.columns || []) {
      if (!c || c.header !== undefined) continue;
      const f = lookup(idx, c);
      const label = f && (f.member || {}).label;
      if (label) c.header = String(label);
    }
    return out;
  }

  // The spec as the viewer exports it (Table spec): `sources` lists the files the columns'
  // records came from (items: {record, member, source, file}, file a name relative to the
  // spec), each column names its source, and with opts.pin each column carries its record's
  // sha256. Opened again next to those files, it builds the same table (tests/test_viewer.py).
  async function exportSpec(spec, items, opts) {
    const s = JSON.parse(JSON.stringify(spec));
    // every column: the top level's and each panel's own
    const all = [...s.columns, ...(s.panels || []).flatMap((p) => (p && Array.isArray(p.columns) ? p.columns : []))];
    if (opts && opts.pin) {
      const idx = indexRecords(items.map((it) => ({ record: it.record, member: it.member, source: it.source })));
      for (const c of all) {
        const f = lookup(idx, c);
        if (f) c.sha256 = await recordSha256(f.record);
      }
    }
    const files = [];
    for (const c of all) {
      const it = items.find((x) => (x.record.meta || {}).id === c.record && (!c.source || x.source === c.source));
      if (it) { if (!files.includes(it.file)) files.push(it.file); c.source = it.source; }
    }
    if (files.length) s.sources = files.map((f) => ({ id: f.replace(/\.(estrec-collection|estrec)?\.json$/, ""), path: f }));
    else delete s.sources;
    if (s.sources) for (const c of all) if (c.source && !s.sources.some((x) => x.id === c.source)) delete c.source;
    return s;
  }

  // A self-contained HTML page: the table, and the records behind its columns. Hovering a
  // column heading summarizes its record; clicking it opens the full record.
  function renderWebPage(t, records, opts) {
    opts = opts || {};
    const byId = new Map(records.map((r) => [((r || {}).meta || {}).id, r]));
    const used = [...new Set(t.column_records || [])].map((id) => byId.get(id)).filter(Boolean);
    const json = JSON.stringify({ columns: t.column_records || [], records: used }).replace(/</g, "\\u003c");
    // the first heading row with a cell per column (not the column groups) opens the records
    const table = renderHTML(t).replace(/(<tr class="head-(?:number|response|label|row)">)<th><\/th>(.*?)<\/tr>/, (_, tr, ths) => {
      let i = 0;
      return tr + "<th></th>" + ths.replace(/<th( colspan="2")?>(.*?)<\/th>/g, (__, sp, h) => `<th${sp || ""}><button type="button" class="col" data-col="${i++}" aria-haspopup="dialog">${h}</button></th>`) + "</tr>";
    });
    const title = escHTML(t.title || "Estimation table");
    return `<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>${title}</title>
<meta name="generator" content="estrec viewer (estrec-table/0.1)">
<style>
:root { --bg: #ffffff; --ink: #18212b; --muted: #5a6573; --line: #d6dce3; --accent: #2b5f8e; --soft: #eef3f8; }
@media (prefers-color-scheme: dark) { :root { --bg: #14191f; --ink: #e3e8ee; --muted: #97a3b2; --line: #2c3541; --accent: #84b3df; --soft: #1d2732; color-scheme: dark; } }
body { margin: 0; background: var(--bg); color: var(--ink); font: 15px/1.45 Georgia, "Times New Roman", serif; padding: 24px max(16px, env(safe-area-inset-left, 0px)); }
.wrap { overflow-x: auto; }
table.estrec-table { border-collapse: collapse; font-variant-numeric: tabular-nums lining-nums; margin: 0 auto; }
table.estrec-table caption { caption-side: top; text-align: left; font-weight: 600; padding-bottom: 10px; }
table.estrec-table thead th { padding: 2px 14px; font-weight: 400; }
table.estrec-table thead tr:first-child th { border-top: 1.5px solid var(--ink); padding-top: 5px; }
table.estrec-table thead tr:last-child th { border-bottom: 0.75px solid var(--ink); padding-bottom: 5px; }
table.estrec-table th, table.estrec-table td { padding: 1px 14px; white-space: nowrap; }
table.estrec-table tbody th { text-align: left; font-weight: 400; }
table.estrec-table td { text-align: center; }
table.estrec-table tr.uncertainty td { color: var(--muted); }
table.estrec-table tbody tr.spark-row th, table.estrec-table tbody tr.spark-row td { padding-top: 0 !important; padding-bottom: 0 !important; line-height: 16px; }
table.estrec-table td.spark svg { display: block; margin: 0 auto; }
table.estrec-table td.spark-side.to-end { border-bottom: 1.5px solid var(--ink); }
table.estrec-table tbody tr.estimate:not(:first-child) th, table.estrec-table tbody tr.estimate:not(:first-child) td { padding-top: 6px; }
table.estrec-table tr.first-stat th, table.estrec-table tr.first-stat td { border-top: 0.75px solid var(--ink); padding-top: 5px; }
table.estrec-table tr.panel th { font-weight: normal; padding-top: 6px; }
table.estrec-table tr.panel-rule th { border-top: 0.75px solid var(--ink); }
table.estrec-table th.spanner { background: linear-gradient(var(--ink), var(--ink)) center bottom / calc(100% - 10px) 0.75px no-repeat; }
table.estrec-table tbody tr:last-child th, table.estrec-table tbody tr:last-child td { border-bottom: 1.5px solid var(--ink); padding-bottom: 5px; }
table.estrec-table tfoot td { font-size: 13px; color: var(--muted); padding-top: 8px; white-space: normal; text-align: left; }
button.col { font: inherit; color: inherit; background: none; border: 0; padding: 0; cursor: pointer; border-bottom: 1px dotted var(--muted); }
button.col:hover, button.col:focus-visible { color: var(--accent); border-bottom-color: var(--accent); outline: none; }
td.hl, th.hl { background: var(--soft); }
.tip { position: absolute; z-index: 5; max-width: 320px; background: var(--bg); color: var(--ink); border: 1px solid var(--line); border-radius: 6px; padding: 8px 10px; font: 12.5px/1.45 system-ui, sans-serif; box-shadow: 0 4px 16px rgba(0,0,0,.12); pointer-events: none; }
.tip b { font-weight: 600; }
.hint { text-align: center; color: var(--muted); font: 12px system-ui, sans-serif; margin-top: 10px; }
dialog { border: 1px solid var(--line); border-radius: 8px; background: var(--bg); color: var(--ink); max-width: min(860px, calc(100vw - 32px)); width: 100%; padding: 0; font: 14px/1.45 system-ui, sans-serif; }
dialog::backdrop { background: rgba(0,0,0,.35); }
.dhead { display: flex; justify-content: space-between; gap: 12px; align-items: baseline; padding: 14px 16px; border-bottom: 1px solid var(--line); }
.dhead h2 { margin: 0; font-size: 17px; }
.dbody { padding: 14px 16px; display: grid; gap: 14px; max-height: 75vh; overflow: auto; }
.dbody h3 { margin: 0; font-size: 11px; letter-spacing: .08em; text-transform: uppercase; color: var(--muted); }
.kv { display: grid; grid-template-columns: max-content 1fr; gap: 3px 14px; }
.kv dt { color: var(--muted); } .kv dd { margin: 0; overflow-wrap: anywhere; }
.grid { border-collapse: collapse; width: 100%; font-variant-numeric: tabular-nums; font-size: 13px; }
.grid th, .grid td { padding: 3px 8px; border-bottom: 1px solid var(--line); text-align: right; white-space: nowrap; }
.grid th:first-child, .grid td:first-child { text-align: left; }
.grid thead th { color: var(--muted); font-weight: 500; }
.scroll { overflow-x: auto; }
pre { font: 12px/1.45 ui-monospace, Menlo, monospace; background: var(--soft); padding: 10px; border-radius: 6px; overflow: auto; max-height: 360px; }
.btn { font: inherit; border: 1px solid var(--line); background: var(--bg); color: var(--ink); border-radius: 6px; padding: 4px 10px; cursor: pointer; text-decoration: none; }
code { font: 12.5px ui-monospace, Menlo, monospace; }
</style>
</head>
<body>
<div class="wrap">
${table}</div>
<p class="hint">Hover over a column heading for its estimation; click it for the full record.</p>
<dialog id="rec"><div class="dhead"><h2 id="rec-title"></h2><form method="dialog"><button class="btn">Close</button></form></div><div class="dbody" id="rec-body"></div></dialog>
<script type="application/json" id="estrec-records">${json}</script>
<script>
(function () {
  "use strict";
  var data = JSON.parse(document.getElementById("estrec-records").textContent);
  var recs = {}; data.records.forEach(function (r) { recs[r.meta.id] = r; });
  function num(v) { if (v && typeof v === "object") v = v.value; if (typeof v === "number") return v; if (v === "Inf") return Infinity; if (v === "-Inf") return -Infinity; return NaN; }
  function fmt(x) { if (typeof x !== "number") return x == null ? "" : String(x); if (isNaN(x)) return ""; if (!isFinite(x)) return x > 0 ? "Inf" : "-Inf"; if (Number.isInteger(x) && Math.abs(x) < 1e15) return x.toLocaleString("en-US"); var a = Math.abs(x); return a !== 0 && (a < 1e-4 || a >= 1e7) ? x.toExponential(3) : String(Number(x.toPrecision(4))); }
  function esc(s) { return String(s).replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;").replace(/"/g, "&quot;"); }
  function vcovs(r) { var v = (r.structures || {}).vcov; return v == null ? [] : Array.isArray(v) ? v : [v]; }
  function vlabel(v) { var cl = v.cluster || []; if (typeof cl === "string") cl = [cl]; return cl.length ? "clustered by " + cl.join(" & ") : (v.type || "?"); }
  function sw(r) { var s = (r.provenance || {}).software || []; if (!Array.isArray(s)) s = [s]; return s.filter(function (x) { return x.role === "estimator" || x.role === "language"; }).map(function (x) { return x.name + (x.version ? " " + x.version : ""); }).join(", "); }
  function formula(r) { var f = (r.specification || {}).formula; return f ? (typeof f === "string" ? f : f.text) : ""; }
  function summary(r) {
    var m = r.meta || {}, e = m.estimator || {}, d = vcovs(r).filter(function (v) { return v.default; })[0];
    var rows = [["", [e.family, e.method].filter(Boolean).join(" / ") + ((m.responses || []).length ? " of " + m.responses.join(", ") : "")],
      ["N", fmt(num((r.metrics || {}).nobs))], ["Std. errors", d ? vlabel(d) : ""],
      ["Fixed effects", ((r.specification || {}).fixed_effects || []).join(", ")], ["Software", sw(r)]];
    return "<b>" + esc(m.title || formula(r) || "Record") + "</b>" + rows.filter(function (x) { return x[1]; }).map(function (x) { return "<br>" + (x[0] ? esc(x[0]) + ": " : "") + esc(x[1]); }).join("");
  }
  function table(head, rows) { return '<div class="scroll"><table class="grid"><thead><tr>' + head.map(function (h) { return "<th>" + esc(h) + "</th>"; }).join("") + "</tr></thead><tbody>" + rows.map(function (r) { return "<tr>" + r.map(function (c) { return "<td>" + esc(c) + "</td>"; }).join("") + "</tr>"; }).join("") + "</tbody></table></div>"; }
  function detail(r) {
    var m = r.meta || {}, s = r.specification || {}, h = [];
    var kv = [["Estimator", [((m.estimator || {}).family), ((m.estimator || {}).method)].filter(Boolean).join(" / ")], ["Response", (m.responses || []).join(", ")], ["Formula", formula(r)], ["Fixed effects", (s.fixed_effects || []).join(", ")], ["Clusters", (s.clusters || []).join(", ")], ["Software", sw(r)], ["Status", m.status], ["Created", m.created], ["Record id", m.id], ["Core digest", m.core_digest]];
    h.push('<dl class="kv">' + kv.filter(function (x) { return x[1]; }).map(function (x) { return "<dt>" + esc(x[0]) + "</dt><dd>" + esc(x[1]) + "</dd>"; }).join("") + "</dl>");
    h.push("<h3>Estimates</h3>" + table(["Term", "Estimate", "Std. error", "Statistic", "p", "CI low", "CI high"], (r.parameters || []).map(function (p) { return [(p.component ? "[" + p.component + "] " : "") + (p.response && (m.responses || []).length > 1 ? p.response + ": " : "") + p.term].concat(p.dropped ? ["(" + p.dropped + ")", "", "", "", "", ""] : ["estimate", "std_error", "statistic", "p_value", "conf_low", "conf_high"].map(function (k) { return fmt(num(p[k])); })); })));
    var ms = r.metrics || {}; var mk = Object.keys(ms);
    if (mk.length) h.push("<h3>Metrics</h3>" + table(["Metric", "Value"], mk.map(function (k) { var v = ms[k]; v = v && typeof v === "object" ? v.value : v; return [k, typeof v === "number" ? fmt(v) : String(v)]; })));
    var vs = vcovs(r);
    if (vs.length) h.push("<h3>Variance estimates</h3>" + table(["Type", "Clusters", "df for t", "Small-sample correction", ""], vs.map(function (v) { return [v.type || "?", v.n_clusters ? Object.keys(v.n_clusters).map(function (k) { return k + " " + fmt(v.n_clusters[k]); }).join(", ") : (v.cluster || []).join(", "), isNaN(num(v.df_t)) ? "normal" : fmt(num(v.df_t)), v.ssc ? [v.ssc.convention, v.ssc.formula].filter(Boolean).join(": ") : "", v.default ? "default" : ""]; })));
    var fe = (r.structures || {}).fixed_effects; if (fe && !Array.isArray(fe)) fe = [fe];
    if (fe && fe.length) h.push("<h3>Fixed effects</h3>" + table(["Name", "Levels", "Redundant"], fe.map(function (f) { return [f.name, fmt(num(f.levels)), f.redundant == null ? "" : fmt(f.redundant)]; })));
    if ((r.tests || []).length) h.push("<h3>Tests</h3>" + table(["Test", "Statistic", "Distribution", "df", "p"], r.tests.map(function (t) { return [t.label || t.name || "", fmt(num(t.statistic)), t.distribution || "", Array.isArray(t.df) ? t.df.join(", ") : t.df == null ? "" : String(t.df), fmt(num(t.p_value))]; })));
    var text = JSON.stringify(r, null, 2);
    var name = (m.title || m.id || "record").replace(/[^A-Za-z0-9]+/g, "-").replace(/^-|-$/g, "").toLowerCase() || "record";
    h.push('<details><summary>The record as JSON</summary><pre>' + esc(text) + '</pre></details><p><a class="btn" download="' + esc(name) + '.estrec.json" href="data:application/json;charset=utf-8,' + encodeURIComponent(text) + '">Download the record</a></p>');
    return h.join("");
  }
  var tip = document.createElement("div"); tip.className = "tip"; tip.hidden = true; document.body.appendChild(tip);
  var dlg = document.getElementById("rec");
  // a column's cells, through colspans and rowspans (a sparkline beside the estimates gives each column two)
  function cells(i, on) {
    var tbl = document.querySelector("table.estrec-table"); if (!tbl) return;
    var w = tbl.querySelector("td.spark-side") ? 2 : 1, lo = 1 + i * w, hi = lo + w, taken = [];
    var trs = tbl.querySelectorAll("tr");
    for (var k = 0; k < trs.length; k++) {
      var col = 0, row = taken[k] || {};
      for (var c = trs[k].firstElementChild; c; c = c.nextElementSibling) {
        while (row[col]) col++;
        var cs = c.colSpan || 1, rs = c.rowSpan || 1;
        for (var q = 1; q < rs; q++) { taken[k + q] = taken[k + q] || {}; for (var x = 0; x < cs; x++) taken[k + q][col + x] = true; }
        if (col < hi && col + cs > lo && c.parentNode.parentNode.tagName !== "TFOOT") c.classList.toggle("hl", on);
        col += cs;
      }
    }
  }
  document.querySelectorAll("button.col").forEach(function (b) {
    var i = Number(b.dataset.col), r = recs[data.columns[i]];
    if (!r) return;
    function show() { tip.innerHTML = summary(r); tip.hidden = false; var q = b.getBoundingClientRect(); tip.style.left = Math.max(8, Math.min(window.scrollX + q.left, window.scrollX + document.documentElement.clientWidth - tip.offsetWidth - 8)) + "px"; tip.style.top = (window.scrollY + q.bottom + 6) + "px"; cells(i, true); }
    function hide() { tip.hidden = true; cells(i, false); }
    b.addEventListener("mouseenter", show); b.addEventListener("focus", show);
    b.addEventListener("mouseleave", hide); b.addEventListener("blur", hide);
    b.addEventListener("click", function () { hide(); document.getElementById("rec-title").textContent = b.textContent + (r.meta.title ? ": " + r.meta.title : ""); document.getElementById("rec-body").innerHTML = detail(r); if (dlg.showModal) dlg.showModal(); else dlg.setAttribute("open", ""); });
  });
})();
</script>
</body>
</html>
`;
  }

  // ------------------------------------------------------------ reading files

  // A parsed JSON document -> [{record, member}] (a record, or a collection's members). Members
  // in a members file are looked up in `jsonl` (a map from file name to its text).
  function recordsIn(doc, jsonl) {
    if (doc && doc.schema === "estrec/0.1") return { items: [{ record: doc, member: null }], missing: [] };
    if (doc && typeof doc.schema === "string" && doc.schema.startsWith("estrec-collection/")) {
      const items = [], missing = [];
      const files = new Map();
      const atts = new Map((doc.attachments || []).map((a) => [a.id, a]));
      for (const m of doc.members || []) {
        let rec = m.record;
        if (!rec && m.attachment) {
          const att = atts.get(m.attachment);
          const name = att && att.path ? att.path.split("/").pop() : null;
          if (name && jsonl && jsonl.has(name)) {
            if (!files.has(name)) {
              const byId = new Map();
              for (const ln of jsonl.get(name).split(/\r?\n/)) if (ln.trim()) { const r = JSON.parse(ln); byId.set((r.meta || {}).id, r); }
              files.set(name, byId);
            }
            rec = files.get(name).get(m.id);
          } else if (name && !missing.includes(name)) missing.push(name);
        }
        if (rec) {
          const member = Object.assign({}, m);
          delete member.record;
          items.push({ record: rec, member });
        }
      }
      return { items, missing };
    }
    return null;
  }

  function newSpec(items, opts) {
    opts = opts || {};
    const uuid = typeof crypto !== "undefined" && crypto.randomUUID ? crypto.randomUUID() : "00000000-0000-4000-8000-" + String(Date.now()).padStart(12, "0").slice(-12);
    const spec = {
      schema: TABLE_SCHEMA,
      meta: { id: uuid, created: new Date().toISOString().replace(/\.\d+Z$/, "Z"), producer: { name: "estrec viewer", version: "0.1" } },
      columns: items.map((it) => ({ record: it.record.meta.id })),
      uncertainty: "std_error",
      stars: DEFAULT_STARS.slice(),
      stats: [{ metric: "nobs" }, { metric: "r2" }, { vcov: "type" }],
    };
    return Object.assign(spec, opts);
  }

  return {
    TABLE_SCHEMA, DEFAULT_STARS, DEFAULT_HEAD, HEAD_KINDS, TABLE_METRICS, STAT_LABELS,
    twoSidedP, criticalValue, erfc, qnorm,
    NAMED_LINES, PLACEHOLDERS, publishSpec, REFERENCE_TEXT, SPARK_COLOR, SPARK_SCALES, SPARK_PLACES, SPARK_ALIGNS, sparkSVG, sparkTikz, uncertaintyLines, pValue,
    num, vcovs, vcovLabel, pickVcov, tidy, glance, findTest, equationFit,
    canonicalJSON, sha256Hex, recordSha256,
    PANEL_FIELDS, indexRecords, validateTable, checkPins, columnResponse, columnRows, mediationColumns, buildTable, render, renderers: RENDERERS,
    redactRecord, renderWebPage, exportSpec,
    recordsIn, newSpec, fixed, statValue,
  };
});
