// Renders every route of a built site with the real app.js and a small DOM stub.
// node render_site.mjs <site folder> [app.js]  ->  {"route": "html", ...} as JSON on stdout.
import { readFileSync } from "node:fs";
import { join } from "node:path";
const site = process.argv[2], src = readFileSync(process.argv[3] || join(site, "app.js"), "utf-8");
const data = JSON.parse(readFileSync(join(site, "data.json"), "utf-8"));
let els = {};
const el = id => els[id] ??= { id, innerHTML: "", textContent: "", dataset: {}, value: "", disabled: false, querySelector: () => ({ textContent: "Title" }), scrollIntoView() {} };
const listeners = {};
globalThis.document = { getElementById: el, querySelectorAll: () => [], documentElement: { dataset: {} }, addEventListener() {}, title: "" };
globalThis.location = { hash: "", origin: "http://127.0.0.1", pathname: "/" };
globalThis.window = { addEventListener: (k, f) => { listeners[k] = f; }, scrollTo() {} };
globalThis.localStorage = { getItem: () => null, setItem() {} };
globalThis.fetch = async name => ({ ok: true, json: async () => JSON.parse(readFileSync(join(site, name), "utf-8")) });
(0, eval)(src);
await new Promise(r => setTimeout(r, 50));
if (!listeners.hashchange) { console.error(el("app").innerHTML); process.exit(1); }
const out = {};
for (const h of ["commons", "results", "team", "bench", "board", "rules", "nope", ...(data.demo ? ["demo"] : []), ...data.questions.map(q => "q/" + q.id)]) {
  els = { app: el("app") };
  location.hash = "#" + h; listeners.hashchange();
  out[h] = Object.values(els).map(e => [e.innerHTML, ...Object.values(e.dataset)].join("\n")).join("\n");
}
console.log(JSON.stringify(out));
