// Skaner qilingan sahifalardan matnni tanish (Tesseract, brauzer ichida).
import { call, plan } from "./core.js";

const base = new URL("../vendor/tesseract/", import.meta.url).href;
export const DPI = 300;
let worker = null, loaded = "", report = null;

async function ready(langs) {
  const key = langs.join("+");
  if (loaded === key) return worker;
  const { default: Tesseract } = await import("../vendor/tesseract/tesseract.esm.min.js");
  await worker?.terminate();
  loaded = "";
  worker = await Tesseract.createWorker(langs, 1, {
    workerPath: base + "worker.min.js", corePath: base + "core", langPath: base + "lang", workerBlobURL: false,
    logger: (m) => m.status === "recognizing text" && report?.(m.progress),
  });
  await worker.setParameters({ tessedit_pageseg_mode: "3", preserve_interword_spaces: "1", user_defined_dpi: String(DPI) });
  loaded = key;
  return worker;
}

// PNG rasmdan so'zlar: {t, x0, y0, x1, y1, c}, piksellarda
export async function recognize(png, langs, onProgress) {
  if (!langs.length) throw new Error("til tanlanmagan");
  const w = await ready(langs);
  report = onProgress;
  const { data } = await w.recognize(new Blob([png], { type: "image/png" }), {}, { blocks: true, text: false });
  report = null;
  const words = [];
  for (const b of data.blocks ?? []) for (const p of b.paragraphs) for (const l of p.lines) for (const v of l.words) {
    // jadval chiziqlari ba'zan "|" yoki "_" deb o'qiladi
    const t = v.text.replace(/^[|¦\[\]]+|[|¦\[\]]+$/g, "");
    if (!t || v.confidence < 15 || /^[|_\-—~.,'"“”‘’]+$/.test(t) && v.confidence < 60) continue;
    words.push({ t, ...v.bbox, c: v.confidence });
  }
  return words;
}

// Matnsiz (skaner) sahifalarga ko'rinmas matn qatlami tayyorlanadi: qidirish va nusxa olish mumkin bo'ladi.
// Chizilgan matni yoki tayyor qatlami bor sahifalar o'zgarmaydi.
export async function recognizePages(pages, langs, say, stopped) {
  const info = JSON.parse(await call("prepare", [JSON.stringify(plan(pages.map((p) => ({ ...p, crop: null, words: null }))))]));
  const out = [...pages], scans = info.flatMap((p, i) => (p.scan && !p.hidden && !pages[i].words ? [i] : []));
  for (const [n, i] of scans.entries()) {
    if (stopped?.()) break;
    const head = `Matn tanilmoqda: ${n + 1} / ${scans.length} sahifa`;
    say(head + "…");
    const words = await recognize(await call("page_png", [i, DPI]), langs, (p) => say(`${head}, ${Math.round(p * 100)}%`));
    const k = 72 / DPI;
    out[i] = { ...pages[i], wrot: pages[i].rot, words: words.map((w) => ({ t: w.t, x0: w.x0 * k, y0: w.y0 * k, x1: w.x1 * k, y1: w.y1 * k })) };
  }
  return out;
}
