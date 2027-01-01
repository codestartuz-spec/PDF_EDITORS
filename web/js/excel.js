// Jadvallarni topish, ekranda tekshirish va Excel'ga yuklab olish.
import { $, button, call, download, el, icon, plan, state, toast } from "./core.js";
import { langChips, langs, parseRange } from "./dialogs.js";
import { DPI, recognize } from "./ocr.js";

let results = [], active = 0, running = false, stop = false;
const range = el("input", { type: "text", placeholder: "1-3, 5" });
const force = el("input", { type: "checkbox" });
const onlyTables = el("input", { type: "checkbox" });
const single = el("input", { type: "checkbox" });
const numbers = el("input", { type: "checkbox", checked: true });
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
        blocks = JSON.parse(await call("extract", [n, JSON.stringify(words), DPI]));
      } else blocks = JSON.parse(await call("extract", [n]));
      results.push({ name: `${i + 1}-sahifa`, blocks, scan });
      renderResults();
    }
    const tables = results.reduce((s, r) => s + r.blocks.filter((b) => b.kind === "table").length, 0);
    status.textContent = tables ? `${tables} ta jadval topildi. Kataklarni shu yerda tuzatish mumkin.` : "Jadval topilmadi, matn satrma-satr olinadi.";
  } catch (e) {
    console.error(e);
    status.textContent = "Sahifani o'qib bo'lmadi. Boshqa sahifani tanlab ko'ring.";
  }
  running = false;
  bar.hidden = true;
  render();
}

async function save() {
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
      td.classList.remove("doubt");
    });
    return td;
  })))));
}

function renderResults() {
  const out = $("#result");
  if (!results.length) {
    return out.replaceChildren(el("div", { class: "empty" }, icon("table-2"),
      el("p", {}, running ? "Jadvallar qidirilmoqda…" : "Chapda sahifalarni tanlab, “Jadvallarni topish”ni bosing. Natija shu yerda chiqadi, yuklab olishdan oldin tuzatasiz.")));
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
  $("#excelRun").replaceChildren(icon(running ? "x" : "scan-text"), el("span", {}, running ? "To'xtatish" : "Jadvallarni topish"));
  $("#excelSave").disabled = running || !results.length;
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
  const go = button("Jadvallarni topish", "scan-text", run, { class: "btn primary" });
  go.id = "excelRun";
  const dl = button("Excel'ga yuklab olish", "download", save, { class: "btn mark" });
  dl.id = "excelSave";
  $("#excelForm").append(
    el("h2", {}, "Excel'ga o'tkazish"),
    el("label", { class: "field" }, "Sahifalar", range),
    el("div", { class: "field" }, "Skaner tili", langChips()),
    check(force, "Hamma sahifani rasm deb o'qish", "Oddiy PDF'dan matn buzilib chiqsa yoqing"),
    go, bar, status,
    el("hr"),
    check(onlyTables, "Faqat jadvallar"), check(single, "Hammasi bitta varaqda"), check(numbers, "Sonlarni son qilib yozish", "STIR va hisob raqamlar matn bo'lib qoladi"),
    dl);
}
