// Kirish nuqtasi: fayl ochish, sahifalar oynasi va oynalar orasida o'tish.
import { $, blankPage, button, call, canRedo, canUndo, commit, el, engineState, icon, notify, onChange, redo, state, toast, uid, undo } from "./core.js";
import { askPassword, exportDialog, pickFile, scanDialog } from "./dialogs.js";
import * as editor from "./editor.js";
import * as excel from "./excel.js";
import { thumb } from "./paper.js";
import * as store from "./store.js";

const ACCEPT = ".pdf,application/pdf,image/png,image/jpeg,image/webp,image/bmp,image/tiff";
let anchor = 0, dragged = null, cards = new Map(), opening = 0;

// ------------------------------------------------------------ fayllar

async function addFiles(files, at = state.pages.length) {
  files = [...files].filter((f) => /\.(pdf|png|jpe?g|webp|bmp|tiff?)$/i.test(f.name) || /^(image|application\/pdf)/.test(f.type));
  if (!files.length) return toast("PDF yoki rasm fayl tanlang", true);
  const fresh = [], first = !state.pages.length;
  opening += files.length;
  render();
  for (const file of files) {
    const doc = uid(), pdf = /pdf$/i.test(file.type || file.name);
    try {
      const data = new Uint8Array(await file.arrayBuffer());
      let res = JSON.parse(await call(pdf ? "open_pdf" : "open_image", [doc, data]));
      for (let again = false; res.error === "password"; again = true) {
        const pass = await askPassword(file.name, again);
        if (pass == null) break;
        res = JSON.parse(await call("open_pdf", [doc, data, pass]));
        if (res.pages) state.locked.add(doc);
      }
      if (res.pages) fresh.push(...res.pages.map((p, i) => ({ id: uid(), doc, page: i, ...p, crop: null, edits: [], from: file.name })));
      else if (res.error !== "password") toast(`“${file.name}” ochilmadi: fayl buzilgan yoki PDF emas`, true);
    } catch {
      toast(`“${file.name}” ochilmadi`, true);
    }
    opening--;
  }
  if (!fresh.length) return render();
  if (first) state.name = files[0].name.replace(/\.[^.]+$/, "");
  const pages = [...state.pages];
  pages.splice(at, 0, ...fresh);
  commit(pages);
  if (first) state.dirty = false;
}

const choose = async () => {
  const files = await pickFile(ACCEPT, true);
  if (files.length) addFiles(files);
};

async function addBlank() {
  const fresh = await blankPage(state.pages.at(-1));
  commit([...state.pages, fresh]);
}

// ------------------------------------------------------------ sahifalar oynasi

const chosen = () => state.pages.filter((p) => state.selected.has(p.id));
const change = (f) => commit(state.pages.map((p) => (state.selected.has(p.id) ? f(p) : p)));
const rotate = (by) => change((p) => ({ ...p, rot: (p.rot + by + 360) % 360 }));
const removePages = () => state.selected.size && commit(state.pages.filter((p) => !state.selected.has(p.id)));
const duplicate = () => commit(state.pages.flatMap((p) => (state.selected.has(p.id)
  ? [p, { ...p, id: uid(), edits: p.edits.map((e) => ({ ...e, id: uid() })) }] : [p])));

function pick(ev, i) {
  const id = state.pages[i].id;
  if (ev.shiftKey) {
    const [a, b] = [Math.min(anchor, i), Math.max(anchor, i)];
    state.selected = new Set(state.pages.slice(a, b + 1).map((p) => p.id));
  } else {
    anchor = i;
    state.selected.has(id) ? state.selected.delete(id) : state.selected.add(id);
  }
  notify();
}

function openEditor(i) {
  state.current = i;
  show("edit");
}

function dropAt(i) {
  const ids = dragged;
  dragged = null;
  const moving = state.pages.filter((p) => ids.has(p.id));
  const before = state.pages.slice(0, i).filter((p) => !ids.has(p.id)), after = state.pages.slice(i).filter((p) => !ids.has(p.id));
  const next = [...before, ...moving, ...after];
  if (next.some((p, k) => p !== state.pages[k])) commit(next);
}

const side = (ev, node) => {
  const r = node.getBoundingClientRect();
  return ev.clientX > r.left + r.width / 2 ? 1 : 0;
};

function card(p) {
  const index = () => state.pages.findIndex((q) => q.id === p.id);
  const node = el("div", { class: "card", draggable: true, role: "option", tabIndex: 0, title: p.from ?? "" },
    thumb(p, 150),
    el("div", { class: "caption" }, el("span", { class: "num" }), button("Taxrirlash", "pencil", (e) => { e.stopPropagation(); openEditor(index()); }, { iconOnly: true, class: "btn quiet" })));
  node.addEventListener("click", (e) => pick(e, index()));
  node.addEventListener("dblclick", () => openEditor(index()));
  node.addEventListener("keydown", (e) => {
    if (e.target !== node) return;
    if (e.key === " ") { e.preventDefault(); pick(e, index()); }
    if (e.key === "Enter") openEditor(index());
  });
  node.addEventListener("dragstart", (e) => {
    dragged = state.selected.has(p.id) ? new Set(state.selected) : new Set([p.id]);
    e.dataTransfer.effectAllowed = "move";
    e.dataTransfer.setData("text/plain", "");
  });
  node.addEventListener("dragend", () => { dragged = null; clearMarks(); });
  node.addEventListener("dragover", (e) => {
    e.preventDefault();
    clearMarks();
    node.classList.add(side(e, node) ? "after" : "before");
  });
  node.addEventListener("drop", (e) => {
    e.preventDefault();
    e.stopPropagation();
    const at = index() + side(e, node);
    endDrop();
    if (dragged) dropAt(at);
    else if (e.dataTransfer.files.length) addFiles(e.dataTransfer.files, at);
  });
  return node;
}

const clearMarks = () => document.querySelectorAll(".before, .after").forEach((n) => n.classList.remove("before", "after"));

function renderPages() {
  const next = new Map();
  const nodes = state.pages.map((p, i) => {
    const node = cards.get(p) ?? card(p);
    next.set(p, node);
    node.querySelector(".num").textContent = i + 1;
    node.setAttribute("aria-selected", String(state.selected.has(p.id)));
    node.setAttribute("aria-label", `${i + 1}-sahifa`);
    return node;
  });
  cards = next;
  const grid = $("#pages");
  const same = grid.children.length === nodes.length && nodes.every((n, i) => grid.children[i] === n);
  if (!same) grid.replaceChildren(...nodes);
  const n = state.selected.size;
  $("#count").textContent = n ? `${n} ta tanlandi` : `${state.pages.length} ta sahifa`;
  for (const b of document.querySelectorAll("#pageTools [data-need]")) b.disabled = !n;
  $("#all span").textContent = n === state.pages.length && n ? "Tanlovni bekor qilish" : "Hammasini tanlash";
}

// ------------------------------------------------------------ oynalar

function show(view) {
  if (view !== state.view && document.activeElement?.isContentEditable) document.activeElement.blur();
  state.view = view;
  if (view === "excel") excel.enter();
  render();
}

function render() {
  const empty = !state.pages.length;
  document.body.dataset.view = empty ? "start" : state.view;
  for (const b of $("#views").children) b.setAttribute("aria-pressed", String(b.dataset.view === state.view));
  $("#undo").disabled = !canUndo();
  $("#redo").disabled = !canRedo();
  document.title = empty ? "PDF Muharrir" : `${state.name} · PDF Muharrir`;
  $("#name").textContent = empty ? "" : state.name;
  const wait = opening > 0;
  $("#opening").hidden = !wait || !!engineState.failed;
  $("#opening progress").hidden = engineState.progress >= 1;
  $("#opening progress").value = engineState.progress;
  $("#opening span").textContent = engineState.progress < 1 ? "Dastur ishga tushmoqda, birinchi marta biroz kutiladi" : "Fayl ochilmoqda…";
  $("#failed").hidden = !engineState.failed;
  if (empty) return;
  if (state.view === "pages") renderPages();
  if (state.view === "edit") editor.render();
  if (state.view === "excel") excel.render();
}

// ------------------------------------------------------------ hodisalar

let depth = 0;
const endDrop = () => {
  depth = 0;
  document.body.classList.remove("dropping");
  clearMarks();
};
const hasFiles = (e) => e.dataTransfer?.types.includes("Files");
addEventListener("dragenter", (e) => hasFiles(e) && ++depth && document.body.classList.add("dropping"));
addEventListener("dragleave", (e) => hasFiles(e) && --depth <= 0 && endDrop());
addEventListener("dragover", (e) => e.preventDefault());
addEventListener("drop", (e) => {
  e.preventDefault();
  endDrop();
  if (!hasFiles(e)) return;
  const files = [...e.dataTransfer.files];
  if (state.view === "edit" && state.pages.length && files.length === 1 && files[0].type.startsWith("image/")) editor.insertImage(files[0]);
  else addFiles(files);
});

const typing = (t) => t.isContentEditable || /^(INPUT|TEXTAREA|SELECT)$/.test(t.tagName) && !/^(checkbox|radio)$/.test(t.type);
addEventListener("keydown", (e) => {
  if (!state.pages.length || $("dialog[open]") || typing(e.target)) return;
  const ctrl = e.ctrlKey || e.metaKey;
  let done = true;
  // e.code: kirill klaviaturada ham ishlaydi
  if (ctrl && e.code === "KeyZ") e.shiftKey ? redo() : undo();
  else if (ctrl && e.code === "KeyY") redo();
  else if (ctrl && e.code === "KeyS") exportDialog();
  else if (ctrl && e.code === "KeyO") choose();
  else if (state.view === "edit") done = editor.key(e);
  else if (state.view === "pages" && ctrl && e.code === "KeyA") selectAll(true);
  else if (state.view === "pages" && e.key === "Delete") removePages();
  else if (state.view === "pages" && e.key === "Escape") { state.selected.clear(); notify(); }
  else done = false;
  if (done) e.preventDefault();
});

addEventListener("paste", (e) => {
  if (state.view !== "edit" || !state.pages.length || $("dialog[open]") || typing(e.target)) return;
  const file = [...e.clipboardData.files].find((f) => f.type.startsWith("image/"));
  if (file) editor.insertImage(file);
  else editor.paste();
});

addEventListener("beforeunload", (e) => state.dirty && !store.isSafe() && e.preventDefault());

function selectAll(on) {
  state.selected = new Set(on ? state.pages.map((p) => p.id) : []);
  notify();
}

// ------------------------------------------------------------ ekran qismlari

const need = (b) => ((b.dataset.need = "1"), b);
const all = button("Hammasini tanlash", "check", () => selectAll(state.selected.size !== state.pages.length));
all.id = "all";
$("#pageTools").append(
  button("Fayl qo'shish", "plus", choose), button("Bo'sh sahifa", "file-plus-2", addBlank), el("i", { class: "sep" }), all,
  need(button("Chapga burish", "rotate-ccw", () => rotate(-90), { iconOnly: true })), need(button("O'ngga burish", "rotate-cw", () => rotate(90), { iconOnly: true })),
  need(button("Nusxalash", "copy", duplicate)), need(button("Ajratib olish", "scissors", () => exportDialog("range"))), button("Skanerni yaxshilash", "scan-text", scanDialog), need(button("O'chirish", "trash-2", removePages, { class: "btn danger" })),
  el("span", { id: "count", role: "status" }));
for (const [id, name, ic] of [["pages", "Sahifalar", "files"], ["edit", "Taxrirlash", "pencil"], ["excel", "Excel va Word", "table-2"]]) {
  $("#views").append(el("button", { type: "button", data: { view: id }, onclick: () => show(id) }, icon(ic), el("span", {}, name)));
}
const back = button("Bekor qilish (Ctrl+Z)", "undo-2", undo, { iconOnly: true, class: "btn quiet" }), again = button("Qaytarish (Ctrl+Y)", "redo-2", redo, { iconOnly: true, class: "btn quiet" });
back.id = "undo";
again.id = "redo";
$("#actions").append(back, again, button("Yuklab olish", "download", () => exportDialog(), { class: "btn primary" }));
$("#open").addEventListener("click", choose);
$("#safe").prepend(icon("shield-check"));
editor.init();
excel.init();
onChange(render);
engineState.listeners.add(render);
render();

// ------------------------------------------------------------ tugallanmagan ishlar

const when = (t) => new Date(t).toLocaleString("ru-RU", { day: "2-digit", month: "2-digit", hour: "2-digit", minute: "2-digit" });

async function offerWork() {
  const list = await store.unfinished();
  $("#recent").hidden = !list.length;
  $("#recent").replaceChildren(el("h2", {}, "Tugallanmagan ish"), ...list.map((w) => el("div", { class: "work" },
    el("span", {}, el("b", {}, w.name), el("small", {}, `${w.pages.length} ta sahifa, ${when(w.time)}`)),
    button("Davom ettirish", "undo-2", async () => {
      opening++;
      render();
      try {
        await store.restore(w, askPassword);
      } catch (e) {
        console.error(e);
        toast("Bu ishni tiklab bo'lmadi", true);
      }
      opening--;
      render();
    }, { class: "btn primary" }),
    button("O'chirish", "trash-2", async () => { await store.drop(w.id); offerWork(); }, { iconOnly: true, class: "btn quiet" }))),
  el("p", { class: "note" }, "Faqat shu kompyuterdagi brauzerda turadi, 7 kundan keyin o'zi o'chadi."));
}
offerWork();
