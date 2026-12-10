"""The browser viewer (viewer/): its examples are current, and when node is installed, its
table logic (viewer/estrec-table.js) builds the same tables as the Python reference."""

import base64
import copy
import importlib.util
import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

import estrec as ef
from estrec import records as est
from estrec import table as et
from estrec import views

ROOT = Path(__file__).resolve().parents[1]
EXAMPLES = ROOT / "schema" / "examples"
NODE = shutil.which("node")


def _make():
    spec = importlib.util.spec_from_file_location("make_examples", ROOT / "viewer" / "make_examples.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_examples_js_is_current():
    assert (ROOT / "viewer" / "examples.js").read_text(encoding="utf-8") == _make().content(), (
        "run: python viewer/make_examples.py"
    )


def test_identifying_js_is_current():
    mod = _make()
    assert (ROOT / "viewer" / "identifying.js").read_text(encoding="utf-8") == mod.identifying_js(), (
        "run: python viewer/make_examples.py"
    )
    paths = mod.identifying()
    assert set(est.DEFAULT_IDENTIFYING) <= set(paths)  # the schemas mark at least the fallback list
    assert not any(p.split(".")[0] in est.CORE for p in paths)


def identified_record():
    rec = ef.read(EXAMPLES / "lm-minimal.estrec.json")
    rec["provenance"] = {
        "agent": {"user": "ted", "host": "valiant"},
        "environment": {"os": "Linux", "host": "valiant"},
        "execution": {
            "invocation": {"argv": ["Rscript", "/home/ted/fit.R"], "working_directory": "/home/ted"}
        },
        "data": [{"name": "d", "location": "/home/ted/d.csv"}, {"name": "e"}],
    }
    return rec


def run_node(script, payload):
    run = subprocess.run(
        [NODE, "-e", script, str(ROOT / "viewer")],
        input=json.dumps(payload),
        capture_output=True,
        text=True,
        check=False,
    )
    assert run.returncode == 0, run.stderr
    return json.loads(run.stdout)


def test_redaction_matches_python():
    if NODE is None:
        pytest.skip("node not installed")
    rec = identified_record()
    paths = _make().identifying()
    script = (
        "const E=require(process.argv[1]+'/estrec-table.js');const P=require(process.argv[1]+'/identifying.js');"
        "const r=JSON.parse(require('fs').readFileSync(0,'utf8'));process.stdout.write(JSON.stringify(E.redactRecord(r,P)))"
    )
    js = run_node(script, rec)
    py = est.redact(rec, paths=paths)
    assert js["removed"] == py["history"][-1]["fields"]
    for d in (js["record"], py):
        d["history"][-1].pop("when")
        d["history"][-1].pop("by")
    assert js["record"] == py
    assert js["record"]["provenance"]["environment"] == {"os": "Linux"}


def test_published_spec_keeps_member_labels():
    """estrec.org rebuilds a table from the spec and the bare records; member labels (from
    the collection) must travel in the spec, or the headings fall back to meta.title."""
    if NODE is None:
        pytest.skip("node not installed")
    script = r"""
const E = require(process.argv[1]); const fs = require("fs");
const coll = JSON.parse(fs.readFileSync(process.argv[2], "utf8"));
const items = E.recordsIn(coll, new Map()).items;
const spec = { schema: "estrec-table/0.1", meta: { id: "8c0e5d1a-6b3f-4e2a-9d17-3f5a2c4b6e09", created: "2026-11-07T00:00:00Z" },
  head: ["number", "label"], columns: items.map((it) => ({ record: it.record.meta.id })) };
spec.columns[1].header = "kept";
const local = E.buildTable(spec, E.indexRecords(items));
const pub = E.publishSpec(spec, E.indexRecords(items));
const server = E.buildTable(pub, E.indexRecords(items.map((it) => ({ record: it.record }))));
const bare = E.buildTable(spec, E.indexRecords(items.map((it) => ({ record: it.record }))));
process.stdout.write(JSON.stringify({ local: local.head, server: server.head, bare: bare.head, headers: pub.columns.map((c) => c.header), orig: spec.columns.map((c) => c.header) }));
"""
    run = subprocess.run(
        [NODE, "-e", script, str(ROOT / "viewer" / "estrec-table.js"), str(EXAMPLES / "paper.estrec-collection.json")],
        capture_output=True, text=True, check=False,
    )
    assert run.returncode == 0, run.stderr
    out = json.loads(run.stdout)
    assert out["local"] == out["server"] and out["local"][1]["cells"] == ["baseline", "kept", "full"]
    assert out["bare"] != out["local"]  # what publishing did before: no member labels
    assert out["headers"] == ["baseline", "kept", "full"] and out["orig"] == [None, "kept", None]


def test_web_page():
    if NODE is None:
        pytest.skip("node not installed")
    t = et.build_table(specs()[0], base_dir=EXAMPLES)
    recs = {}
    coll = ef.read_collection(EXAMPLES / "paper.estrec-collection.json")
    recs = [r for _, _, r in ef.iter_members(coll)]
    script = (
        "const E=require(process.argv[1]+'/estrec-table.js');const x=JSON.parse(require('fs').readFileSync(0,'utf8'));"
        "process.stdout.write(JSON.stringify(E.renderWebPage(x.t,x.recs)))"
    )
    page = run_node(script, {"t": t, "recs": recs})
    assert page.startswith("<!doctype html>") and page.count('class="col"') == 3
    m = re.search(r'<script type="application/json" id="estrec-records">(.*?)</script>', page, re.DOTALL)
    data = json.loads(m.group(1))
    assert data["columns"] == t["column_records"]
    assert {r["meta"]["id"] for r in data["records"]} == set(t["column_records"])
    assert "</" not in m.group(1)  # the embedded JSON can't close its script element
    inner = re.search(r"<script>\n(.*?)</script>", page, re.DOTALL).group(1)
    check = subprocess.run([NODE, "--check", "-"], input=inner, capture_output=True, text=True, check=False)
    assert check.returncode == 0, check.stderr
    # the table itself is the HTML renderer's, with the headings as buttons
    assert "-3.206***" in page and "<caption>Table 2: Fuel economy and weight</caption>" in page


def test_column_records_match(node_result):
    _req, out = node_result
    for spec, js in zip(specs(), out["tables"]):
        assert js["column_records"] == et.build_table(spec, base_dir=EXAMPLES)["column_records"]


FILES = {
    "paper.estrec-collection.json": "paper",
    "session.estrec-collection.json": "session",
    "replication.estrec-collection.json": "replication",
    "replication.members.jsonl": None,
    "csdid.estrec.json": "csdid",
    "multiple-testing.estrec.json": "multiple-testing",
    "resampling.estrec.json": "resampling",
}


def specs():
    base = et.read_table(EXAMPLES / "paper.estrec-table.json")
    out = [base]
    for unc in ("statistic", "p_value", "conf_int", None):
        s = copy.deepcopy(base)
        s["uncertainty"] = unc
        out.append(s)
    s = copy.deepcopy(base)
    s.update(
        stars=[0.05, 0.01, 0.001],
        format={"digits": 2, "thousands": " ", "fe_yes": "X", "star_symbols": ["+", "*", "**"]},
    )
    s["drop"] = []
    s["rows"] = [{"terms": ["hp", "wt"], "label": "hp or wt"}]
    out.append(s)
    for unc, f in [
        (["std_error", "[{p_value}]"], {"p_style": "less_than"}),
        (["({std_error})", "p = {p_value}", "[{conf_low}, {conf_high}]"], {"digits": 2, "p_digits": 4}),
        ("t = {statistic}", {"p_digits": 2, "p_style": "less_than"}),
    ]:
        s = copy.deepcopy(base)
        s["uncertainty"] = unc
        s["format"] = f
        out.append(s)
    coll = ef.read_collection(EXAMPLES / "session.estrec-collection.json")
    s = et.new_table(coll, stats=["nobs", "r2", "r2_within", {"vcov": "type"}, {"vcov": "n_clusters"}])
    s["columns"].append(dict(s["columns"][0], header="iid", vcov="iid"))
    s["columns"].append(dict(s["columns"][1], header="pos", vcov=1))
    for c in s["columns"]:
        c["source"] = "session"
    s["sources"] = [{"id": "session", "path": "session.estrec-collection.json"}]
    out.append(s)
    s = copy.deepcopy(s)
    s["keep"] = ["^x1$"]
    s["uncertainty"] = "conf_int"
    out.append(s)
    for head in (["label", "number", "response"], ["number", "label"], ["response"], []):
        s = copy.deepcopy(base)
        s["head"] = head
        s["response_labels"] = {"mpg": "Miles per gallon"}
        s["columns"][1]["header"] = "with hp"
        out.append(s)
    # a row of several terms, and a heading row naming the term each column shows on it
    s = copy.deepcopy(base)
    s["rows"] = [{"terms": ["hp", "wt"], "label": "Power or weight"}]
    s["head"] = ["number", "response", {"row": "Power or weight"}]
    out.append(s)
    for unc in (
        ["std_error", {"sparkline": {}}],
        [{"sparkline": {"color": "#c0392b", "scale": "row"}}, "[{p_value}]"],
        {"sparkline": {"scale": "table", "color": "#0A7F3F"}},
        ["std_error", {"sparkline": {"place": "beside"}}],
        [{"sparkline": {"place": "beside", "color": "#c0392b"}}, "[{p_value}]"],
        ["std_error", "[{p_value}]", {"sparkline": {"place": "beside", "align": "middle"}}],
    ):
        s = copy.deepcopy(base)
        s["uncertainty"] = unc
        out.append(s)
    s = copy.deepcopy(base)
    s.update(uncertainty={"sparkline": {"scale": "table"}}, estimate=False)
    out.append(s)
    s = copy.deepcopy(base)
    s.update(uncertainty=[{"sparkline": {"place": "beside"}}, "std_error"], estimate=False, stats=[])
    out.append(s)
    s = copy.deepcopy(base)
    s.update(uncertainty=[{"sparkline": {"place": "beside", "align": "middle"}}, "std_error"], estimate=False, stats=[])
    out.append(s)
    out.append(et.read_table(EXAMPLES / "event-study.estrec-table.json"))
    # reference rows: hp shows "(omitted)" where a column lacks it; "base" is in no record
    for unc, est in (
        (["std_error", {"sparkline": {}}], True),
        (["std_error", {"sparkline": {"place": "beside"}}], True),
        (["std_error", "[{p_value}]", {"sparkline": {"place": "beside", "align": "middle"}}], True),
        ({"sparkline": {"scale": "row"}}, False),
        ("std_error", True),
    ):
        s = copy.deepcopy(base)
        s["rows"] = [
            {"term": "wt", "label": "Weight"},
            {"term": "base", "label": "Base period", "reference": True},
            {"term": "hp", "label": "Horsepower", "reference": "(omitted)"},
        ]
        s.update(uncertainty=unc, estimate=est)
        out.append(s)
    s = et.read_table(EXAMPLES / "event-study.estrec-table.json")
    s["rows"].insert(2, {"term": "Tm1.5", "label": "ref.", "reference": True})
    s["uncertainty"] = {"sparkline": {"place": "beside", "align": "middle"}}
    s["estimate"] = True
    out.append(s)
    out += panel_specs()
    out += spanner_specs()
    out += significance_specs()
    return out


def significance_specs():
    """Stars from other p-values (spec/table.md 5.1): the rows' adjusted and resampling
    p-values, a per-term test, a column override, {star_p}; and a term without one."""
    mt = json.loads((EXAMPLES / "multiple-testing.estrec.json").read_text(encoding="utf-8"))["meta"]["id"]
    rs = json.loads((EXAMPLES / "resampling.estrec.json").read_text(encoding="utf-8"))["meta"]["id"]
    base = {
        "schema": "estrec-table/0.1",
        "meta": {"id": "5b0f1c2d-3e4f-4a5b-8c6d-7e8f9a0b1c2d", "created": "2026-11-17T00:00:00Z"},
        "sources": [
            {"id": "multiple-testing", "path": "multiple-testing.estrec.json"},
            {"id": "resampling", "path": "resampling.estrec.json"},
        ],
        "columns": [
            {"record": mt, "source": "multiple-testing", "response": "Y"},
            {"record": mt, "source": "multiple-testing", "response": "Y2"},
            {"record": rs, "source": "resampling", "significance": "resampling"},
        ],
        "stars": [0.1, 0.05, 0.01],
        "uncertainty": ["std_error", "[{star_p}]"],
        "significance": "p_value_adjusted",
        "stats": [{"metric": "nobs"}],
    }
    out = [base]
    s = copy.deepcopy(base)
    s["format"] = {"p_digits": 4, "p_style": "less_than"}
    del s["columns"][2]["significance"]  # the resampling record has no adjusted p-values
    out.append(s)
    s = copy.deepcopy(base)
    s["significance"] = {"test": "wild", "value": "p_value"}
    s["columns"][2]["significance"] = None
    out.append(s)
    return out


def spanner_specs():
    """Column groups (spec/table.md 3.2): the default head (groups on top); beside sparklines
    with the groups under the numbers; a table with panels and groups."""
    base = et.read_table(EXAMPLES / "paper.estrec-table.json")
    s = copy.deepcopy(base)
    s["spanners"] = [{"label": "OLS", "columns": [1, 1]}, {"label": "Heteroskedasticity-robust", "columns": [2, 3]}]
    out = [s]
    s = copy.deepcopy(base)
    s.update(
        uncertainty=["std_error", {"sparkline": {"place": "beside"}}],
        spanners=[{"label": "Robust", "columns": [2, 3]}],
        head=["number", "spanner", "response"],
    )
    out.append(s)
    s = copy.deepcopy(panel_specs()[0])
    s["spanners"] = [{"label": "A", "columns": [1, 2]}]
    s["head"] = ["spanner", "number"]
    out.append(s)
    return out


def panel_specs():
    """Panels (spec/table.md 4.1): Panel B with its own columns (the session records), per
    panel and top-level stats; panels of the same columns with sparklines beside; a panel
    overriding the lines (a sparkline below, no estimate row)."""
    base = et.read_table(EXAMPLES / "paper.estrec-table.json")
    coll = ef.read_collection(EXAMPLES / "session.estrec-collection.json")
    ids = [r["meta"]["id"] for _, _, r in ef.iter_members(coll)]
    out = []
    s = copy.deepcopy(base)
    s["sources"].append({"id": "session", "path": "session.estrec-collection.json"})
    s["head"] = ["number"]
    s["panels"] = [
        {"label": "Panel A: Fuel economy", "stats": [{"metric": "nobs", "label": "N"}]},
        {
            "label": "Panel B: Session models",
            "columns": [{"record": ids[k % len(ids)], "source": "session"} for k in range(3)],
            "rows": [{"term": "x1", "label": "X one"}],
            "keep": ["^x"],
            "stats": [{"metric": "nobs", "label": "N"}, {"label": "Sample", "values": ["a", "b", "c"]}],
        },
    ]
    s["stats"] = [{"vcov": "type", "label": "Std. errors"}, {"fixed_effect": "cyl", "label": "Cylinders FE"}]
    out.append(s)
    s = copy.deepcopy(base)
    s["uncertainty"] = ["std_error", {"sparkline": {"place": "beside"}}]
    s["panels"] = [
        {"label": "Panel A: Weight", "rows": [{"term": "wt", "label": "Weight"}], "keep_unlisted": False},
        {"label": "Panel B: Horsepower", "rows": [{"term": "hp", "label": "Horsepower"}], "keep_unlisted": False},
    ]
    out.append(s)
    s = copy.deepcopy(base)
    s["panels"] = [
        {"label": "Estimates"},
        {"label": "Intervals", "uncertainty": {"sparkline": {"scale": "table"}}, "estimate": False, "stats": []},
    ]
    out.append(s)
    return out


@pytest.fixture(scope="module")
def node_result():
    if NODE is None:
        pytest.skip("node not installed")
    grid = [
        (t, df)
        for df in (1, 2.5, 5, 30, 997, 9999, 1e4, 1e6, 1e9, None)
        for t in (0, 0.3, 1, 1.96, 4, 9.5, 25)
    ]
    crit = [(lv, df) for lv in (0.9, 0.95, 0.99) for df in (1, 3, 49, 997, 1e5, None)]
    req = {
        "files": [{"name": n, "text": (EXAMPLES / n).read_text(encoding="utf-8")} for n in FILES],
        "sources": FILES,
        "specs": specs(),
        "pvals": grid,
        "crit": crit,
    }
    run = subprocess.run(
        [NODE, str(ROOT / "tests" / "viewer_check.js")],
        input=json.dumps(req),
        capture_output=True,
        text=True,
        check=False,
    )
    assert run.returncode == 0, run.stderr
    return req, json.loads(run.stdout)


def test_tables_match_python(node_result):
    _req, out = node_result
    for i, (spec, js) in enumerate(zip(specs(), out["tables"])):
        py = et.build_table(spec, base_dir=EXAMPLES)
        assert "error" not in js, (i, js)
        assert js["header"] == py["header"], i
        assert js["head"] == py["head"], i
        assert [r.get("sparkline") for r in js["rows"]] == [r.get("sparkline") for r in py["rows"]], i
        assert [r["label"] for r in js["rows"]] == [r["label"] for r in py["rows"]], i
        assert [r["cells"] for r in js["rows"]] == [r["cells"] for r in py["rows"]], i
        assert js["notes"] == py["notes"], i


def _same_table(a, b):
    keys = ("header", "head", "notes", "column_records")
    rows = [(r["label"], r["cells"], r.get("sparkline")) for r in a["rows"]], [
        (r["label"], r["cells"], r.get("sparkline")) for r in b["rows"]
    ]
    return all(a[k] == b[k] for k in keys) and rows[0] == rows[1]


def test_exported_specs_reopen(node_result, tmp_path):
    """The open-spec round trip: every spec the viewer exports (Table spec, plain and with
    pinned record versions; from the spec as written and as the viewer holds a table built by
    clicking, without sources) validates without issues and, opened again next to the files
    its records came from, builds the same table, in the viewer and in Python."""
    _req, out = node_result
    all_specs = specs()
    assert len(out["exported"]) == len(all_specs)
    for i, (spec, pair) in enumerate(zip(all_specs, out["exported"])):
        want = et.build_table(spec, base_dir=EXAMPLES)
        assert len(pair) == 4  # as written and as the viewer holds it (bare), each plain and pinned
        for k, (pin, ex) in enumerate(zip((False, True, False, True), pair)):
            got = ex["spec"]
            assert ("sha256" in json.dumps(got)) == pin, (i, pin)
            assert got["sources"] and {c.get("source") for c in got["columns"]} <= {x["id"] for x in got["sources"]}, i
            assert [x for x in ex["issues"] if x["level"] == "error"] == [] and ex["pins"] == [], (i, pin, ex["issues"])
            assert "error" not in ex["table"] and _same_table(ex["table"], want), (i, pin)
            # Python: written to disk as the viewer saves it, read back, resolved from the examples
            path = tmp_path / f"t{i}-{k}.estrec-table.json"
            path.write_text(json.dumps(got, indent=2) + "\n", encoding="utf-8")
            back = et.read_table(path)
            assert [x for x in et.validate_table(back, base_dir=EXAMPLES) if x.level in ("error", "warning")] == [], (i, pin)
            assert _same_table(et.build_table(back, base_dir=EXAMPLES), want), (i, pin)


def test_renderers_match_python(node_result):
    """Each format renders the built table the same way (the JS renderers on Python's table)."""
    if NODE is None:
        pytest.skip("node not installed")
    all_specs = specs()
    sparks = [s for s in all_specs if "sparkline" in json.dumps(s.get("uncertainty"))]
    assert len(sparks) == 17
    panels = [s for s in all_specs if "panels" in s]
    assert len(panels) == 4
    groups = [s for s in all_specs if "spanners" in s]
    assert len(groups) == 3
    sigs = [s for s in all_specs if "significance" in s]
    assert len(sigs) == 3
    for spec in [all_specs[0]] + [s for s in all_specs if "head" in s] + sparks + panels + groups + sigs:
        py = et.build_table(spec, base_dir=EXAMPLES)
        script = (
            "const E=require(process.argv[1]);const t=JSON.parse(require('fs').readFileSync(0,'utf8'));"
            "process.stdout.write(JSON.stringify(Object.assign(Object.fromEntries(['text','markdown','latex','html','csv','word'].map(f=>[f,E.render(t,f)])),"
            "{'word 6.5':E.render(t,'word',{width:6.5}),'word 4':E.render(t,'word',{width:4}),"
            "'word f':E.render(t,'word',{width:6.5,font:12,termSpace:true}),'word s':E.render(t,'word',{font:9.5,termSpace:false})},"
            "Object.fromEntries([['docx',{}],['docx 6.5',{width:6.5}],['docx 4',{width:4}],['docx f',{width:6.5,font:12,termSpace:true}],"
            "['docx s',{font:9.5,termSpace:false}]].map(([k,o])=>[k,Buffer.from(E.render(t,'docx',o)).toString('base64')])))))"
        )
        run = subprocess.run(
            [NODE, "-e", script, str(ROOT / "viewer" / "estrec-table.js")],
            input=json.dumps(py),
            capture_output=True,
            text=True,
            check=False,
        )
        assert run.returncode == 0, run.stderr
        for fmt, text in json.loads(run.stdout).items():
            f, _, w = fmt.partition(" ")
            if w == "f":
                want = et.render(py, f, width=6.5, font=12, term_space=True)
            elif w == "s":
                want = et.render(py, f, font=9.5, term_space=False)
            else:
                want = et.render(py, f, width=float(w)) if w else et.render(py, f)
            if f == "docx":
                want = base64.b64encode(want).decode("ascii")
            assert text == want, (spec.get("head"), fmt)


def test_distributions_match_python(node_result):
    req, out = node_result
    for (t, df), p in zip(req["pvals"], out["pvals"]):
        want = views.two_sided_p(t, df)
        assert p == pytest.approx(want, rel=1e-9, abs=1e-300), (t, df)
    for (lv, df), q in zip(req["crit"], out["crit"]):
        assert q == pytest.approx(views.critical_value(lv, df), rel=1e-10), (lv, df)


def test_hashes_match_python(node_result):
    _req, out = node_result
    recs = {}
    for name in ("paper", "session"):
        coll = ef.read_collection(EXAMPLES / f"{name}.estrec-collection.json")
        recs.update({r["meta"]["id"]: r for _, _, r in ef.iter_members(coll)})
    for rid, h in out["hashes"]:
        if rid in recs:
            assert h == ef.member_sha256(recs[rid]), rid


def test_missing_record_errors_in_both():
    if NODE is None:
        pytest.skip("node not installed")
    s = copy.deepcopy(specs()[0])
    s["columns"][0]["record"] = "missing"
    with pytest.raises(ValueError, match="not found"):
        et.build_table(s, base_dir=EXAMPLES)
    req = {"files": [], "sources": {}, "specs": [s], "pvals": [], "crit": []}
    run = subprocess.run(
        [NODE, str(ROOT / "tests" / "viewer_check.js")],
        input=json.dumps(req),
        capture_output=True,
        text=True,
        check=False,
    )
    assert "not found" in json.loads(run.stdout)["tables"][0]["error"]


def test_mediation_table_matches_python():
    """A PROCESS-shaped record: the viewer's columns (one per equation, then the effects) and
    table match the Python reference's."""
    if NODE is None:
        pytest.skip("node not installed")
    from test_table import process_like_record, process_spec

    rec = process_like_record()
    spec = process_spec(rec)
    spec["columns"].insert(2, {"record": rec["meta"]["id"], "response": "y", "component": "total_effect_model"})
    script = (
        "const E=require(process.argv[1]+'/estrec-table.js');const x=JSON.parse(require('fs').readFileSync(0,'utf8'));"
        "const idx=E.indexRecords([{record:x.rec}]);"
        "process.stdout.write(JSON.stringify({cols:E.mediationColumns(x.rec),t:E.buildTable(x.spec,idx)}))"
    )
    js = run_node(script, {"rec": rec, "spec": spec})
    assert js["cols"] == et.mediation_columns(rec)
    py = et.build_table(spec, records=[rec])
    for k in ("head", "header", "notes"):
        assert js["t"][k] == py[k]
    assert [(r["label"], r["cells"]) for r in js["t"]["rows"]] == [(r["label"], r["cells"]) for r in py["rows"]]


def test_process_example_columns_match_python():
    """The PROCESS example: the viewer's columns carry the same headers (Mediator, Outcome,
    x1 -> y) and give the same table, with those headers as a heading row."""
    if NODE is None:
        pytest.skip("node not installed")
    rec = ef.read(EXAMPLES / "process-spss.estrec.json")
    cols = et.mediation_columns(rec)
    spec = {"schema": et.TABLE_SCHEMA, "meta": {"id": "0d5a7c1e-2b3f-4a6d-8e9f-1a2b3c4d5e70",
            "created": "2026-11-14T00:00:00Z"}, "columns": cols, "head": ["number", "label", "response"],
            "uncertainty": "std_error", "stats": [{"metric": "nobs"}, {"metric": "r2"}]}
    script = (
        "const E=require(process.argv[1]+'/estrec-table.js');const x=JSON.parse(require('fs').readFileSync(0,'utf8'));"
        "const idx=E.indexRecords([{record:x.rec}]);"
        "process.stdout.write(JSON.stringify({cols:E.mediationColumns(x.rec),t:E.buildTable(x.spec,idx)}))"
    )
    js = run_node(script, {"rec": rec, "spec": spec})
    assert js["cols"] == cols
    py = et.build_table(spec, records=[rec])
    assert js["t"]["head"] == py["head"]
    assert py["head"][1] == {"kind": "label", "cells": ["Mediator", "Outcome", "x1 \u2192 y"]}
    assert py["head"][2] == {"kind": "response", "cells": ["x2", "y", "Effects"]}
    assert [(r["label"], r["cells"]) for r in js["t"]["rows"]] == [(r["label"], r["cells"]) for r in py["rows"]]


def test_web_page_headings_skip_column_groups():
    """The web page's record buttons go on the first heading row with a cell per column, not
    on the column groups above it."""
    if NODE is None:
        pytest.skip("node not installed")
    t = et.build_table(spanner_specs()[0], base_dir=EXAMPLES)
    recs = [r for _, _, r in ef.iter_members(ef.read_collection(EXAMPLES / "paper.estrec-collection.json"))]
    script = (
        "const E=require(process.argv[1]+'/estrec-table.js');const x=JSON.parse(require('fs').readFileSync(0,'utf8'));"
        "process.stdout.write(JSON.stringify(E.renderWebPage(x.t,x.recs)))"
    )
    page = run_node(script, {"t": t, "recs": recs})
    groups = re.search(r'<tr class="head-spanner">.*?</tr>', page).group(0)
    numbers = re.search(r'<tr class="head-number">.*?</tr>', page).group(0)
    assert 'class="col"' not in groups and numbers.count('class="col"') == 3
