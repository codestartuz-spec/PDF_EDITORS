// Umumiy holat: fayllar, sahifalar ro'yxati, bekor qilish tarixi va Python yadrosi bilan aloqa.

export const $ = (q, root = document) => root.querySelector(q);

export function el(tag, props = {}, ...children) {
  const node = document.createElement(tag);
  for (const [k, v] of Object.entries(props)) {
    if (k === "class") node.className = v;
    else if (k === "style") Object.assign(node.style, v);
    else if (k === "data") Object.assign(node.dataset, v);
    else if (k.startsWith("on")) node.addEventListener(k.slice(2), v);
    else if (k in node && k !== "list") node[k] = v;
    else node.setAttribute(k, v);
  }
  node.append(...children.flat().filter((c) => c != null && c !== false));
  return node;
}

export function icon(name) {
  const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
  svg.setAttribute("class", "icon");
  svg.setAttribute("aria-hidden", "true");
  svg.innerHTML = `<use href="vendor/ui/icons.svg?v=2#${name}"/>`;
  return svg;
}

export const button = (label, iconName, onclick, props = {}) =>
  el("button", { type: "button", onclick, title: props.iconOnly ? label : "", "aria-label": label, class: props.class ?? "btn", ...(props.disabled ? { disabled: true } : {}) },
    iconName && icon(iconName), !props.iconOnly && el("span", {}, label));

let toastTimer;
export function toast(text, bad = false) {
  const t = $("#toast");
  t.textContent = text;
  t.classList.toggle("bad", bad);
  t.classList.add("on");
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => t.classList.remove("on"), bad ? 7000 : 3500);
}

// ------------------------------------------------------------ Python yadrosi

const worker = new Worker(new URL("worker.js", import.meta.url), { type: "module" });
const waiting = new Map();
const queues = [[], []]; // 0 - foydalanuvchi kutayotgan ish, 1 - kichik rasmlar
let busy = false, nextId = 1;
export const engineState = { progress: 0, listeners: new Set() };

worker.onmessage = ({ data }) => {
  if (data.fatal) {
    engineState.failed = data.fatal;
    console.error(data.fatal);
  }
  if ("progress" in data) engineState.progress = data.progress;
  if (data.fatal || "progress" in data) return engineState.listeners.forEach((f) => f());
  const job = waiting.get(data.id);
  waiting.delete(data.id);
  busy = false;
  if (data.error) {
    console.error(data.error);
    job.reject(new Error(data.error));
  } else job.resolve(data.result);
  pump();
};

function pump() {
  if (busy) return;
  const job = queues[0].shift() ?? queues[1].shift();
  if (!job) return;
  if (job.stale?.()) {
    job.reject(new Error("stale"));
    return pump();
  }
  busy = true;
  waiting.set(job.id, job);
  worker.postMessage({ id: job.id, fn: job.fn, args: job.args });
}

export function call(fn, args = [], { low = false, stale } = {}) {
  return new Promise((resolve, reject) => {
    queues[low ? 1 : 0].push({ id: nextId++, fn, args, resolve, reject, stale });
    pump();
  });
}

// ------------------------------------------------------------ hujjat holati

export const state = { pages: [], selected: new Set(), current: 0, view: "pages", name: "hujjat", dirty: false, locked: new Set() };
const past = [], future = [];
const listeners = new Set();
export const onChange = (f) => listeners.add(f);
export const notify = () => listeners.forEach((f) => f());

function settle() {
  const ids = new Set(state.pages.map((p) => p.id));
  state.selected = new Set([...state.selected].filter((id) => ids.has(id)));
  state.current = Math.max(0, Math.min(state.current, state.pages.length - 1));
  notify();
}

export function commit(pages) {
  past.push(state.pages);
  if (past.length > 200) past.shift();
  future.length = 0;
  state.pages = pages;
  state.dirty = true;
  settle();
}

export function undo() {
  if (!past.length) return;
  future.push(state.pages);
  state.pages = past.pop();
  settle();
}

export function redo() {
  if (!future.length) return;
  past.push(state.pages);
  state.pages = future.pop();
  settle();
}

export const canUndo = () => past.length > 0;
export const canRedo = () => future.length > 0;
export const uid = () => crypto.randomUUID?.() ?? "id" + Math.random().toString(36).slice(2);

export function updatePage(id, change) {
  commit(state.pages.map((p) => (p.id === id ? { ...p, ...(typeof change === "function" ? change(p) : change) } : p)));
}

export const plan = (pages = state.pages) =>
  pages.map(({ doc, page, rot, crop, edits, words, wrot }) => ({ doc, page, rot, crop: crop ?? null, edits, ...(words ? { words, wrot } : {}) }));

// ------------------------------------------------------------ rasmlar (imzo, logotip)

export const assets = new Map(); // id -> {url, blob, w, h}; blob - ekranda ko'rinadigan rasm

// Yadroda allaqachon bor narsaning ekrandagi rasmini qo'shadi
export async function adopt(id, blob) {
  const bitmap = await createImageBitmap(blob);
  assets.set(id, { url: URL.createObjectURL(blob), blob, w: bitmap.width, h: bitmap.height });
  bitmap.close();
  return id;
}

export async function addAsset(blob) {
  const id = uid();
  await call("add_asset", [id, new Uint8Array(await blob.arrayBuffer())]);
  return adopt(id, blob);
}

export async function blankPage(near) {
  const doc = uid(), res = JSON.parse(await call("open_blank", [doc, near?.w ?? 595, near?.h ?? 842]));
  return { id: uid(), doc, page: 0, ...res.pages[0], rot: near?.rot ?? 0, crop: null, edits: [] };
}

// ------------------------------------------------------------ geometriya (geometry.py bilan bir xil)

export function toLocal(x, y, rot, w, h) {
  return [[x, y], [y, h - x], [w - x, h - y], [w - y, x]][rot / 90];
}

export function toView(x, y, rot, w, h) {
  return [[x, y], [h - y, x], [w - x, h - y], [y, w - x]][rot / 90];
}

export function around(cx, cy, dx, dy, angle) {
  const a = (angle * Math.PI) / 180;
  return [cx + dx * Math.cos(a) - dy * Math.sin(a), cy + dx * Math.sin(a) + dy * Math.cos(a)];
}

export const FAMILIES = { sans: "Liberation Sans", serif: "Liberation Serif", mono: "Liberation Mono" };
export const cssFont = (e, size = e.size) =>
  `${e.italic ? "italic " : ""}${e.bold ? "700" : "400"} ${size}px "${FAMILIES[e.family]}"`;

const ruler = document.createElement("canvas").getContext("2d");
export function measure(e) {
  ruler.font = cssFont(e, 100);
  const lines = e.text.split("\n");
  return { w: Math.max(...lines.map((l) => ruler.measureText(l).width), 20) * e.size / 100, h: lines.length * e.size * 1.2 };
}

export function download(bytes, name, type) {
  const url = URL.createObjectURL(new Blob([bytes], { type }));
  el("a", { href: url, download: name }).click();
  setTimeout(() => URL.revokeObjectURL(url), 60000);
}
