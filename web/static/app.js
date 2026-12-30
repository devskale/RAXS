"use strict";
const $ = (id) => document.getElementById(id);
const el = (tag, props = {}, ...children) => {
  const node = Object.assign(document.createElement(tag), props);
  node.append(...children);
  return node;
};
// keep "140 000 Euro" on one line
const glue = (text) => text.replace(/(\d) (?=\d{3}(?!\d))/g, "$1\u00a0").replace(/(\d) (?=Euro)/g, "$1\u00a0");
const date = (iso) => iso.split("-").map(Number).reverse().join(".");
let running = null;   // AbortController of the current question
let sources = [];
let opener = null;    // where the focus returns when the law text closes

// --- Answer text: a small, safe subset of Markdown, built as DOM nodes (never innerHTML) ---
function inline(text) {
  return text.split(/(\*\*[^*]+\*\*|\*[^*\s][^*]*\*)/).filter(Boolean).map((part) =>
    part.startsWith("**") && part.length > 4 ? el("strong", {}, part.slice(2, -2))
      : /^\*[^*]+\*$/.test(part) ? el("em", {}, part.slice(1, -1)) : part);
}
function markdown(text) {
  const out = document.createDocumentFragment();
  let list = null, table = null, para = null;
  for (const raw of text.split("\n")) {
    const line = raw.trim();
    const item = line.match(/^(?:[-*•]|(\d+)\.)\s+(.*)/), head = line.match(/^#{1,6}\s+(.*)/);
    if (!line) { para = table = null; continue; }
    if (/^\|.*\|$/.test(line)) {
      para = list = null;
      if (/^[|\s:-]+$/.test(line)) continue;
      const cells = line.slice(1, -1).split("|").map((c) => el(table ? "td" : "th", {}, ...inline(c.trim())));
      if (!table) out.append(table = el("table"));
      table.append(el("tr", {}, ...cells));
    } else if (head) {
      para = list = table = null;
      out.append(el("h4", {}, ...inline(head[1])));
    } else if (item) {
      para = table = null;
      const tag = item[1] ? "OL" : "UL";
      if (list?.tagName !== tag) { out.append(list = el(tag)); if (item[1]) list.start = Number(item[1]); }
      list.append(el("li", {}, ...inline(item[2])));
    } else if (/^\s{2,}/.test(raw) && list) {
      list.lastChild.append(el("br"), ...inline(line));
    } else if (!/^-{3,}$/.test(line)) {
      list = table = null;
      if (para) para.append(" ", ...inline(line)); else out.append(para = el("p", {}, ...inline(line)));
    }
  }
  return out;
}

// Turns the given wordings into buttons or marks. `targets`: [{text, make}]
function link(root, targets) {
  if (!targets.length) return;
  const byText = new Map(targets.map((t) => [t.text, t.make]));
  const escape = (t) => t.replace(/[.*+?^${}()|[\]\\]/g, "\\$&") + (/\w$/.test(t) ? "(?![\\wäöü])" : "");
  const pattern = new RegExp(`(${[...byText.keys()].sort((a, b) => b.length - a.length).map(escape).join("|")})`);
  const walker = document.createTreeWalker(root, NodeFilter.SHOW_TEXT);
  const nodes = [];
  while (walker.nextNode()) nodes.push(walker.currentNode);
  for (const node of nodes) {
    const parts = node.data.split(pattern);
    if (parts.length > 1) node.replaceWith(...parts.filter(Boolean).map((p) => byText.has(p) ? byText.get(p)(p) : p));
  }
}
const cite = (section, absatz, status = "ok") => (text) => el("a", {
  href: "#", className: `cite ${status}`, textContent: text, onclick: (e) => { e.preventDefault(); open(section, absatz, e.currentTarget); },
  title: /^[JL][A-Z]+_/.test(section) ? "Entscheidung anzeigen" : status === "wrong_source" ? "Der Paragraf passt nicht zur genannten Quelle" : status === "wrong_item" ? "Die Ziffer passt nicht zum genannten Inhalt" : status === "missing" ? "Diese Fundstelle steht nicht in den verwendeten Bestimmungen" : "Gesetzestext anzeigen",
});

// --- Law text ---
async function open(section, absatz = null, from = null) {
  const until = $("result").contains(from) ? sources.find((s) => s.section === section)?.in_force_until : null;
  const response = await fetch(`/api/section/${encodeURIComponent(section)}${until ? `?on=${until}` : ""}`).catch(() => null);
  const text = $("text");
  if (!response?.ok) {
    text.replaceChildren(el("p", {}, response?.status === 404 ? `${section} gibt es hier nicht.` : "Der Gesetzestext konnte nicht geladen werden."));
  } else {
    const s = await response.json();
    const rows = s.paragraphs.map((p) => {
      const body = el("p");
      // number items "1. ... 2. ..." on their own lines
      const pieces = s.explains ? [glue(p.text)] : glue(p.text).split(/(?<=[\s:;,])(?=\d{1,2}\. (?!\d|Teil|Abschnitt|Unterabschnitt|Hauptstück|Jänner|Februar|März|April|Mai|Juni|Juli|August|September|Oktober|November|Dezember)\S)/);
      body.append(pieces[0], ...pieces.slice(1).map((t) => el("span", { className: "item" }, t)));
      const row = el("div", { className: "absatz" }, el("span", { className: "no" }, p.absatz ? `(${p.absatz})` : ""), body);
      if (absatz && p.absatz === absatz) row.classList.add("marked");
      return row;
    });
    text.replaceChildren(
      el("p", { className: "path" }, s.breadcrumb.split(" > ").slice(/^(§|Anl)/.test(s.section) ? 1 : 0, -1).join(" › ")),
      el("h2", {}, `${s.section} ${s.title}`),
      el("p", { className: "meta" }, s.reviewed === false ? `Auslegung aus lean4austrianlaw, nicht juristisch geprüft, Stand ${date(s.as_of)}. ` : s.explains ? `Begründung der Regierung zum Gesetzesentwurf vom ${date(s.explains.date)}. Das ist kein Gesetzestext. ` : s.decided ? `Entschieden am ${date(s.decided)}. ` : s.in_force_until ? `Frühere Fassung, in Kraft von ${date(s.in_force_since)} bis ${date(s.in_force_until)}. ` : `In Kraft seit ${date(s.in_force_since)}, Stand ${date(s.as_of)}. `,
        el("a", { href: s.ris_url || s.url, target: "_blank", rel: "noopener noreferrer" }, !s.ris_url ? "Quelle öffnen" : s.ris_url.includes("eur-lex") ? "In EUR-Lex öffnen" : "Im RIS öffnen")),
      ...(s.explains?.changed.length ? [el("p", { className: "older" }, `Seither geändert: ${s.explains.changed.join(", ")}. Die Erläuterung kann eine frühere Fassung betreffen.`)] : []),
      ...(s.older_wording?.length ? [el("p", { className: "older" }, `Diese Entscheidung kann eine frühere Fassung betreffen: ${s.older_wording.map((o) => `${o.section} gilt in der heutigen Fassung seit ${date(o.in_force_since)}`).join(", ")}.`)] : []),
      ...rows,
      ...(s.also?.length ? [el("p", { className: "meta" }, `Wortgleich auch in ${s.also.join(", ")}.`)] : []),
      ...(/\[(?:statt|das sind|geltender|[\d ]+ Euro)/.test(s.paragraphs.map((p) => p.text).join(" "))
        ? [el("p", { className: "meta" }, "In eckigen Klammern: geltende Beträge, ergänzt nach den Anmerkungen im RIS.")] : []));
    for (const row of rows) link(row.querySelector("p"), s.citations.filter((c) => c.section !== s.section).map((c) => ({ text: c.text, make: cite(c.section, c.absatz) })));
  }
  if (from && !$("reader").contains(from)) opener = from;
  $("reader").hidden = false;
  $("reader").scrollTop = 0;
  if (from) text.focus({ preventScroll: true });
  const marked = text.querySelector(".marked");
  if (marked) $("reader").scrollTop = marked.offsetTop - 90;
}
function close() {
  $("reader").hidden = true;
  opener?.focus();
}
$("close").onclick = close;
addEventListener("keydown", (e) => { if (e.key === "Escape" && !$("reader").hidden) close(); });

// --- Question ---
function showSources() {
  $("sources").previousElementSibling.hidden = !sources.length;
  $("sources").replaceChildren(...sources.map((s) => el("li", {}, s.section
    ? el("button", { type: "button", className: (s.label || s.section).length > 8 ? "long" : "", onclick: (e) => open(s.section, null, e.currentTarget) },
      el("span", { className: "n" }, String(s.number)), el("span", {}, s.label || s.section),
      el("span", { className: "title" }, s.title, s.reviewed === false ? el("em", {}, " (nicht juristisch geprüft)") : s.law === false ? el("em", {}, s.changed.length ? " (kein Gesetzestext, seither geändert)" : " (kein Gesetzestext)") : s.older_wording?.length ? el("em", {}, " (ältere Fassung)") : s.in_force_until ? el("em", {}, ` (Fassung bis ${date(s.in_force_until)})`) : ""))
    : el("span", {}, `${s.number} Muster: ${s.title}`))));
}
function showCheck(result, text) {
  const answer = $("answer");
  link(answer, [
    ...result.citations.map((c) => ({ text: c.text, make: cite(c.section, c.absatz, c.status) })),
    ...sources.filter((s) => s.section).map((s) => ({ text: `[${s.number}]`, make: cite(s.section, null) })),
    ...result.quotes.filter((q) => q.status === "missing").map((q) => ({ text: glue(q.text), make: (t) => el("span", { className: "quote-missing", title: "Steht nicht wörtlich im Gesetz" }, t) })),
  ]);
  const wrong = result.citations.filter((c) => c.status === "missing").map((c) => c.text);
  const quotes = result.quotes.filter((q) => q.status === "missing").length;
  const notes = [];
  if (result.doubtful?.length) notes.push(`Nicht gesichert, bitte am Wortlaut prüfen: ${result.doubtful.map((c) => `„${c}“`).join(" ")}`);
  if (result.contradicts_rule) notes.push("Die Antwort widerspricht der Berechnung nach festen Regeln. Es gilt die Berechnung.");
  if (!result.complete) notes.push("Die Antwort ist unvollständig abgebrochen.");
  if (wrong.length) notes.push(`Nicht in den verwendeten Bestimmungen: ${wrong.join(", ")}. Bitte im Gesetz nachsehen.`);
  for (const c of result.citations.filter((c) => c.status === "wrong_item")) notes.push(`${c.text}: Die Ziffer passt nicht${c.hint ? `, gemeint ist wohl ${c.hint}` : ""}.`);
  for (const c of result.citations.filter((c) => c.status === "wrong_source")) notes.push(`${c.text}: passt nicht zur genannten Quelle, gemeint ist wohl ${c.hint}.`);
  if (quotes) notes.push(quotes === 1 ? "Ein Zitat steht so nicht wörtlich im Gesetz." : `${quotes} Zitate stehen so nicht wörtlich im Gesetz.`);
  if (!result.citations.length && !/\[\d+\]/.test(text)) notes.push("Die Antwort nennt keine Fundstelle.");
  $("check").className = notes.length ? "warn" : "";
  $("check").textContent = notes.join(" ") || "Die genannten Paragrafen und Absätze liegen der Antwort zugrunde. Ob sie richtig ausgelegt sind, zeigt nur der Gesetzestext.";
  if (result.covered === false) {
    $("check").className = "";
    $("check").textContent = "Es wurde keine Antwort geschrieben, weil die vorhandenen Texte diese Frage nicht behandeln. Das hat ein Sprachmodell eingeschätzt. ";
  }
  $("check").hidden = false;
  const first = result.citations.find((c) => c.status === "ok" && !c.case) || result.citations.find((c) => c.status === "ok");
  if (first && matchMedia("(min-width: 56.01rem)").matches) open(first.section, first.absatz);
}
const euro = (n) => glue(`${n.toLocaleString("de-AT", { useGrouping: true }).replace(/[^\d]/g, " ")} Euro`);
function showDecision(cases) {
  const verdict = (text, limit, source) => el("li", {}, `${text} (Grenze ${euro(limit)}, `, cite(source.match(/§ \d+/)[0], source.match(/Abs\. (\d+)/)[1])(source), ")");
  $("decision").hidden = !cases.length;
  $("decision").replaceChildren(...(cases[0]?.derivation ? [el("p", {}, `Geschätzter Auftragswert: ${euro(cases[0].value)}, nämlich ${glue(cases[0].derivation)}.`)] : []), ...cases.flatMap((c) => [
    el("p", {}, el("strong", {}, `${euro(c.value)}, ${c.contract}${c.sectors ? ", Sektorenauftraggeber" : ""}`), c.condition ? ` (${c.condition})` : ""),
    el("ul", {},
      verdict(c.above_threshold ? "Oberschwellenbereich" : "Unterschwellenbereich", c.threshold, c.threshold_source),
      verdict(`Direktvergabe ${c.direct_award ? "zulässig" : "nicht zulässig"}`, c.direct_limit, c.direct_source),
      verdict(`Direktvergabe mit vorheriger Bekanntmachung ${c.announced_award ? "zulässig" : "nicht zulässig"}`, c.announced_limit, c.announced_source)),
  ]), el("p", { className: "note" }, "Nach festen Regeln aus dem Gesetz berechnet, wenn der Betrag der geschätzte Auftragswert ohne Umsatzsteuer ist."));
}
async function ask(question, detailed = false) {
  running?.abort();
  const control = running = new AbortController();
  const agent = $("agent").checked;
  sources = [];
  let text = "", finished = false;
  $("examples").hidden = true;
  $("reader").hidden = true;
  $("result").hidden = false;
  $("asked").textContent = question;
  for (const id of ["answer", "steps"]) $(id).replaceChildren();
  showSources();
  for (const id of ["check", "feedback", "steps", "decision"]) $(id).hidden = true;
  $("progress").textContent = "Passende Bestimmungen werden gesucht …";
  const handle = (e) => {
    if (e.type === "decision") {
      showDecision(e.decision);
    } else if (e.type === "sources") {
      sources = e.sources;
      showSources();
      $("progress").textContent = agent && !$("steps").children.length && !e.final ? "Weitere Bestimmungen werden geprüft …" : "Die Antwort wird geschrieben …";
    } else if (e.type === "plan" && (e.failed || e.lean_failed || e.queries.length)) {
      $("steps").hidden = false;
      if (e.failed || e.queries.length) $("steps").append(el("li", {}, e.failed ? "Der Fall konnte nicht in Rechtsfragen zerlegt werden, gesucht wurde nur mit der Frage selbst." : `Zusätzlich gesucht: ${e.queries.join("; ")}`));
      if (e.lean_failed) $("steps").append(el("li", {}, "Das Rechenprogramm für das Datum von Nachweisen (Lean) war nicht erreichbar."));
    } else if (e.type === "step") {
      $("steps").hidden = false;
      const what = e.tool === "get_section" ? `${e.input} gelesen` : `Gesucht: ${e.input}`;
      $("steps").append(el("li", {}, `${what} (${e.added.length ? "neu: " + e.added.map((a) => a.match(/^(§ \d+\w?|Anl\. \d+)|.*/)[0]).join(", ") : "nichts Neues"})`));
    } else if (e.type === "text") {
      text += e.text;
      const busy = "Die Antwort wird geschrieben und geprüft …";  // the check runs on after the last word
      if ($("progress").textContent !== busy) $("progress").textContent = busy;
      $("answer").replaceChildren(markdown(glue(text)));
    } else if (e.type === "rewrite") {
      text = "";
      $("answer").replaceChildren();
      $("progress").textContent = "Die Antwort hielt der Prüfung nicht stand und wird neu geschrieben …";
    } else if (e.type === "check") {
      finished = true;
      $("progress").textContent = "";
      showCheck(e, text);
      if (e.quick) $("check").append(" Diese Antwort ist ein fester Text nach Berechnung, das Sprachmodell hat nur die Frage eingeordnet. ",
        el("button", { type: "button", onclick: () => ask(question, true) }, "Ausführlich beantworten"));
      if (e.covered === false) $("check").append(el("button", { type: "button", onclick: () => ask(question, true) }, "Trotzdem suchen"));
      feedback(question);
    } else if (e.type === "error") {
      throw new Error(e.message);
    }
  };
  try {
    const response = await fetch("/api/ask", {
      method: "POST", headers: { "Content-Type": "application/json" }, signal: control.signal,
      body: JSON.stringify({ question, audience: new FormData($("form")).get("audience"), agent, detailed, stream: true }),
    });
    if (!response.ok) throw new Error("Die Frage konnte nicht verarbeitet werden.");
    const reader = response.body.pipeThrough(new TextDecoderStream()).getReader();
    let rest = "";
    for (;;) {
      const { value, done } = await reader.read();
      if (done) break;
      const lines = (rest + value).split("\n");
      rest = lines.pop();
      for (const line of lines) handle(JSON.parse(line));
    }
    if (!finished) throw new Error("Die Verbindung wurde unterbrochen.");
  } catch (error) {
    if (control.signal.aborted) return;
    $("progress").textContent = "";
    $("check").className = "warn";
    $("check").textContent = `${error instanceof TypeError ? "Der Server ist nicht erreichbar." : error.message}${/versuchen\.$/.test(error.message) ? "" : " Bitte noch einmal versuchen."}`;
    $("check").hidden = false;
  }
}
function feedback(question) {
  const box = $("feedback");
  const say = (text) => box.replaceChildren(el("span", {}, text));
  const choice = (label, verdict) => el("button", { type: "button", onclick: () => box.replaceChildren(
    el("span", {}, "Frage und Bewertung auf diesem Server speichern, um die Antworten zu verbessern?"),
    el("button", { type: "button", onclick: async () => {
      const r = await fetch("/api/feedback", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ question, verdict, consent: true }) }).catch(() => null);
      say(r?.ok ? "Gespeichert, danke." : "Speichern hat nicht geklappt.");
    } }, "Speichern"),
    el("button", { type: "button", onclick: () => say("Nichts gespeichert.") }, "Nicht speichern")) }, label);
  box.replaceChildren(el("span", {}, "Stimmt die Antwort?"), choice("Passt", "right"), choice("Falsch", "wrong"));
  box.hidden = false;
}
$("form").onsubmit = (e) => {
  e.preventDefault();
  const question = $("question").value.trim();
  if (question.length > 1) ask(question);
};
$("question").onkeydown = (e) => { if (e.key === "Enter" && !e.shiftKey && !e.isComposing) { e.preventDefault(); $("form").requestSubmit(); } };
for (const b of $("examples").querySelectorAll("button")) b.onclick = () => { $("question").value = b.textContent; $("form").requestSubmit(); };

fetch("/api/health").then((r) => r.json()).then((h) => {
  const c = h.ris_check, state = $("state");
  state.textContent = `${h.law}, Stand ${date(h.as_of)}` + (c.current ? `, mit dem RIS abgeglichen am ${date(c.checked)}` : "");
  if (c.current === false) state.textContent = `Achtung: Das Gesetz wurde geändert, dieser Text (Stand ${date(h.as_of)}) ist nicht mehr aktuell.`;
  else if (!h.model) state.textContent = "Das Sprachmodell ist gerade nicht erreichbar. Fragen werden nicht beantwortet.";
  state.classList.toggle("warn", c.current === false || !h.model);
  $("source").textContent = h.attribution;
}).catch(() => { $("state").textContent = "Der Server ist nicht erreichbar."; });
