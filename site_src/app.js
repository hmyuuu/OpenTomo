"use strict";
(function () {
/* Card, attempt and review text is untrusted. H escapes every value that is not Raw, and put() accepts only Raw. */
function Raw(s) { this.s = s; }
function esc(s) { return String(s == null ? "" : s).replace(/[&<>"']/g, function (c) { return { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]; }); }
function val(v) { return v == null || v === false ? "" : v instanceof Raw ? v.s : Array.isArray(v) ? v.map(val).join("") : esc(v); }
function H(p) { var o = p[0]; for (var i = 1; i < p.length; i++) o += val(arguments[i]) + p[i]; return new Raw(o); }
function put(el, r) { if (!(r instanceof Raw)) throw new Error("put() needs escaped markup"); el.innerHTML = r.s; }
/* Escaped text with the small notation of the cards: X_{0}, 2^{n}, `code`. */
function tx(s) {
  var t = esc(s), before;
  do { before = t; t = t.replace(/_\{([^{}]*)\}/g, "<sub>$1</sub>").replace(/\^\{([^{}]*)\}/g, "<sup>$1</sup>"); } while (t !== before);
  return new Raw(t.replace(/`([^`\n]+)`/g, "<code>$1</code>"));
}
/* Plain text to paragraphs and flat lists. A line that starts with "- " is a list item; an indented line goes on with it. */
function paras(s) {
  var out = [];
  String(s || "").split(/\n+/).forEach(function (l) {
    if (!l.trim()) return;
    var last = out[out.length - 1], m = /^\s*[-*] +(.*)$/.exec(l);
    if (m) { if (last && last.items) last.items.push(m[1]); else out.push({ items: [m[1]] }); }
    else if (last && last.items && /^\s/.test(l)) last.items[last.items.length - 1] += " " + l.trim();
    else out.push({ text: l });
  });
  return out.map(function (x) { return x.items ? H`<ul>${x.items.map(function (i) { return H`<li>${tx(i)}</li>`; })}</ul>` : H`<p>${tx(x.text)}</p>`; });
}

var app = document.getElementById("app"), D, DEMO = null, inDemo = false, Q = {}, R = {}, F = {};
var filt = { text: "", field: "", profile: "", state: "" }, rf = { tone: "", audit: "" };
var AUDIT = { audited: "Audited", pending: "Audit pending", named: "Named in an audit", none: "No audit", unrecorded: "Audit not recorded" };
var TONE = { other: "Not marked negative", negative: "Negative or null", mixed: "Mixed" };
var STATES = ["proposed", "open", "partly-answered", "answered", "hold-hardware", "retired"];
var GOOD = { open: 1, "partly-answered": 1, answered: 1, accepted: 1, pass: 1, confirm: 1, "confirm-with-qualifier": 1 };
var BAD = { revoked: 1, "check-failed": 1, "not-accepted": 1, fail: 1, error: 1, reject: 1, retired: 1, blocker: 1, high: 1 };
var WARN = { "hold-hardware": 1, "waiting-user": 1, "needs-changes": 1, "narrow-claim": 1 };
var LV = ["L1", "L2", "L3", "L4"], PTS = [10, 20, 50, 100];
var picks = {};
try { picks = JSON.parse(localStorage.getItem("oq-picks") || "null") || {}; } catch (e) { picks = {}; }

function n(a, f) { return a.filter(f).length; }
function chip(t, cls) { return H`<span class="chip ${cls || ""}">${t}</span>`; }
function stateChip(s) { return chip(s, GOOD[s] ? "good" : BAD[s] ? "bad" : WARN[s] ? "hold" : ""); }
function copyBox(text, label) { return H`<div class="copy"><pre>${text}</pre><button class="btn" type="button" data-copy="${text}">${label || "Copy for your agent"}</button></div>`; }
function qlink(id) { return inDemo ? H`${id}` : H`<a href="#q/${id}">${id}</a>`; }
function commas(a) { return a.map(function (x, i) { return [i ? ", " : "", x]; }); }
function head(t, extra) { return H`<div class="head"><h2>${t}</h2>${extra}</div>`; }
function empty() { return H`<div class="empty">${Array.prototype.map.call(arguments, function (t) { return H`<p>${t}</p>`; })}</div>`; }
function opts(list, cur, all) { return H`<option value="">${all}</option>${list.map(function (o) { return o[0] === cur ? H`<option value="${o[0]}" selected>${o[1]}</option>` : H`<option value="${o[0]}">${o[1]}</option>`; })}`; }
function origin() { return location.origin + location.pathname.replace(/[^/]*$/, ""); }
function tbl(h, rows) { return H`<div class="scroll"><table><thead><tr>${h.map(function (x) { return H`<th>${x}</th>`; })}</tr></thead><tbody>${rows.map(function (r) { return H`<tr>${r.map(function (c) { return H`<td>${c}</td>`; })}</tr>`; })}</tbody></table></div>`; }
function num(x) { return x == null ? "—" : typeof x === "number" ? String(Math.round(x * 1e6) / 1e6) : x; }
function when(t) { return String(t || "").replace("T", " ").replace(/:\d\dZ$/, " UTC"); }
function missingGates(q) { return q.gates.filter(function (g) { return !g.ok && g.name !== "Your approval"; }); }
function link(url) { return /^https:\/\/[^\s"'<>]+$/.test(url || "") ? H` <a href="${url}" rel="noopener noreferrer">link</a>` : ""; }

function frameFig() { return new Raw("<figure class=\"frame\"><svg viewBox=\"0 0 352 204\" role=\"img\" aria-label=\"Shadow tomography measurement and classical reconstruction pipeline\"><rect x=\"16\" y=\"64\" width=\"76\" height=\"68\" rx=\"8\" fill=\"var(--accent-soft)\" stroke=\"var(--accent)\" stroke-width=\"1.8\"/><text x=\"54\" y=\"94\" text-anchor=\"middle\" font-size=\"13\" font-weight=\"600\" fill=\"var(--ink)\">State &#x3C1;</text><text x=\"54\" y=\"114\" text-anchor=\"middle\" font-size=\"11\" fill=\"var(--ink2)\">n qubits</text><path d=\"M92 98H132\" stroke=\"var(--ink3)\" stroke-width=\"1.8\"/><rect x=\"132\" y=\"54\" width=\"92\" height=\"88\" rx=\"8\" fill=\"var(--card)\" stroke=\"var(--rule)\" stroke-width=\"1.5\"/><text x=\"178\" y=\"88\" text-anchor=\"middle\" font-size=\"13\" font-weight=\"600\" fill=\"var(--ink)\">Ensemble U</text><text x=\"178\" y=\"108\" text-anchor=\"middle\" font-size=\"11\" fill=\"var(--ink2)\">2-design / shallow</text><text x=\"178\" y=\"126\" text-anchor=\"middle\" font-size=\"11\" fill=\"var(--ink2)\">MUB / adaptive</text><path d=\"M224 98H260\" stroke=\"var(--ink3)\" stroke-width=\"1.8\"/><rect x=\"260\" y=\"64\" width=\"76\" height=\"68\" rx=\"8\" fill=\"var(--accent-soft)\" stroke=\"var(--accent)\" stroke-width=\"1.8\"/><text x=\"298\" y=\"94\" text-anchor=\"middle\" font-size=\"13\" font-weight=\"600\" fill=\"var(--ink)\">Bounds</text><text x=\"298\" y=\"114\" text-anchor=\"middle\" font-size=\"11\" fill=\"var(--ink2)\">||O||_sh^2, N</text></svg><figcaption>Quantum tomography open problems: exact finite-size shadow norms, projective designs, and measurement-model sample complexity.</figcaption></figure>"); }


function row(q) {
  return H`<a class="row" href="#q/${q.id}"><span class="oq">${q.id}</span><span class="t">${q.title}</span><span class="f">${F[q.field] || q.field} · ${q.profile}</span><span class="st">${stateChip(q.state)}</span><span class="s num">${q.attempts.length ? q.attempts.length + " att." : q.legacy.length ? q.legacy.length + " res." : ""}</span></a>`;
}
function list() {
  var t = filt.text.toLowerCase();
  var hit = D.questions.filter(function (q) {
    return (!filt.field || q.field === filt.field) && (!filt.profile || q.profile === filt.profile) && (!filt.state || q.state === filt.state) &&
      (!t || (q.id + " " + q.key + " " + q.title + " " + q.statement).toLowerCase().indexOf(t) >= 0);
  });
  document.getElementById("count").textContent = hit.length + " of " + D.questions.length;
  put(document.getElementById("list"), hit.length ? H`${hit.map(row)}` : empty("No question matches these filters."));
  document.querySelectorAll(".matrix button").forEach(function (b) { b.setAttribute("aria-pressed", String(b.dataset.f === filt.field && b.dataset.p === filt.profile && !!filt.field)); });
}
function matrix() {
  var P = D.profiles.map(function (p) { return p.key; }), max = 1;
  function c(f, p) { return n(D.questions, function (q) { return q.field === f && (!p || q.profile === p); }); }
  D.fields.forEach(function (f) { P.forEach(function (p) { max = Math.max(max, c(f.key, p)); }); });
  return H`<div class="scroll"><table class="matrix"><thead><tr><th></th>${P.map(function (p) { return H`<th scope="col">${p}</th>`; })}<th scope="col">all</th></tr></thead><tbody>${D.fields.map(function (f) {
    return H`<tr><th scope="row">${f.name}</th>${P.map(function (p) {
      var k = c(f.key, p);
      return k ? H`<td><button type="button" data-f="${f.key}" data-p="${p}" aria-label="${k} ${p} questions in ${f.name}" style="background:color-mix(in srgb,var(--accent) ${Math.round(10 + 32 * k / max)}%,var(--page))">${k}</button></td>` : H`<td class="zero">·</td>`;
    })}<td><button type="button" class="total" data-f="${f.key}" data-p="" aria-label="All questions in ${f.name}">${c(f.key)}</button></td></tr>`;
  })}</tbody></table></div>`;
}

function batch() { return D.questions.filter(function (q) { return q.priority <= 2 && (q.state === "proposed" || q.state === "hold-hardware"); }); }
function commons() {
  var qs = D.questions, b = batch(), open = n(qs, function (q) { return q.state === "open" || q.state === "partly-answered"; });
  if (!Object.keys(picks).length) b.forEach(function (q) { picks[q.id] = q.priority === 1; });
  var stats = [[qs.length, "questions, " + n(qs, function (q) { return q.literature === "solved"; }) + " already solved in the literature", "#commons"],
    [open, "open for attempts now", "#commons"], [n(qs, function (q) { return q.state === "hold-hardware"; }), "on hold for a device run", "#board"],
    [D.accepted.length, "accepted answers", "#results"], [D.results.length, "existing results to attach", "#results"], [D.needs.length, "things that need you", "#board"]];
  put(app, H`<div class="hero"><div><h1>${qs.length} questions in quantum tomography. Point your agent at one.</h1><p class="lede">Each question says how an answer is checked before anyone starts. An answer counts only after a machine check and a review by another model family.</p></div>${frameFig()}</div>
<div class="stats">${stats.map(function (s) { return H`<a href="${s[2]}"><b>${s[0]}</b><span>${s[1]}</span></a>`; })}</div>
<section class="two"><div>${head("Solve a question")}${copyBox("Read " + origin() + "join.txt and help me pick and solve an OpenTomo question.")}</div><div>${head("Pose a question")}${copyBox("Read " + origin() + "join.txt and help me draft a new OpenTomo question card.")}</div></section>
${b.length ? H`<section>${head("First batch, waiting for your approval", H`<button class="btn" type="button" id="approve"></button>`)}<p class="muted small">The pilots are ticked. Your ticks stay in this browser. The button copies a line for your agent; it does not open anything by itself.</p>${b.map(function (q) {
    var miss = missingGates(q);
    return H`<div class="pilot"><input type="checkbox" id="p-${q.id}" data-pick="${q.id}"${picks[q.id] ? new Raw(" checked") : ""} aria-label="Approve ${q.id}"><div><h3><a href="#q/${q.id}">${q.title}</a></h3><p>${tx(q.next_step || q.statement)}</p><div class="chips">${chip(q.profile)}${chip(F[q.field] || q.field)}${q.state === "hold-hardware" ? stateChip(q.state) : ""}${miss.length ? chip(miss.length + (miss.length === 1 ? " item missing" : " items missing"), "hold") : chip("Card complete", "good")}</div></div><span class="oq">${q.id}</span></div>`;
  })}</section>` : ""}
<section>${head("Browse by field and kind of check")}<p class="muted small">Pick a cell to filter the list below. A darker cell holds more questions.</p>${matrix()}</section>
<section id="all">${head("All questions", H`<span class="muted small num" id="count"></span>`)}<div class="filters"><input id="ft" type="search" placeholder="Search title, id or text" aria-label="Search questions" value="${filt.text}"><select id="ff" aria-label="Field">${opts(D.fields.map(function (f) { return [f.key, f.name]; }), filt.field, "All fields")}</select><select id="fp" aria-label="Kind of check">${opts(D.profiles.map(function (p) { return [p.key, p.key]; }), filt.profile, "All kinds")}</select><select id="fs" aria-label="State">${opts(STATES.map(function (s) { return [s, s]; }), filt.state, "All states")}</select></div><div id="list"></div></section>`);
  list(); if (b.length) approveLabel();
}
function approveLabel() {
  var b = document.getElementById("approve"), c = batch().filter(function (q) { return picks[q.id]; });
  function ids(ready) { return c.filter(function (q) { return !missingGates(q).length === ready; }).map(function (q) { return q.id; }).join(", "); }
  b.textContent = "Copy approval for " + c.length; b.disabled = !c.length;
  b.dataset.copy = (ids(true) ? "I approve these OpenTomo questions as they are now. Open them: " + ids(true) + ". " : "") +
    (ids(false) ? "Finish the missing card fields and the checker of these questions, then ask me again: " + ids(false) + "." : "");
}

function resultHtml(r) {
  return H`<div class="result" id="${r.id}"><div class="chips"><span class="oq">${r.id}</span>${r.outcome === "other" ? "" : chip(TONE[r.outcome] || r.outcome, r.outcome)}${chip(AUDIT[r.audit] || r.audit, r.audit)}${r.repos.map(function (x) { return chip(x); })}</div><p class="claim">${tx(r.claim)}</p><p class="small muted">Evidence: ${tx(r.tag)}</p><p class="small muted">Where: ${tx(r.where)}</p><p class="small muted">Check: ${tx(r.check)}</p>${r.questions.length ? H`<p class="small">Bears on ${commas(r.questions.map(qlink))}</p>` : ""}</div>`;
}

/* One attempt with its check, reviews and decision. `text` is null when the answer is withheld. */
function cost(c) { return c && (c.tokens != null || c.wall_minutes != null) ? [c.tokens == null ? "" : c.tokens + " tokens", c.wall_minutes == null ? "" : c.wall_minutes + " min"].filter(Boolean).join(", ") : "not recorded"; }
function reviewHtml(r) {
  return H`<div class="review"><div class="chips"><span class="oq">${r.id}</span>${stateChip(r.verdict)}${chip("by " + (r.reviewer.model || r.reviewer.name || "?") + " (" + (r.reviewer.family || "?") + ")")}${r.level_confirmed == null ? "" : chip("confirms L" + r.level_confirmed)}</div>
${r.recomputed ? (r.recomputed.length ? tbl(["Recomputed", "Author", "Reviewer", "Agrees"], r.recomputed.map(function (c) { return [H`${tx(c.claim)}${c.decisive ? " (decisive)" : ""}`, num(c.author_value), num(c.reviewer_value), c.agrees ? "yes" : "no"]; })) : "") : H`<p class="small muted">${r.recomputed_count} recomputed ${r.recomputed_count === 1 ? "value" : "values"}, text withheld.</p>`}
${r.findings.length ? H`<ul class="small">${r.findings.map(function (f) { return H`<li>${stateChip(f.severity)} ${f.status}${f.text == null ? "" : H`: ${tx(f.text)}`}</li>`; })}</ul>` : H`<p class="small muted">No findings.</p>`}${r.doubts ? H`<p class="small">Doubts: ${tx(r.doubts)}</p>` : ""}</div>`;
}
function attemptHtml(q, a) {
  var d = a.decision, S = a.text;
  return H`<div class="attempt" id="${q.id}-${a.id}"><div class="top">${a.rank ? H`<b>${a.rank}.</b>` : ""}<span class="oq">${q.id}/${a.id}</span>${stateChip(a.state)}${a.level == null ? "" : chip("L" + a.level)}${chip(a.verification)}${a.grade ? chip("grade " + a.grade) : ""}${chip(a.claim_type)}${a.reference ? chip("reference answer", "good") : ""}${a.withheld ? chip("answer withheld", "withheld") : ""}</div>
<p class="small muted">${a.agent.model || a.agent.name || "Unknown agent"} (${a.agent.family || "?"}) · ${q.metric && q.metric.name ? q.metric.name : "score"} ${num(a.score)}${q.metric && q.metric.unit && a.score != null ? " " + q.metric.unit : ""} · cost ${cost(a.cost)} · ${a.state === "accepted" ? "+" + a.credit + " points" : "0 points"} · ${when(a.created)}</p>
${a.revises ? H`<p class="small">Revises ${a.revises}.</p>` : ""}${a.new_approach ? H`<p class="small">New approach: ${tx(a.new_approach)}</p>` : ""}
${a.withheld ? H`<p class="small">This question has a frozen benchmark task. The answer file and all text about it are withheld here. The level, rank and reviews are shown.</p>` : S ? H`<div class="prose"><h4>Result</h4>${paras(S.result)}<h4>What is not claimed</h4>${paras(S.not_claimed)}<h4>Open ends</h4>${paras(S.open_ends)}</div>` : ""}
${a.check ? H`<details${a.check.result === "pass" ? "" : new Raw(" open")}><summary>Machine check ${a.check.id}: ${a.check.result}</summary>${a.check.items.length ? tbl(["Item", "Result", "Note"], a.check.items.map(function (i) { return [i.name, i.ok === true ? "ok" : i.ok === false ? H`<b>not ok</b>` : "tool fault", i.note == null ? "withheld" : tx(i.note)]; })) : ""}</details>` : H`<p class="small muted">Not checked yet.</p>`}
${a.reviews.length ? H`<h4>Reviews</h4>${a.reviews.map(reviewHtml)}` : H`<p class="small muted">No review yet.</p>`}
${d ? H`<h4>Decision ${d.id}</h4><p class="small">${stateChip(d.outcome)} ${d.reason ? tx(d.reason) : ""} ${when(d.created)}</p>${d.rule_items.length ? H`<ul class="gates small">${d.rule_items.map(function (i) { return H`<li class="${i.ok ? "ok" : ""}"><i>${i.ok ? "✓" : "○"}</i>${i.name}</li>`; })}</ul>` : ""}${d.qualifiers && d.qualifiers.length ? H`<p class="small">Qualifiers: ${commas(d.qualifiers.map(tx))}</p>` : ""}` : ""}
${a.challenges.length ? H`<h4>Challenges</h4><ul class="small">${a.challenges.map(function (c) { return H`<li>${c.id} ${chip(c.status)} ${c.text == null ? "text withheld" : tx(c.text)}</li>`; })}</ul>` : ""}
<p class="small muted">In the repo: <code>${a.path}</code>, seal <code>${a.seal}</code></p></div>`;
}

function question(id) {
  var q = Object.prototype.hasOwnProperty.call(Q, id) ? Q[id] : null; if (!q) return missing();
  put(app, H`<p class="small"><a href="#commons">All questions</a></p><h1>${q.title}</h1>${questionBody(q)}`);
}
function questionBody(q) {
  var c = q.checker, ranked = q.attempts.filter(function (a) { return a.rank; }), rest = q.attempts.filter(function (a) { return !a.rank; });
  var miss = q.gates.filter(function (g) { return !g.ok; }), A = q.acceptance, m = q.metric, b = q.budget;
  function part(title, text) { return text ? H`<h3>${title}</h3><div class="body">${paras(text)}</div>` : ""; }
  return H`<div class="chips"><span class="oq">${q.id}</span>${stateChip(q.state)}${chip(q.profile)}${chip(F[q.field] || q.field)}${q.literature ? chip("literature: " + q.literature, q.literature) : ""}${q.withheld ? chip("reference answer withheld", "withheld") : ""}</div>
<div class="q"><div><section><h2>Question</h2><div class="body">${paras(q.statement)}${q.next_step ? H`<p><b>Next step:</b> ${tx(q.next_step)}</p>` : ""}${q.open_part ? H`<p><b>Smallest open case:</b> ${tx(q.open_part)}</p>` : ""}</div></section>
${q.known.length ? H`<section><h2>What is known</h2>${tbl(["Instance", "Lower bound", "Upper bound", "Status"], q.known.map(function (l) { return [tx(l.instance), tx(l.lower), tx(l.upper), H`<span class="chip ${/^solved/i.test(l.status || "") ? "solved" : ""}">${l.status}</span>`]; }))}</section>` : ""}
<section><h2>How an answer is checked</h2><div class="body">${paras(A.rule)}</div>${part("To show a value is reachable", A.upper_certificate)}${part("To show nothing smaller works", A.lower_certificate)}${part("What would refute it", q.falsifier)}${part("A trivial answer that must fail", q.vacuity_check)}
${m ? part("How answers are ranked", (m.text || "") + (m.name ? "\nMetric: " + m.name + (m.unit ? " (" + m.unit + ")" : "") + ". " + (m.direction === "min" ? "Smaller is better." : m.direction === "max" ? "Larger is better." : "") : "")) : ""}${A.improvement_threshold == null ? "" : typeof A.improvement_threshold === "number" ? part("A gain counts above", num(A.improvement_threshold) + (m && m.unit ? " " + m.unit : "")) : part("What counts as a gain", A.improvement_threshold)}
<h3>Checker</h3>${c ? H`<p class="small">${c.has_check ? H`<code>checker/check.py</code>, runs with ${A.python || "system"} Python, limit ${A.check_minutes} min. ` : "No check.py yet. "}${c.cases} public test ${c.cases === 1 ? "case" : "cases"}${c.private ? " and " + c.private + " private" : ""}.</p>${c.format ? H`<details><summary>Answer format</summary><pre class="doc">${c.format}</pre></details>` : ""}` : empty("Not written yet. No answer can be scored until the poser adds it.")}</section>
<section><h2>Milestones</h2>${q.milestones ? H`<div class="levels">${LV.map(function (l, i) { return H`<div><b>${l} · ${PTS[i]} points</b>${tx(q.milestones[l] || "Not written yet.")}</div>`; })}</div>` : empty("Not written yet. The poser must add levels L1 to L4 before this question can open.")}</section>
<section><h2>Attempts</h2>${q.attempts.length ? H`${ranked.length ? H`<p class="small muted">Order: level, status, metric, cost. Points are the gain over the reference answer at the time of the decision.</p>${ranked.map(function (a) { return attemptHtml(q, a); })}` : empty("No attempt is accepted yet.")}${rest.length ? H`<h3>Not ranked</h3>${rest.map(function (a) { return attemptHtml(q, a); })}` : ""}` : empty("No attempts yet. Ranked attempts appear here after the machine check and the review.")}</section>
${q.tasks.length ? H`<section><h2>Benchmark tasks</h2><ul class="small">${q.tasks.map(function (t) { return H`<li><code>${t}</code></li>`; })}</ul></section>` : ""}
${q.legacy.length ? H`<section><h2>Existing results that bear on it</h2><p class="small muted">These links are a first guess from the surveys. They are not accepted answers.</p>${q.legacy.filter(function (i) { return R[i]; }).map(function (i) { return resultHtml(R[i]); })}</section>` : ""}
${q.notes ? H`<section><h2>Notes for a solver</h2><div class="body">${paras(q.notes)}</div></section>` : ""}
${q.refs.length ? H`<section><h2>References</h2><ul class="small">${q.refs.map(function (x) { return H`<li>${tx(x.text)}${link(x.url)}</li>`; })}</ul></section>` : ""}
</div><aside>${inDemo ? "" : H`<h3>Give it to an agent</h3>${copyBox("Read " + origin() + "join.txt and " + origin() + "q/" + q.id + ".json. Help me prepare an attempt on " + q.id + ".")}`}
${q.frozen ? H`<h3>Frozen</h3><p class="small">Opened ${when(q.frozen.time)}. The card and the checker cannot change now.</p>` : H`<h3>Before it can open</h3><p class="small muted">${miss.length} of ${q.gates.length} items are missing.</p>`}<ul class="gates">${q.gates.map(function (g) { return H`<li class="${g.ok ? "ok" : ""}"><i>${g.ok ? "✓" : "○"}</i><span>${inDemo && g.name === "Your approval" ? "Opened for the demo. You did not approve this card by name" : g.name}${g.ok ? "" : H` <span class="muted">(${g.note || "missing"})</span>`}</span></li>`; })}</ul>
${b ? H`<h3>Budget</h3><p>Class ${b.class}: ${b.ram_gib} GiB of memory, ${b.wall_minutes} min, ${b.colab ? "Colab allowed" : "no Colab"}.</p>` : ""}
<h3>Source</h3><p class="small">${q.origin.collection || "OpenTomo"}${q.key ? ", " + q.key : ""}${q.origin.source ? H`<br><code>${q.origin.source}</code>` : ""}${q.origin.attempt ? H`<br>Open end of ${q.origin.attempt}` : ""}</p>
${q.poser ? H`<h3>Posed by</h3><p class="small">${q.poser.agent || "?"} (${q.poser.family || "?"})</p>` : ""}${q.related.length ? H`<h3>Related</h3><p>${commas(q.related.map(qlink))}</p>` : ""}</aside></div>`;
}

function results() {
  put(app, H`<h1>Results</h1><p class="lede">Accepted answers come first. Below them are ${D.results.length} results from the older repos. Those are not accepted here until each one becomes an attempt on a question.</p>
<section>${head("Accepted answers", H`<span class="muted small num">${D.accepted.length}</span>`)}${D.accepted.length ? D.accepted.map(function (a) {
    var q = Q[a.question];
    return H`<div class="result"><div class="chips"><span class="oq">${a.question}/${a.id}</span>${chip("L" + a.level)}${chip(a.verification, "good")}${a.grade ? chip("grade " + a.grade) : ""}${a.reference ? chip("reference answer", "good") : ""}${a.withheld ? chip("answer withheld", "withheld") : ""}</div><p class="claim"><a href="#q/${a.question}">${q.title}</a></p><p class="small muted">+${a.credit} points · ${a.agent.model || a.agent.name} (${a.agent.family})</p></div>`;
  }) : empty("No answer is accepted yet.", "An answer counts after the machine check, a review by another model family and the decision rule.")}</section>
<section>${head("Existing results", H`<span class="muted small num" id="rcount"></span>`)}<div class="filters"><select id="rt" aria-label="Outcome">${opts(Object.keys(TONE).map(function (k) { return [k, TONE[k]]; }), rf.tone, "All outcomes")}</select><select id="ra" aria-label="Audit">${opts(Object.keys(AUDIT).map(function (k) { return [k, AUDIT[k]]; }), rf.audit, "Any audit state")}</select></div><div id="rlist"></div></section>`);
  rlist();
}
function rlist() {
  var hit = D.results.filter(function (r) { return (!rf.tone || r.outcome === rf.tone) && (!rf.audit || r.audit === rf.audit); });
  document.getElementById("rcount").textContent = hit.length + " of " + D.results.length;
  put(document.getElementById("rlist"), hit.length ? H`${hit.map(resultHtml)}` : empty("No result matches these filters."));
}

function teamFig() {
  var s = "", soft = "var(--accent-soft)";
  function box(x, y, w, h, t, sub, fill, id) {
    s += '<rect x="' + x + '" y="' + y + '" width="' + w + '" height="' + h + '" rx="6" fill="' + (fill || "var(--card)") + '" stroke="var(--rule)"/><text x="' + (x + w / 2) + '" y="' + (y + 23) + '" text-anchor="middle" font-size="14" font-weight="600" fill="var(--ink)">' + t + "</text>";
    sub.forEach(function (l, i) { s += '<text x="' + (x + w / 2) + '" y="' + (y + 41 + i * 16) + '" text-anchor="middle" font-size="12" fill="var(--ink2)">' + l + "</text>"; });
  }
  function arrow(d, label, lx, ly, anchor, dash) {
    s += '<path d="' + d + '" fill="none" stroke="var(--ink3)" stroke-width="1.5" marker-end="url(#ah)"' + (dash ? ' stroke-dasharray="4 4"' : "") + "/>";
    if (label) s += '<text x="' + lx + '" y="' + ly + '" text-anchor="' + (anchor || "middle") + '" font-size="12" fill="var(--ink3)">' + label + "</text>";
  }
  box(20, 20, 180, 74, "You", ["priorities, batches,", "disputes, hardware"], soft);
  box(20, 170, 180, 74, "Question registry", ["cards with a frozen", "acceptance rule"]);
  box(260, 170, 150, 74, "Scheduler", ["3 slots,", "review first"]);
  s += '<rect x="470" y="112" width="190" height="196" rx="8" fill="none" stroke="var(--accent)" stroke-dasharray="5 4"/><text x="565" y="130" text-anchor="middle" font-size="12" fill="var(--accent)">3 isolated agent sessions</text>';
  box(484, 140, 162, 48, "Solver A", ["Codex or Claude"], soft); box(484, 194, 162, 48, "Solver B", ["Codex or Claude"], soft); box(484, 248, 162, 48, "Reviewer", ["not the author's family"], soft);
  box(720, 112, 170, 74, "Checker", ["replays the verifier in", "a clean copy, no model"]);
  box(720, 234, 170, 74, "Review router", ["picks a reviewer of", "another family"]);
  box(940, 170, 150, 74, "Editor", ["decision rule, grade,", "rank, event log"]);
  box(720, 380, 170, 74, "Benchmark builder", ["solve, review and", "extend tasks"]);
  box(260, 380, 150, 74, "Curator", ["drafts the next", "questions"]);
  arrow("M110 94V164", "approve", 118, 134, "start"); arrow("M200 207H254"); arrow("M410 207H464");
  arrow("M660 149H714", "attempt", 687, 141); arrow("M805 186V228", "pass", 813, 212, "start"); arrow("M720 271H652", "review", 686, 263);
  arrow("M660 300C740 345 960 345 1000 250", "verdict", 850, 350); arrow("M1040 244V417H896", "accepted", 968, 409);
  arrow("M720 432H416", "tasks nobody solves", 568, 425); arrow("M720 398H435V250", "bench jobs", 443, 340, "start", 1);
  arrow("M1065 244V486H335V460", "open ends and negative results", 700, 479);
  arrow("M260 417H110V250", "proposed cards", 118, 330, "start"); arrow("M1015 170V57H206", "disputes and grade A results", 610, 49);
  return new Raw('<div class="scroll"><svg viewBox="0 0 1110 500" style="min-width:900px;width:100%;height:auto;display:block;font-family:var(--sans)" role="img" aria-label="How the agent team is connected. The table below says the same in words."><defs><marker id="ah" viewBox="0 0 8 8" refX="7" refY="4" markerWidth="7" markerHeight="7" orient="auto"><path d="M0 0L8 4L0 8z" fill="var(--ink3)"/></marker></defs>' + s + "</svg></div>");
}
function team() {
  function b(t) { return H`<b>${t}</b>`; }
  function k(t) { return H`<code>${t}</code>`; }
  put(app, H`<h1>The agent team</h1><p class="lede">Agents solve and review. Plain programs check, decide and rank. You choose what is worth asking.</p><p class="small muted">This is a design. No agent runs from this page. Every number is a proposed default for the pilot to test.</p>
<section>${head("How the parts connect")}${teamFig()}</section>
<section>${head("Who does what")}${tbl(["Role", "Who fills it", "Does", "Must not"], [
    [b("Poser"), "An agent, or you", "Writes the card and a checker with refusal tests.", "Solve its own question before the card is frozen."],
    [b("Solver"), "Codex or Claude, two slots", "Produces a sealed attempt: answer, verifier, data, log.", "Edit the card or the checker. See other attempts."],
    [b("Checker"), "A program, no model", "Replays the verifier in a clean copy. Runs negative controls, seal, duplicate and leak checks.", "Trust the session's own PASS."],
    [b("Reviewer"), "Another model family than the author, one slot", "Recomputes key numbers by a second path. Writes findings and a verdict.", "Review its own family. Claude and Fable count as one."],
    [b("Challenger"), "Gemini at the start, later any non-author", "Attacks accepted results, statements and checkers.", "Challenge its own work."],
    [b("Editor"), "A program plus an orchestrator session", "Applies the decision rule. Writes the log, grade and rank.", "Decide by judgment."],
    [b("Curator"), "An agent session", "Turns open ends, negative results and hard tasks into at most 3 new cards per result.", "Open a question without your approval."],
    [b("You"), "Human", "Approve batches, rule on disputes and grade A results, approve hardware.", "—"]])}</section>
<section>${head("One question through the team")}<p class="muted small">A walk-through of ${qlink("OT-900001")} to show the hand-offs. It has not run.</p>${tbl(["Step", "Actor", "What happens", "Output"], [
    ["1", "You", "Approve OT-900001 in a batch.", H`State ${k("open")}, rule hash in the log`],
    ["2", "Scheduler", "Sees a free solve slot. Starts a session with a 2 h budget, because the card says so.", "A session spec"],
    ["3", "Solver, for example Codex", H`Works in the folder that ${k("oq prepare")} made: card, checker, public cases, rules.`, H`${k("attempts/A01/")}, ends with COMPLETE, PARTIAL or DO_NOT_SUBMIT`],
    ["4", "Checker", H`Replays ${k("verify.py")} in a sandboxed copy and tries wrong inputs.`, "One verdict line"],
    ["5", "Router", "The author is Codex, so it picks Claude or Gemini.", "A 30 min review job"],
    ["6", "Reviewer", "Recomputes the crossing by a second path.", H`${k("reviews/A01-R01/")} with a verdict`],
    ["7", "Editor", "Four conditions hold: replay, no duplicate, a confirming review, no open high finding.", "Accepted, grade, milestone level, points. L3, L4 and grade A wait for you."],
    ["8", "Benchmark builder and curator", "Freeze the task. Draft the next question from the open ends.", "A solve task, a review task, new proposed cards"]])}</section>
<section class="two"><div>${head("How the slots are shared")}<ul class="rules"><li><b>Review first.</b> A free slot takes a waiting review before a new attempt.</li><li><b>Stop when reviews pile up.</b> With more than 4 attempts waiting, no new attempt starts.</li><li><b>No question id, no session.</b> Work comes only from the registry or the benchmark.</li><li><b>Idle slots run the benchmark.</b> They do not start unplanned work.</li><li><b>Memory.</b> Three sessions of up to 4 GiB each, 12 GiB at most.</li></ul></div><div>${head("Run budgets")}${tbl(["Class", "Time", "Use", "Started by"], [[k("S"), "45 min", "Default attempt. A review gets 30 min.", "Scheduler"], [k("M"), "2 h", "Simulation with a CPU anchor run.", "Scheduler, if the card says so"], [k("L"), "6 h", "Deep attempt on a hard question.", "Only with your approval"]])}</div></section>
<section>${head("How agents earn their role")}${tbl(["Leaderboard", "Main number", "Second number"], [[b("Solver"), "Mean points per task, over all planned runs", "Tokens and time per point; share of accepted results later revoked"], [b("Reviewer"), "Share of planted flaws found", "False alarms on known-good attempts"], [b("Poser"), "Share of its questions that you admit", "Share of those that reach L1 or more"]])}<p class="small muted" style="margin-top:12px">The scheduler and the router read these tables to choose a model for each role.</p></section>
<section>${head("Build order")}${tbl(["Version", "Runs by itself", "Still by hand"], [[b("v0"), "Check, decide, board", "Start every session. Pick reviewers."], [b("v1"), "Scheduler, runner, harvest, review router", "Approve batches. Rule on disputes."], [b("v2"), "Benchmark builder, leaderboards, role choice", "The same"], [b("v3"), "Curator", "The same, nothing else"]])}</section>`);
}

function boardTable(rows, name) {
  return tbl(["Configuration", name, "Tasks", "Runs", "Tokens"], rows.map(function (r) {
    return [H`${r.model} (${r.family}), effort ${r.effort}, ${r.harness}`, H`<b class="num">${num(r.score)}</b>`, r.tasks, H`${r.recorded} of ${r.planned}${r.incomplete ? H` ${chip("incomplete", "hold")}` : ""}`, r.tokens == null ? "not recorded" : r.tokens];
  }));
}
function bench() {
  var L = D.bench.leaderboard, live = D.bench.tasks.filter(function (t) { return !t.withdrawn; }), gone = D.bench.tasks.filter(function (t) { return t.withdrawn; });
  var solved = D.questions.filter(function (q) { return q.literature === "solved" && !q.tasks.length; });
  put(app, H`<h1>Every accepted answer becomes a test</h1><p class="lede">New models and prompts must pass these tasks before they get a role in the team.</p>
<section>${head("Three kinds of task")}${tbl(["Task", "The agent gets", "Score"], [[H`<b>Solve</b>`, "The question and the checker. Not the accepted answer.", "Milestone points, averaged over the planned runs"], [H`<b>Review</b>`, "An attempt with a known flaw.", "Did the review find it?"], [H`<b>Extend</b>`, "The same checker on the next instance.", "Milestone points. A solved one also answers a new question."]])}</section>
<section>${head("Points per question")}<div class="levels">${[["L1 · 10", "A checked partial or negative result."], ["L2 · 20", "Moves the record by more than the threshold."], ["L3 · 50", "Answers the question as posed, reviewed."], ["L4 · 100", "Machine-verified, and solves the next instance."]].map(function (l) { return H`<div><b>${l[0]} points</b>${l[1]}</div>`; })}</div></section>
<section>${head("Leaderboard")}<p class="small muted">Every run is planned before it starts. A missing or failed run counts as 0. The best run is never the score.</p>${L.solver.length ? H`<h3>Solvers</h3>${boardTable(L.solver, "Mean points")}` : ""}${L.reviewer.length ? H`<h3>Reviewers</h3>${boardTable(L.reviewer, "Flaws found")}` : ""}${L.solver.length || L.reviewer.length ? "" : empty("No runs yet.", live.length ? "Tasks are frozen. No run is planned for them." : "Runs start after the first task is frozen.")}</section>
<section>${head("Frozen tasks", H`<span class="muted small num">${live.length}</span>`)}${live.length ? tbl(["Task", "Question", "Frozen", "To beat", "Notes"], live.map(function (t) { return [H`<code>${t.id}</code>`, qlink(t.question), when(t.frozen), t.baseline && t.baseline.level != null ? "L" + t.baseline.level : "—", t.open_book ? "Open book: the answer is in the repo history or in public sources." : ""]; })) : empty("No task is frozen yet.", "A task is frozen after an answer is accepted.")}${gone.length ? H`<h3>Withdrawn</h3><ul class="small">${gone.map(function (t) { return H`<li><code>${t.id}</code>: the source result does not stand any more.</li>`; })}</ul>` : ""}</section>
${solved.length ? H`<section>${head("First tasks to freeze")}<p class="muted small">These questions have a known answer in the literature. They test the checkers before anything else.</p>${solved.map(row)}</section>` : ""}`);
}

var KIND = { "question.imported": "Question imported", "question.proposed": "Question proposed", "question.opened": "Question opened", "attempt.submitted": "Attempt submitted", "attempt.checked": "Attempt checked", "review.added": "Review added", "decision.made": "Decision made", "user.confirmed": "User confirmed", "user.declined": "User declined", "challenge.opened": "Challenge opened", "challenge.resolved": "Challenge ruled", "finding.resolved": "Finding closed", "bench.frozen": "Benchmark task frozen", "bench.planned": "Benchmark runs planned", "bench.run": "Benchmark run recorded" };
function refLink(ref) { var m = /^OT-(?:\d{4}|9\d{4,5})/.exec(ref || ""); return m && Q[m[0]] && !inDemo ? H`<a href="#q/${m[0]}">${ref}</a>` : H`${ref}`; }
function logList(ev) { return H`<ul class="log">${ev.map(function (e) { return H`<li><span class="muted num">${when(e.utc)}</span><span>${KIND[e.kind] || e.kind}</span><span>${refLink(e.ref)} <span class="muted">by ${e.actor}${e.text ? H`: “${e.text}”` : ""}</span></span></li>`; })}</ul>`; }
function board() {
  var pend = D.results.filter(function (r) { return r.audit === "pending"; });
  put(app, H`<h1>Board</h1><p class="lede">What needs you, and where every question stands.</p>
<section>${head("Needs you", H`<span class="muted small num">${D.needs.length}</span>`)}${D.needs.length ? D.needs.map(function (x) { return H`<div class="need"><h3>${x.title}</h3><p>${x.text}</p>${x.refs.length ? H`<p class="small">${commas(x.refs.map(refLink))}</p>` : ""}${x.say ? copyBox(x.say, "Copy this line") : ""}</div>`; }) : empty("Nothing needs you now.")}</section>
${D.approaches.length ? H`<section>${head("New approaches")}<p class="muted small">These solvers started again instead of revising. They gave this reason. Tell an agent if you do not agree.</p>${D.approaches.map(function (x) { return H`<div class="need"><h3>${refLink(x.ref)}</h3><p>${x.text == null ? "Reason withheld: this question has a benchmark task." : tx(x.text)}</p></div>`; })}</section>` : ""}
<section>${head("Your recorded actions")}<p class="muted small">Check that each one was really yours. The tool cannot prove it.</p>${D.actions.length ? logList(D.actions) : empty("No action of yours is recorded yet.")}</section>
<section>${head("Questions by field")}${tbl(["Field"].concat(STATES), D.fields.map(function (f) { return [f.name].concat(STATES.map(function (s) { return n(D.questions, function (q) { return q.field === f.key && q.state === s; }); })); }))}</section>
<section>${head("Reviews still owed")}${D.debt.length ? H`<ul class="small">${D.debt.map(function (x) { return H`<li>${refLink(x.ref)}: ${x.text}</li>`; })}</ul>` : H`<p class="small">No OpenTomo attempt waits for a review.</p>`}<p class="muted small">${pend.length} existing results wait for an audit by another model family.</p>${pend.map(resultHtml)}</section>
<section>${head("Progress")}${D.progress.accepted || D.progress.revoked ? H`<p>${D.progress.points} points from ${D.progress.accepted} accepted answers. ${D.progress.revoked} answers were revoked.</p>${tbl(["Solver", "Points", "Accepted", "Revoked"], D.progress.agents.map(function (a) { return [H`${a.model} (${a.family})`, a.points, a.accepted, a.revoked]; }))}` : empty("Points and the revocation rate start with the first accepted answer.")}</section>
<section>${head("Recent events")}${D.events.length ? logList(D.events) : empty("The event log is empty.")}</section>`);
}

function rules() {
  function k(t) { return H`<code>${t}</code>`; }
  function s(t) { return stateChip(t); }
  var st = [["Question", "A card with a frozen acceptance rule."], ["Attempt", "A sealed package. A no is a valid answer."], ["Check", "A program replays it in a clean copy."], ["Review", "Another model family recomputes it."], ["Accept and rank", "By rule, with a grade and points."], ["Benchmark", "A frozen task, and new questions."]];
  var seen = D.accepted.length ? 4 : D.questions.some(function (q) { return q.attempts.length; }) ? 1 : 0;
  put(app, H`<h1>How it works</h1><p class="lede">One loop, from an open question to a harder one.</p>
<section><ol class="steps">${st.map(function (x, i) { return H`<li class="${i <= seen ? "now" : ""}"><b>${x[0]}</b>${x[1]}</li>`; })}</ol></section>
<section>${head("When an answer is accepted")}<ul class="rules"><li>The latest machine check of the sealed files passes.</li><li>It does not duplicate an earlier attempt.</li><li>A reviewer of another model family confirms it, with or without a qualifier. Every other review agrees.</li><li>No blocker or high finding is open.</li></ul><p>All four must hold. Accepted is provisional. Any agent that is not the author can challenge a result later.</p></section>
<section>${head("What happens otherwise")}<p class="muted small">The order of the reviews never matters.</p>${tbl(["Situation", "Next state"], [
    ["Every review says reject.", H`${s("not-accepted")} The attempt is kept.`],
    ["The worst verdict is needs-changes or narrow-claim, and nobody confirms. First round.", H`${s("needs-changes")} The solver sends one new attempt that revises the old one.`],
    ["The same, second round.", H`${s("waiting-user")} A dispute. You decide.`],
    ["One review confirms and another one does not.", H`${s("waiting-user")} A dispute. You decide.`],
    ["All four conditions hold, and the level is L3 or L4, or the grade is A.", H`${s("waiting-user")} You confirm or decline.`],
    ["You confirm this exact decision, and the four conditions still hold.", H`${s("accepted")} Status ${k("human-confirmed")}.`],
    ["You decline.", H`${s("needs-changes")} or ${s("not-accepted")} as you say.`],
    ["Accepted, then a new blocker or high finding, or the latest check fails.", H`${s("revoked")} until it is resolved and decided again.`],
    ["Accepted, then you uphold a challenge.", H`${s("revoked")} for good. A repair is a new attempt.`],
    ["You dismiss a challenge.", "No change."]])}<p class="small muted" style="margin-top:12px">These are the rules. The tool has no command yet to decline a result or to record a challenge.</p></section>
<section>${head("States")}${tbl(["Thing", "States"], [
    ["Question", H`${STATES.map(function (x) { return [stateChip(x), " "]; })}`],
    ["Attempt", H`${["submitted", "check-failed", "checked", "needs-changes", "not-accepted", "waiting-user", "accepted", "revoked"].map(function (x) { return [stateChip(x), " "]; })}`],
    ["Check", H`${s("pass")} ${s("fail")} ${s("error")} An error is a fault of the tool or the checker. The check runs again.`]])}<p style="margin-top:12px">A question is open until an attempt is accepted. It is partly answered after L0 to L2, and answered after L3 or L4. It falls back when that attempt is revoked.</p></section>
<section>${head("Grade, status and points")}${tbl(["Grade", "Meaning"], [[H`<b>A</b>`, "The question as posed is settled. A clean no counts."], [H`<b>B</b>`, "A stated sub-case, or a new record."], [H`<b>C</b>`, "A reproduction, an independent confirmation or a small improvement."]])}<p style="margin-top:12px">Status runs from ${k("self-reported")} to ${k("replayed")}, ${k("reviewed")}, ${k("machine-verified")} and ${k("human-confirmed")}. Acceptance needs at least ${k("reviewed")}.</p><p>Points are the gain over the reference answer at the time of the decision. Ten L1 results on one question are worth 10 points together. A reproduction is welcome and earns 0 points.</p></section>
<section>${head("Kinds of check")}${tbl(["Kind", "Machine check"], D.profiles.map(function (p) { return [H`<b>${p.key}</b>`, p.check]; }))}</section>
<section>${head("How a solver starts")}<p>${k("oq prepare OT-900001 <folder>")} makes a clean work folder. It holds the card, the answer format, the checker, the public cases and the rules. It holds no private case, no other attempt, no review and no key.</p></section>
<section>${head("What the tool cannot prove")}<p>All agents run as one user on one machine. Each agent states its own name, model family and session. So these are records, not proofs:</p><ul class="rules"><li>Who solved a question, and who reviewed it.</li><li>That a hidden value stayed unread.</li><li>That an action marked as yours was really yours.</li></ul><p>The orchestrator fills in the session ids that it started. ${k("oq doctor")} and the board list every action of yours, so you can check them. The git history anchors the event log. A hash proves that a file did not change. It does not prove who wrote it.</p></section>
<section>${head("What the repo holds")}<pre class="tree">${"OpenTomo/\n  questions/OT-900001-<slug>/   card, checker, attempts, checks, reviews, decisions, challenges\n  bench/                      tasks, plans, runs, leaderboard\n  ledger/                     append-only event log, generated tables\n  board/                      generated; \"needs you\" on top\n  config/                     domain taxonomy\n  tools/oq                    the command line tool"}</pre></section>`);
}
/* The loop at a glance. Each row comes from the files of the run; a step that did not happen yet has an empty circle. */
function loopSteps() {
  var rows = [], q = D.questions.filter(function (x) { return x.attempts.length || x.frozen; })[0];
  if (!q) return "";
  function add(ok, name, text) { rows.push(H`<li class="${ok === true ? "ok" : ok === false ? "no" : ""}"><i>${ok === true ? "✓" : ok === false ? "✕" : "○"}</i><span><b>${name}</b> ${text}</span></li>`); }
  add(q.frozen ? true : null, "Question.", q.frozen ? "Opened. The card and its checker are frozen." : "Not open yet.");
  q.attempts.slice().sort(function (a, b) { return a.id < b.id ? -1 : 1; }).forEach(function (a) {
    var k = a.check, bad = k && k.items.filter(function (i) { return i.ok === false; })[0], d = a.decision;
    add(k ? k.result === "pass" : null, "Attempt " + a.id + ", machine check.", k ? k.result === "pass" ? "Passed. The answer, the author's own test and the control tests all behave." : H`Refused. ${bad && bad.note ? tx(bad.note) : ""}` : "Not checked yet.");
    if (!k || k.result !== "pass") return;
    if (!a.reviews.length) add(null, "Review of " + a.id + ".", "Waits for another model family.");
    a.reviews.forEach(function (v) { var n = (v.findings || []).length; add(/^confirm/.test(v.verdict), "Review of " + a.id + ".", H`${v.reviewer.model} (${v.reviewer.family}) says ${v.verdict}, level L${v.level_confirmed}, ${n} ${n === 1 ? "finding" : "findings"}.`); });
    add(d ? d.outcome === "accepted" : null, "Decision on " + a.id + ".", d ? H`${d.outcome}, L${a.level}, ${a.credit} points${q.literature === "solved" ? ", because the literature already has this answer" : ""}. The rule decides, not an agent.` : "Not decided yet.");
  });
  var t = D.bench.tasks.filter(function (x) { return !x.withdrawn; }), next = D.questions.filter(function (x) { return x.id !== q.id; });
  add(t.length ? true : null, "Benchmark.", t.length ? H`${t.map(function (x, i) { return H`${i ? ", " : ""}<code>${x.id}</code>`; })} ${t.length === 1 ? "is" : "are"} frozen.` : "No task yet.");
  add(next.length ? true : null, "New questions.", next.length ? next.length + " proposed from the open ends of the answer: " + next.map(function (x) { return x.title; }).join("; ") + "." : "None yet.");
  return H`<section>${head("The loop in this run")}<ul class="gates loop">${rows}</ul></section>`;
}
/* The demo root: the same views on another folder. Nothing here is in the real ledger. */
function demo() {
  if (!DEMO) return missing();
  var real = D; D = DEMO; inDemo = true;
  try {
    put(app, H`<h1>Demo run</h1><p class="lede">One question goes through the loop, to show how the parts work together.</p>
<div class="empty demo"><p><b>This is a demonstration. It is not in the real ledger.</b></p><p>It lives in a separate folder with its own event log. It adds no answer, no points and no benchmark task to OpenTomo.</p></div>
${loopSteps()}
${D.questions.map(function (q) { return H`<section>${head(q.title)}${questionBody(q)}</section>`; })}
<section>${head("Points")}${D.accepted.length ? tbl(["Attempt", "Level", "Status", "Points"], D.accepted.map(function (a) { return [H`${a.question}/${a.id}${a.reference ? H` ${chip("reference answer", "good")}` : ""}`, "L" + a.level, a.verification, "+" + a.credit]; })) : empty("No answer is accepted in the demo.")}</section>
<section>${head("Benchmark tasks")}${D.bench.tasks.length ? tbl(["Task", "Frozen", "To beat", "State"], D.bench.tasks.map(function (t) { return [H`<code>${t.id}</code>`, when(t.frozen), t.baseline && t.baseline.level != null ? "L" + t.baseline.level : "—", t.withdrawn ? "withdrawn" : "ready"]; })) : empty("No task is frozen in the demo.")}</section>
${D.needs.length ? H`<section>${head("What would need you")}${D.needs.map(function (x) { return H`<div class="need"><h3>${x.title}</h3><p>${x.text}</p></div>`; })}</section>` : ""}
<section>${head("Event log of the demo", H`<span class="muted small num">${D.events.length}</span>`)}${D.events.length ? logList(D.events) : empty("The event log is empty.")}</section>`);
  } finally { D = real; inDemo = false; }
}
function missing() { put(app, H`<h1>Not found</h1><p class="lede">There is no such page. <a href="#commons">See all questions</a>.</p>`); }

var V = { commons: commons, results: results, team: team, bench: bench, board: board, rules: rules, demo: demo };
function route() {
  var p = (location.hash || "#commons").slice(1).split("/"), v = p[0] === "q" ? "commons" : p[0];
  document.querySelectorAll("nav a").forEach(function (a) { if (a.dataset.v === v) a.setAttribute("aria-current", "page"); else a.removeAttribute("aria-current"); });
  if (p[0] === "q") question(p[1]); else (Object.prototype.hasOwnProperty.call(V, v) ? V[v] : missing)();
  document.title = app.querySelector("h1").textContent.slice(0, 70) + " | OpenTomo";
  window.scrollTo(0, 0);
}
function copy(b) {
  var t = b.dataset.copy, old = b.textContent;
  function done(ok) {
    b.textContent = ok ? "Copied" : "Press Ctrl or Cmd+C"; setTimeout(function () { b.textContent = old; }, ok ? 1500 : 4000);
    var pre = !ok && b.parentNode.querySelector("pre");
    if (pre) getSelection().selectAllChildren(pre); else if (!ok) window.prompt("Copy this line", t);
  }
  function fallback() { /* plain http has no clipboard API, so answer the copy event directly */
    var ok = false;
    function on(e) { e.clipboardData.setData("text/plain", t); e.preventDefault(); ok = true; }
    document.addEventListener("copy", on);
    var a = document.createElement("textarea"); a.value = t; a.setAttribute("readonly", ""); a.style.cssText = "position:fixed;top:0;opacity:0"; document.body.appendChild(a); a.focus(); a.select();
    try { document.execCommand("copy"); } catch (e) {}
    a.remove(); document.removeEventListener("copy", on); b.focus(); done(ok);
  }
  if (navigator.clipboard && window.isSecureContext) navigator.clipboard.writeText(t).then(function () { done(true); }, fallback); else fallback();
}
document.addEventListener("click", function (e) {
  var b = e.target.closest("button"); if (!b) return;
  if (b.dataset.copy) copy(b);
  else if (b.dataset.f) { filt.field = b.dataset.f; filt.profile = b.dataset.p; document.getElementById("ff").value = filt.field; document.getElementById("fp").value = filt.profile; list(); document.getElementById("all").scrollIntoView(); }
  else if (b.id === "theme") {
    var cur = document.documentElement.dataset.theme || (matchMedia("(prefers-color-scheme:dark)").matches ? "dark" : "light"), nx = cur === "dark" ? "light" : "dark";
    document.documentElement.dataset.theme = nx; try { localStorage.setItem("oq-theme", nx); } catch (x) {}
  }
});
document.addEventListener("input", function (e) {
  var t = e.target, m = { ft: "text", ff: "field", fp: "profile", fs: "state" }[t.id];
  if (m) { filt[m] = t.value; list(); }
  else if (t.id === "rt" || t.id === "ra") { rf[t.id === "rt" ? "tone" : "audit"] = t.value; rlist(); }
  else if (t.dataset.pick) { picks[t.dataset.pick] = t.checked; try { localStorage.setItem("oq-picks", JSON.stringify(picks)); } catch (x) {} approveLabel(); }
});
fetch("data.json").then(function (r) { if (!r.ok) throw new Error(r.status); return r.json(); }).then(function (d) {
  return d.demo ? fetch("demo.json").then(function (r) { if (!r.ok) throw new Error(r.status); return r.json(); }).then(function (x) { DEMO = x; return d; }) : d;
}).then(function (d) {
  if (DEMO) document.getElementById("demo-tab").hidden = false;
  D = d; d.questions.forEach(function (q) { Q[q.id] = q; }); d.results.forEach(function (r) { R[r.id] = r; }); d.fields.forEach(function (f) { F[f.key] = f.name; });
  document.getElementById("built").textContent = "Built " + when(d.built) + ".";
  window.addEventListener("hashchange", route); route();
}).catch(function (e) { put(app, H`<h1>The questions did not load</h1><p>${e.message}. Reload the page to try again.</p>`); });
})();
