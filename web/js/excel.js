// Sahifalarni o'qish, ekranda tekshirish va Excel yoki Word'ga yuklab olish.
import { $, button, call, download, el, icon, plan, state, toast, uid } from "./core.js";
import { langChips, langs, parseRange } from "./dialogs.js";
import { DPI, recognize } from "./ocr.js";

let results = [], active = 0, running = false, stop = false, source = null;
const range = el("input", { type: "text", placeholder: "1-3, 5" });
const force = el("input", { type: "checkbox" });
const onlyTables = el("input", { type: "checkbox" });
const single = el("input", { type: "checkbox" });
const numbers = el("input", { type: "checkbox", checked: true });
const exact = el("input", { type: "checkbox" });
const status = el("p", { class: "note", role: "status" });
const bar = el("progress", { max: 1, value: 0, hidden: true });

const check = (input, title, note) => el("label", { class: "check" }, input, el("span", {}, el("b", {}, title), note && el("small", {}, note)));

async function run() {
  if (running) return void (stop = true);
  const list = parseRange(range.value || `1-${state.pages.length}`, state.pages.length);
  if (!list) return void (status.textContent = `Sahifalarni “1-3, 5” ko'rinishida yozing (1 dan ${state.pages.length} gacha).`);
  if (!langs.size) return void (status.textContent = "Kamida bitta tilni belgilang.");
  running = true;
  stop = false;
  source = [state.pages, range.value];
  const key = uid();
  results = [];
  active = 0;
  bar.hidden = false;
  render();
  try {
    const pages = list.map((i) => state.pages[i]);
    status.textContent = "Sahifalar o'qilmoqda…";
    const info = JSON.parse(await call("prepare", [JSON.stringify(plan(pages))]));
    for (const [n, i] of list.entries()) {
      if (stop) break;
      const scan = force.checked || info[n].scan;
      const head = `${i + 1}-sahifa ${scan ? "skaner, matn tanilmoqda" : "o'qilmoqda"}`;
      status.textContent = head + "…";
      bar.value = n / list.length;
      let blocks;
      if (scan) {
        const png = await call("page_png", [n, DPI, true]);
        const words = await recognize(png, [...langs], (p) => (bar.value = (n + p) / list.length));
        blocks = JSON.parse(await call("extract", [n, JSON.stringify(words), DPI, `${key}/${n}`]));
      } else blocks = JSON.parse(await call("extract", [n, null, DPI, `${key}/${n}`]));
      results.push({ name: `${i + 1}-sahifa`, key: `${key}/${n}`, blocks, scan });
      renderResults();
    }
    const tables = results.reduce((s, r) => s + r.blocks.filter((b) => b.kind === "table").length, 0);
    status.textContent = tables ? `${tables} ta jadval topildi. Kataklarni shu yerda tuzatish mumkin.` : "Jadval topilmadi. Matnning o'zi olinadi.";
  } catch (e) {
    console.error(e);
    status.textContent = "Sahifani o'qib bo'lmadi. Boshqa sahifani tanlab ko'ring.";
  }
  running = false;
  bar.hidden = true;
  render();
}

// Hali o'qilmagan bo'lsa yoki sahifalar o'zgargan bo'lsa, avval o'qiydi
async function fresh() {
  if (!results.length || source[0] !== state.pages || source[1] !== range.value) await run();
  return results.length > 0 && !stop;
}

async function saveWord() {
  if (running || !(await fresh())) return;
  running = true;
  bar.hidden = false;
  render();
  try {
    for (const [n, r] of results.entries()) {
      status.textContent = `${r.name} Word ko'rinishiga keltirilmoqda…`;
      bar.value = n / results.length;
      const edits = r.blocks.flatMap((b) => b.rows.flat()).filter((c) => c.edited && c.w).map(({ w, t }) => ({ w, t }));
      await call("word_page", [r.key, JSON.stringify(edits), exact.checked]);
    }
    const data = await call("word_file", [JSON.stringify(results.map((r) => r.key))]);
    download(data, state.name + ".docx", "application/vnd.openxmlformats-officedocument.wordprocessingml.document");
    status.textContent = "Word fayl “Yuklanmalar” papkasiga saqlandi.";
    toast("Word fayl tayyor, “Yuklanmalar” papkasiga saqlandi.");
  } catch (e) {
    console.error(e);
    status.textContent = "";
    toast("Word fayl tayyorlanmadi", true);
  }
  running = false;
  bar.hidden = true;
  render();
}

async function save() {
  if (running || !(await fresh())) return;
  let sheets = results.map((r) => ({ name: r.name, blocks: onlyTables.checked ? r.blocks.filter((b) => b.kind === "table") : r.blocks })).filter((s) => s.blocks.length);
  if (!sheets.length) return toast("Saqlanadigan jadval yo'q", true);
  if (single.checked) sheets = [{ name: "Hammasi", blocks: sheets.flatMap((s) => s.blocks) }];
  try {
    const data = await call("xlsx", [JSON.stringify(sheets), numbers.checked]);
    download(data, state.name + ".xlsx", "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet");
    toast("Excel fayl tayyor, “Yuklanmalar” papkasiga saqlandi.");
  } catch {
    toast("Excel fayl tayyorlanmadi", true);
  }
}

function tableNode(block) {
  const text = block.kind === "text";
  return el("table", { class: text ? "plain" : "" }, el("tbody", {}, block.rows.map((row) => el("tr", {}, row.map((c) => {
    const td = el("td", { rowSpan: c.rs ?? 1, colSpan: c.cs ?? 1, contentEditable: "plaintext-only", spellcheck: false, class: c.c < 70 ? "doubt" : "" }, c.t);
    td.addEventListener("input", () => {
      c.t = td.innerText.trim();
      delete c.c;
      c.edited = true;
      td.classList.remove("doubt");
    });
    return td;
  })))));
}

function renderResults() {
  const out = $("#result");
  if (!results.length) {
    return out.replaceChildren(el("div", { class: "empty" }, icon("table-2"),
      el("p", {}, running ? "Sahifalar o'qilmoqda…" : "Chapda sahifalarni tanlab, “Sahifalarni o'qish”ni bosing. Natija shu yerda chiqadi, yuklab olishdan oldin xatosini tuzatasiz.")));
  }
  active = Math.min(active, results.length - 1);
  const r = results[active], blocks = onlyTables.checked ? r.blocks.filter((b) => b.kind === "table") : r.blocks;
  const doubt = r.blocks.some((b) => b.rows.some((row) => row.some((c) => c.c < 70)));
  out.replaceChildren(
    el("div", { class: "tabs", role: "tablist" }, results.map((s, i) => el("button", { type: "button", role: "tab", "aria-selected": String(i === active), onclick: () => { active = i; renderResults(); } }, s.name))),
    el("div", { class: "grid" },
      doubt && el("p", { class: "doubtnote" }, icon("triangle-alert"), "Sariq kataklar aniq o'qilmadi, asl hujjat bilan solishtiring."),
      blocks.length ? blocks.map(tableNode) : el("p", { class: "note" }, "Bu sahifada hech narsa topilmadi.")));
}

export function render() {
  $("#excelRun").replaceChildren(icon(running ? "x" : "scan-text"), el("span", {}, running ? "To'xtatish" : "Sahifalarni o'qish"));
  $("#excelSave").disabled = $("#wordSave").disabled = running;
  range.placeholder = `1-${state.pages.length}`;
  renderResults();
}

export function enter() {
  const chosen = state.pages.map((p, i) => (state.selected.has(p.id) ? i + 1 : 0)).filter(Boolean);
  if (chosen.length) range.value = chosen.join(", ");
  render();
}

export function init() {
  onlyTables.addEventListener("change", renderResults);
  const go = button("Sahifalarni o'qish", "scan-text", run, { class: "btn primary" });
  go.id = "excelRun";
  const dl = button("Excel'ga yuklab olish", "download", save, { class: "btn mark" });
  dl.id = "excelSave";
  const doc = button("Word'ga yuklab olish", "download", saveWord, { class: "btn mark" });
  doc.id = "wordSave";
  $("#excelForm").append(
    el("h2", {}, "Excel va Word'ga o'tkazish"),
    el("label", { class: "field" }, "Sahifalar", range),
    el("div", { class: "field" }, "Skaner tili", langChips()),
    check(force, "Hamma sahifani rasm deb o'qish", "Oddiy PDF'dan matn buzilib chiqsa yoqing"),
    go, bar, status,
    el("hr"),
    el("h2", {}, "Word"),
    check(exact, "Sahifa rasm bo'lib tushsin", "Ko'rinishi aynan o'zidek, lekin matni o'zgarmaydi"), doc,
    el("hr"),
    el("h2", {}, "Excel"),
    check(onlyTables, "Faqat jadvallar"), check(single, "Hammasi bitta varaqda"), check(numbers, "Sonlarni son qilib yozish", "STIR va hisob raqamlar matn bo'lib qoladi"),
    dl);
}
