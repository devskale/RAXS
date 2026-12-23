"use strict";
// The law as a tree and as zoomable bubbles. Uses el, $ and open from app.js.
let lawTree = null, focusNode = null, view = null, moving = 0;
const reduced = matchMedia("(prefers-reduced-motion: reduce)");
const number = (s) => s.replace(/^.*(§|Anl\.|Art\.) /, "");
const labelOf = (n) => n.label ?? n.section;
const span = (n) => n.section ? labelOf(n)
    : n.children[0].children && n.children[0].children[0].label ? n.children.length === 1 ? "1 Vorschrift" : `${n.children.length} Vorschriften`
  : n.first === n.last ? n.first : !n.parent ? "alle Bestimmungen"
    : `${n.first.startsWith("§") ? "§§" : "Anl."}\u00a0${number(n.first)} bis ${number(n.last)}`;
const about = (n) => n.section ? `${labelOf(n)} ${n.name}` : `${n.name}, ${span(n)}`;

function prepare(node, parent = null) {
  node.parent = parent;
  if (node.section) { node.first = node.last = labelOf(node); node.count = 1; return node; }
  for (const c of node.children) prepare(c, node);
  node.first = node.children[0].first;
  node.last = node.children.at(-1).last;
  node.count = node.children.reduce((n, c) => n + c.count, 0);
  return node;
}

// --- Bubbles: every circle goes to the free spot nearest the centre that touches two others ---
function pack(node) {
  if (node.section) { node.r = Math.sqrt(Math.max(node.size, 400)); return; }
  node.children.forEach(pack);
  const gap = node.children.reduce((s, c) => s + c.r, 0) / node.children.length * 0.07;
  const placed = [];
  for (const c of [...node.children].sort((a, b) => b.r - a.r)) {
    let best = placed.length ? null : { x: 0, y: 0, d: 0 };
    if (placed.length === 1) best = { x: placed[0].r + c.r + gap, y: 0 };
    for (let i = 0; i < placed.length; i++) for (let j = i + 1; j < placed.length; j++) {
      const a = placed[i], b = placed[j], ra = a.r + c.r + gap, rb = b.r + c.r + gap;
      const dx = b.x - a.x, dy = b.y - a.y, d = Math.hypot(dx, dy);
      if (d > ra + rb) continue;
      const t = (ra * ra - rb * rb + d * d) / (2 * d), h = Math.sqrt(Math.max(0, ra * ra - t * t));
      for (const side of [1, -1]) {
        const x = a.x + (t * dx - side * h * dy) / d, y = a.y + (t * dy + side * h * dx) / d;
        const far = Math.hypot(x, y) + c.r;
        if ((!best || far < best.d) && placed.every((p) => Math.hypot(p.x - x, p.y - y) >= p.r + c.r + gap * 0.99)) best = { x, y, d: far };
      }
    }
    c.x = best.x; c.y = best.y;
    placed.push(c);
  }
  // enclosing circle: step towards the farthest child with shrinking steps
  let cx = 0, cy = 0;
  const reach = (p) => Math.hypot(p.x - cx, p.y - cy) + p.r;
  for (let i = 1; i <= 400; i++) {
    const f = placed.reduce((a, b) => reach(b) > reach(a) ? b : a), d = Math.hypot(f.x - cx, f.y - cy) || 1;
    if (placed.length > 1) { cx += (f.x - cx) / d * reach(f) / (i + 8) * 0.5; cy += (f.y - cy) / d * reach(f) / (i + 8) * 0.5; }
  }
  if (placed.length === 1) { cx = placed[0].x; cy = placed[0].y; }
  node.r = Math.max(...placed.map(reach)) + gap * 1.5;
  for (const c of placed) { c.x -= cx; c.y -= cy; }
}
function place(node, x, y, depth) {
  Object.assign(node, { X: x, Y: y, depth });
  for (const c of node.children ?? []) place(c, x + c.x, y + c.y, depth + 1);
}
const each = (node, f) => { f(node); for (const c of node.children ?? []) each(c, f); };

function draw() {
  const box = $("bubbles"), size = box.clientWidth;
  if (!size || !lawTree) return;
  const k = size / 2 / view.r;
  each(lawTree, (n) => {
    n.dot.setAttribute("cx", (n.X - view.x) * k + size / 2);
    n.dot.setAttribute("cy", (n.Y - view.y) * k + size / 2);
    n.dot.setAttribute("r", n.r * k);
  });
}
function enter(node) {
  focusNode = node;
  $("hint").textContent = about(node);
  const path = [];
  for (let n = node; n; n = n.parent) path.unshift(n);
  $("path").replaceChildren(...path.map((n, i) => el("li", {}, i === path.length - 1
    ? el("span", { ariaCurrent: "true" }, n.name) : el("button", { type: "button", onclick: () => zoom(n) }, n.name))));
  each(lawTree, (n) => {
    const inside = n !== node && path.includes(n);
    n.dot.classList.remove("hot");
    n.dot.style.display = inside || n.depth > node.depth + 2 ? "none" : "";
  });
}
function zoom(node, animate = true) {
  $("labels").replaceChildren();
  $("others").replaceChildren();
  enter(node);
  const from = view ?? { x: node.X, y: node.Y, r: node.r }, to = { x: node.X, y: node.Y, r: node.r }, start = performance.now();
  cancelAnimationFrame(moving);
  const step = (now) => {
    const t = animate && !reduced.matches ? Math.min(1, (now - start) / 350) : 1, e = 1 - (1 - t) ** 3;
    view = { x: from.x + (to.x - from.x) * e, y: from.y + (to.y - from.y) * e, r: from.r * (to.r / from.r) ** e };
    draw();
    if (t < 1) moving = requestAnimationFrame(step); else label();
  };
  step(start);
}
const choose = (n, from) => n.section ? open(n.section, null, from) : zoom(n);
function label() {
  const size = $("bubbles").clientWidth, k = size / 2 / view.r, small = [];
  $("labels").replaceChildren(...focusNode.children.map((n) => {
    const r = n.r * k, fits = r >= (n.section ? 24 : 58);
    if (!fits) small.push(n);
    const b = el("button", { type: "button", className: n.section ? "" : "part", ariaLabel: about(n), onclick: (e) => choose(n, e.currentTarget) });
    Object.assign(b.style, { left: `${(n.X - view.x) * k + size / 2 - r}px`, top: `${(n.Y - view.y) * k + size / 2 - r}px`, width: `${2 * r}px`, height: `${2 * r}px` });
    if (fits) {
      const lines = Math.floor((r * 1.25 - 18) / 17);
      const name = el("span", { className: "name", lang: "de" }, n.name);
      name.style.webkitLineClamp = Math.max(1, Math.min(5, lines));
      b.append(el("span", { className: "label" }, ...(n.section ? [el("strong", {}, labelOf(n))] : []), ...(!n.section || r >= 52 ? [name] : []),
        ...(!n.section && r >= 62 ? [el("span", { className: "range" }, span(n))] : [])));
    }
    b.onpointerenter = b.onfocus = () => { $("hint").textContent = about(n); n.dot.classList.add("hot"); };
    b.onpointerleave = b.onblur = () => { $("hint").textContent = about(focusNode); n.dot.classList.remove("hot"); };
    return b;
  }));
  $("others").replaceChildren(...small.map((n) => el("li", {}, el("button", { type: "button", onclick: (e) => choose(n, e.currentTarget) }, about(n)))));
}

// Zoom by wheel or two fingers, move by dragging. The part that fills the view becomes the current one.
function look(x, y, r) {
  cancelAnimationFrame(moving);
  r = Math.min(lawTree.r, Math.max(lawTree.r * 0.018, r));
  const far = Math.hypot(x, y), most = lawTree.r - r * 0.5;   // keep the law in view
  if (r >= lawTree.r) x = y = 0; else if (far > most) { x *= most / far; y *= most / far; }
  view = { x, y, r };
  let node = lawTree;
  for (let next = node; next;) {
    next = node.children.find((c) => !c.section && c.r >= r * 0.7 && Math.hypot(c.X - x, c.Y - y) < c.r);
    if (next) node = next;
  }
  if (node !== focusNode) enter(node);
  moving = requestAnimationFrame(() => { draw(); label(); });
}
// scale the view by `factor` while the point under (clientX, clientY) stays where it is
function scale(factor, clientX, clientY) {
  const box = $("bubbles").getBoundingClientRect(), k = 2 * view.r / box.width;
  const px = (clientX - box.left - box.width / 2) * k, py = (clientY - box.top - box.height / 2) * k;
  const f = Math.min(lawTree.r, Math.max(lawTree.r * 0.018, view.r * factor)) / view.r;
  look(view.x + px * (1 - f), view.y + py * (1 - f), view.r * f);
}
const fingers = new Map();
let dragged = false;
$("bubbles").addEventListener("wheel", (e) => {
  if (!lawTree || (e.deltaY > 0 && view.r >= lawTree.r * 0.999)) return;   // all visible: let the page scroll
  e.preventDefault();
  const lines = e.deltaMode === 1 ? 16 : e.deltaMode === 2 ? 400 : 1;
  scale(Math.exp(Math.max(-120, Math.min(120, e.deltaY * lines)) * (e.ctrlKey ? 0.01 : 0.0025)), e.clientX, e.clientY);
}, { passive: false });
$("bubbles").addEventListener("pointerdown", (e) => { if (!fingers.size) dragged = false; fingers.set(e.pointerId, e); });
addEventListener("pointermove", (e) => {
  const before = fingers.get(e.pointerId);
  if (!before || !lawTree) return;
  const other = [...fingers.values()].find((f) => f.pointerId !== e.pointerId);
  if (other) {
    dragged = true;
    scale(Math.hypot(before.clientX - other.clientX, before.clientY - other.clientY) / Math.max(1, Math.hypot(e.clientX - other.clientX, e.clientY - other.clientY)),
      (e.clientX + other.clientX) / 2, (e.clientY + other.clientY) / 2);
  } else if (e.pointerType === "mouse" && view.r < lawTree.r) {
    if (!dragged && Math.hypot(e.clientX - before.clientX, e.clientY - before.clientY) < 5) return;
    dragged = true;
    const k = 2 * view.r / $("bubbles").clientWidth;
    look(view.x - (e.clientX - before.clientX) * k, view.y - (e.clientY - before.clientY) * k, view.r);
  } else return;
  fingers.set(e.pointerId, e);
});
for (const type of ["pointerup", "pointercancel"]) addEventListener(type, (e) => fingers.delete(e.pointerId));
$("bubbles").addEventListener("click", (e) => { if (dragged) { e.stopPropagation(); e.preventDefault(); dragged = false; } }, true);

// --- Tree ---
function branch(node) {
  if (node.section) {
    return node.row = el("li", {}, el("button", { type: "button", className: "leaf", onclick: (e) => open(node.section, null, e.currentTarget) },
      el("span", {}, labelOf(node)), el("span", { className: "title" }, node.name)));
  }
  node.box = el("details", {}, el("summary", {}, el("span", {}, node.name), el("span", { className: "range" }, span(node))), el("ul", {}, ...node.children.map(branch)));
  return node.row = el("li", {}, node.box);
}
function filter() {
  const words = $("find").value.toLowerCase().replace(/§\s*/g, "§ ").split(/\s+/).filter((w) => w && w !== "§");
  let hits = 0;
  const visit = (node, above) => {
    const text = `${above} ${node.section ?? ""} ${node.name}`.toLowerCase();
    const fits = (w) => /^\d+[a-z]?$/.test(w) ? number(node.section ?? "") === w : text.includes(w);
    const shown = node.section ? words.every(fits) : node.children.map((c) => visit(c, text)).some(Boolean);
    if (node.section && shown) hits++;
    node.row.hidden = !shown;
    if (node.box) node.box.open = words.length > 0 && shown;
    return shown;
  };
  for (const c of lawTree.children) visit(c, "");
  $("found").textContent = !words.length ? "" : hits === 1 ? "1 Treffer" : hits ? `${hits} Treffer` : "Kein Titel passt. Für Fragen zum Inhalt „Frage stellen“ wählen.";
}

// --- Page ---
async function showMap() {
  const on = location.hash === "#gesetz";
  document.querySelector(".ask").hidden = on;
  $("map").hidden = !on;
  $("reader").hidden = true;
  for (const a of document.querySelectorAll("nav a")) a.toggleAttribute("aria-current", (a.hash === "#gesetz") === on);
  if (on) lawTree ? zoom(focusNode, false) : loadLaw();
}
let observer = null;
async function loadLaw() {
  const wanted = document.querySelector("[name=law]:checked").value;
  try {
    const response = await fetch(`/api/outline?law=${wanted}`);
    if (!response.ok) throw new Error();
    const tree = prepare(await response.json());
    if (wanted !== document.querySelector("[name=law]:checked").value) return;
    $("dots").replaceChildren();
    view = null;
    pack(tree);
    place(tree, 0, 0, 0);
    each(tree, (n) => {
      n.dot = document.createElementNS("http://www.w3.org/2000/svg", "circle");
      n.dot.classList.add(n.section ? "section" : "group");
      $("dots").append(n.dot);
    });
    $("tree").replaceChildren(...tree.children.map(branch));
    lawTree = tree;
    zoom(tree, false);
    if ($("find").value) filter();
    if (observer) return;
    let width = $("bubbles").clientWidth;
    observer = new ResizeObserver(() => requestAnimationFrame(() => {
      const now = $("bubbles").clientWidth;
      if (now && now !== width) { width = now; zoom(focusNode, false); }
    }));
    observer.observe($("bubbles"));
  } catch {
    $("hint").textContent = "Die Gliederung konnte nicht geladen werden. Bitte die Seite neu laden.";
  }
}
for (const input of document.querySelectorAll("[name=view]")) input.onchange = () => {
  $("bubbleview").hidden = input.value !== "bubbles";
  $("treeview").hidden = input.value !== "tree";
};
for (const input of document.querySelectorAll("[name=law]")) input.onchange = loadLaw;
$("find").oninput = filter;
addEventListener("hashchange", showMap);
showMap();
