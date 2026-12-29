"""Self-contained HTML companion to a completed local compiler transaction."""

from __future__ import annotations

import re
from html import escape

from .common import digest

LABELS = {
    "share-sum": "Share one carry chain",
    "share-product": "Share one multiplier",
    "visible-values": "Specialize observable coefficients",
    "narrow-product": "Narrow the multiplier inputs",
    "affine-product": "Recode the coefficient",
    "contained-sub": "Replace subtraction with XOR",
    "disjoint-add": "Replace addition with OR",
}

STYLE = """
:root{--ink:#141719;--muted:#59636c;--line:#dee2e6;--blue:#1859ae;--ok:#146246;
--amber:#95460c;--mono:"Geist Mono","SFMono-Regular",Consolas,monospace}
*{box-sizing:border-box}
body{font:15px/1.5 Geist,-apple-system,BlinkMacSystemFont,"Segoe UI",sans-serif;
font-variant-numeric:tabular-nums;background:#f8f9fa;color:var(--ink);margin:0;overflow-wrap:anywhere}
header,main,footer{max-width:1040px;padding:0 32px;margin:auto}
header,nav,.pair,.legend,.title{display:flex;align-items:center;gap:16px;flex-wrap:wrap}
header{justify-content:space-between;padding-block:20px}
nav{font-size:14px}a{color:var(--blue);text-underline-offset:4px}
h1,h2,h3,p,pre{margin:0}h1{font-size:32px;line-height:1.2;font-weight:600}
h2{font-size:20px;font-weight:600;margin-bottom:16px}h3{font-weight:600;font-size:16px}
strong{font-weight:600}code,pre,.num{font-family:var(--mono);font-size:14px}
p+p,summary+*,h3+p{margin-top:8px}small,.muted,footer{font-size:14px;color:var(--muted)}
article,section{background:white;border:1px solid var(--line);border-radius:8px;padding:24px}
main{display:grid;gap:16px}main>*,.cols>*{min-width:0}
.title{justify-content:space-between;margin-bottom:12px}.verdict{color:var(--ok);font-weight:600}
.hold{color:var(--amber)}.cols{display:grid;grid-template-columns:1fr 1fr;gap:16px}
.big{font-size:36px;font-weight:500;line-height:1.2}.metrics{display:grid;gap:24px;
grid-template-columns:repeat(3,minmax(0,1fr));margin-top:20px;border-top:1px solid var(--line);padding-top:20px}
.metrics span{display:block;color:var(--muted);font-size:14px;margin-bottom:4px}
.site+.site,details+details,.example+.example{margin-top:16px;padding-top:16px;border-top:1px solid var(--line)}
.condition{display:block;color:var(--blue);margin-top:4px}
.strip{display:flex;gap:2px;margin-top:16px}
.strip span{flex:1;min-width:0;border-radius:2px;background:#235c9b;color:white;text-align:center;
font:13px/32px var(--mono);overflow:hidden}
.strip span.retained{background:#ffdd9a;color:#543600}
.legend{margin-top:8px;gap:16px;color:var(--muted);font-size:14px}
.legend span:before{display:inline-block;content:"";margin-right:8px;width:12px;height:12px;
border-radius:2px;vertical-align:-1px;background:#235c9b}
.legend .retained:before{background:#ffdd9a}
pre{white-space:pre-wrap;word-break:break-word;border-radius:4px;background:#f3f5f7;
padding:12px;margin:12px 0}summary{color:var(--blue);cursor:pointer}
table{width:100%;border-collapse:collapse;font-size:14px}
th,td{font-weight:400;text-align:right;padding:8px 0;border-bottom:1px solid var(--line)}
th{color:var(--muted)}th:first-child,td:first-child{text-align:left}
input{accent-color:var(--blue);width:100%;margin:12px 0}
label,.pair{justify-content:space-between}
.probe{margin-top:20px}.probe p{font-size:14px}output{font-weight:600}
.bar{display:grid;align-items:center;grid-template-columns:80px 1fr 40px;gap:8px;font-size:14px}
.bar+.bar{margin-top:12px}.bar i{background:#657586;height:20px;border-radius:2px}
.bar i.new{background:var(--ok)}.bar strong{text-align:right}
.bars{margin:16px 0 20px}.proof{display:grid;gap:12px}
.proof a{font-size:14px}footer{padding-block:20px 36px}
.example code{color:var(--amber)}.warn{font-size:14px;color:var(--amber)}
.file{font-size:14px}a:focus-visible,summary:focus-visible,input:focus-visible{outline:2px solid var(--blue);outline-offset:4px}
@media(max-width:720px){
 header,main,footer{padding-inline:16px}header{gap:8px}article,section{padding:16px}
 .cols{grid-template-columns:1fr}.metrics{gap:8px}.big{font-size:24px}h1{font-size:24px}
 .metrics span,th,td,small,.legend{font-size:13px}.strip{gap:1px}
 .strip span{font-size:11px}.strip.dense span{color:transparent}
 .legend{gap:8px}.title{gap:8px}nav{gap:12px}
}
@media(max-width:400px){.metrics{grid-template-columns:1fr 1fr}.metrics div:last-child{grid-column:1/-1}}
@media print{body{background:white}.probe,nav{display:none}section,article{break-inside:avoid}}
"""

JS = """
const slider=document.querySelector('#target');
if(slider){
  const refresh=()=>{
    let n=0,count=0;
    for(const row of document.querySelectorAll('[data-limit]')){
      const pass=Number(row.dataset.limit)>=Number(slider.value);
      row.classList.toggle('hold',!pass);
      if(pass)n++;
      count++;
    }
    document.querySelector('#requested').textContent=slider.value+' MHz';
    document.querySelector('#fits').textContent=n+' of '+count+' pairs meet this clock';
  };
  slider.addEventListener('input',refresh);
  refresh();
}
"""


def text(x):
    return escape(str(x))


def metadata(label, value):
    return f'<div><span>{label}</span><strong class="big">{value}</strong></div>'


def placement(report, row):
    before, after = report.get("before", []), row.get("after", [])
    if not after or len(before) != len(after):
        return ""
    scale = max(r["cells"] for r in before + after)
    bars = ""
    for label, rows, color in (("Original", before, ""), ("Candidate", after, "new")):
        n = rows[0]["cells"]
        bars += f'<div class="bar"><span>{label}</span><i class="{color}" style="width:{100 * n / scale:.3f}%"></i><strong>{n}</strong></div>'
    content = ""
    for a, b in zip(before, after):
        x, y = a["fmax_mhz"], b["fmax_mhz"]
        content += f'<tr data-limit="{min(x, y)}"><td>{a["seed"]}</td><td>{x:.1f}</td><td>{y:.1f}</td><td>{a["cells"]} → {b["cells"]}</td></tr>'
    upper = 10 + int(max(a["fmax_mhz"] for a in before + after))
    return f"""<section><h2>Routed area and timing</h2>
    <p class="muted">Logic cells for seed {before[0]["seed"]}</p><div class="bars">{bars}</div>
    <table><thead><tr><th>Seed</th><th>Original<br>MHz</th><th>Candidate<br>MHz</th><th>Logic<br>cells</th></tr></thead>
    <tbody>{content}</tbody></table>
    <div class="probe"><label class="pair" for="target">Check a different clock <output id="requested">{report["mhz"]} MHz</output></label>
    <input id="target" type="range" min="1" max="{max(upper, report["mhz"])}" value="{report["mhz"]}">
    <p id="fits" aria-live="polite"></p><p class="muted">Uses the measured placements. Moving this slider leaves the decision and the routes unchanged.</p></div></section>"""


def site_block(site, source):
    w, k = site["width"], site["keep_low"]
    pixels = ""
    for b in range(w - 1, -1, -1):
        role = "retained" if b < k else "guarded"
        val = b if w <= 24 else ""
        pixels += f'<span class="{role}" title="Bit {b} · {role}">{val}</span>'
    lo = f'<span class="retained">{k} always computed</span>' if k else ""
    outputs = ", ".join(text(n) for n in site["outputs"])
    position = text(site["location"])
    line = re.search(r"source\.v:(\d+)", site["location"])
    snippet = ""
    if line and 1 <= int(line[1]) <= len(source):
        snippet = f"<pre>{text(source[int(line[1]) - 1].strip())}</pre>"
    kind = "signed" if site["signed"] else "unsigned"
    rule = text(LABELS.get(site["rule"], site["rule"]))
    return f"""<div class="site"><h3>{rule}</h3><small>{position}</small>
    {snippet}<p>Condition proved at this site</p><code class="condition">{text(site["guard"])}</code>
    <div class="strip {"dense" if w > 16 else ""}" aria-hidden="true">{pixels}</div>
    <div class="legend"><span>{w - k} guarded bits</span>{lo}</div>
    <p class="muted">{w} bits, {kind}, wrapping · Outputs {outputs}</p></div>"""


def counterexamples(report):
    rows = ""
    for ex in report.get("counterexamples", []):
        assignment = ", ".join(f"{text(k)}={v}" for k, v in ex["inputs"].items())
        loss = "".join(
            f"<tr><td>{text(k)}</td><td>{v['original']}</td><td>{v['shortcut']}</td></tr>"
            for k, v in ex["mismatches"].items()
        )
        label = LABELS.get(ex["shortcut"]["rule"], "Full replacement")
        rows += f"""<div class="example"><h3>{text(label)} · full word</h3>
        <p class="muted">Raw input words</p><code>{assignment}</code>
        <table><thead><tr><th>Output</th><th>Original</th><th>Shortcut</th></tr></thead>
        <tbody>{loss}</tbody></table></div>"""
    if not rows:
        return ""
    return f"""<section><h2>Why the shortcut fails</h2>{rows}
    <p class="muted">This input disproves an unrestricted substitution. A saved replacement must pass the separate checks below.</p></section>"""


def render(report, raw):
    name = text(report.get("top", "Input design"))
    accepted = report["decision"] == "replace"
    attempts = report["attempts"]
    row = attempts[report.get("accepted", -1)] if attempts else {}
    label = "Verified replacement" if accepted else "Original kept"
    if report["inspect"]:
        label = "Inspection only"
    verdict = "verdict" if accepted else "hold"
    kind = report["kind"]
    intro = (
        f"All {len(report['seeds'])} placements met the target on both implementations."
        if accepted
        else text(report["reason"])
    )
    source = raw.decode("utf-8", errors="replace").splitlines() if kind == "v" else []
    stages = "".join(site_block(s, source) for s in row.get("sites", []))
    if stages:
        stages = f"<section><h2>{'Applied' if accepted else 'Proposed'} arithmetic changes</h2>{stages}</section>"
    measured = placement(report, row)
    if stages and measured:
        stages = '<div class="cols">' + stages + measured + "</div>"
    else:
        stages += measured
    evidence = ""
    if accepted:
        proof = (
            f"{len(row['obligations'])} site and graph checks in Z3 and cvc5. "
            "All outputs compared by Yosys and the exported CNF checked with Yices. "
            "Both mapped networks checked against the original in Z3."
        )
        if row.get("readback"):
            proof += " The extracted FPGA logic was proved on every placement."
        evidence = f"""<div class="proof"><p>{proof}</p>
        <nav><a href="site.smt2">Site obligations</a><a href="check.ys">Yosys miter</a>
        <a href="result-mapped.smt2">Mapped proof</a><a href="pins.pcf">Pin assignment</a></nav>
        <details><summary>Independent checks in this directory</summary><pre>traceforge replay .
yosys -s check.ys
yices-sat whole.cnf</pre></details></div>"""
    records = ""
    for i, r in enumerate(attempts, 1):
        facts = "".join(
            f"<tr><td>{text(c['claim'])}</td><td>{text(c['expected'])}</td></tr>"
            for c in r.get("obligations", [])
        )
        status = text(r["status"])
        records += f"""<details><summary>Candidate {i} · {status}</summary>
        <p>{text(r.get("reason", ""))}</p><table><tbody>{facts}</tbody></table></details>"""
    if records:
        records = f"<div>{records}</div>"
    if not evidence and not records:
        records = "<p>No edit was installed. See the decision record for the search limits and diagnostics.</p>"
    metrics = (
        metadata("Area saved", f"{report['gain_pct']:.1f}%")
        + metadata("Clock target", f"{report['mhz']} MHz")
        + metadata("Elapsed time", f"{report['seconds']:.1f} s")
    )
    return f"""<!doctype html><html lang="en"><meta charset="utf-8">
    <meta name="viewport" content="width=device-width,initial-scale=1">
    <meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'; script-src 'unsafe-inline'; base-uri 'none'">
    <title>{name} · TraceForge</title><style>{STYLE}</style>
    <header><strong>TraceForge / RTL</strong><nav><a href="source.{kind}">Source</a>
    <a href="result.{kind}">Result</a><a href="report.json">Decision record</a></nav></header>
    <main><article><div class="title"><h1>{name}</h1><strong class="{verdict}">{label}</strong></div>
    <p>{intro}</p><div class="metrics">{metrics}</div></article>
    {stages}{counterexamples(report)}
    <section><h2>Verification</h2><div class="proof">{evidence}{records}</div></section></main>
    <footer>iCE40 HX8K · CT256 · Registered test harness · Source SHA-256 <code>{digest(raw)}</code></footer>
    <script>{JS}</script></html>"""
