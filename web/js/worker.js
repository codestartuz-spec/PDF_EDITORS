// Python yadrosi alohida oqimda ishlaydi, shuning uchun sahifa qotib qolmaydi.
import { loadPyodide } from "../vendor/pyodide/pyodide.mjs";

const vendor = new URL("../vendor/", import.meta.url).href;
const MODULES = ["geometry", "fonts", "page", "content", "redact", "scan", "tables", "sheets", "word", "shrink", "engine"];
let py, engine, wheels;
const extras = {};

const ready = (async () => {
  const step = (done) => postMessage({ progress: done });
  step(0.05);
  py = await loadPyodide({ indexURL: vendor + "pyodide/" });
  step(0.5);
  wheels = await (await fetch(vendor + "wheels/index.json?v=2")).json();
  const quiet = { messageCallback() {} };
  const [sources] = await Promise.all([
    Promise.all(MODULES.map(async (m) => [m, await (await fetch(new URL(`../engine/${m}.py`, import.meta.url))).text()])),
    py.loadPackage(["numpy", "pillow", vendor + "wheels/" + wheels.pypdfium2, vendor + "wheels/" + wheels.pypdf], quiet),
  ]);
  step(0.85);
  py.FS.mkdir("/engine");
  py.FS.mkdir("/fonts");
  for (const [name, code] of sources) py.FS.writeFile(`/engine/${name}.py`, code);
  py.runPython("import sys; sys.path.insert(0, '/engine')");
  engine = py.pyimport("engine");
  step(1);
})();

const extra = (name, url) => (extras[name] ??= py.loadPackage(url ?? name, { messageCallback() {} }));

async function needFiles(names) {
  await Promise.all(names.filter((f) => !py.FS.analyzePath("/fonts/" + f).exists).map(async (f) => {
    py.FS.writeFile("/fonts/" + f, new Uint8Array(await (await fetch(vendor + "fonts/" + f)).arrayBuffer()));
  }));
}

async function needFonts(plan, subset) {
  await needFiles(JSON.parse(engine.fonts_needed(plan)));
  if (subset && engine.fonts_needed(plan) !== "[]") await extra("fonttools");
}

// Har bir buyruqdan oldin nima kerakligi
const before = {
  render: (a) => needFonts(JSON.stringify([{ edits: JSON.parse(a[3] ?? "[]") }])),
  lift: (a) => needFonts(JSON.stringify([{ edits: JSON.parse(a[2]) }]), true),
  word_page: () => needFiles(["LiberationSerif-Regular.ttf", "LiberationSerif-Bold.ttf", "LiberationSans-Regular.ttf", "LiberationSans-Bold.ttf"]),
  snip: (a) => needFonts(JSON.stringify([{ edits: JSON.parse(a[2]) }])),
  prepare: (a) => needFonts(a[0]),
  build: (a) => needFonts(a[0], true),
  build_images: (a) => needFonts(a[0], true),
  build_many: (a) => needFonts(JSON.stringify(JSON.parse(a[0]).flat()), true),
  xlsx: () => extra("xlsxwriter", vendor + "wheels/" + wheels.xlsxwriter),
};

function toJs(value) {
  if (!value?.toJs) return value;
  const out = value.toJs();
  value.destroy();
  return out;
}

let chain = ready;
onmessage = ({ data: { id, fn, args } }) => {
  chain = chain.then(async () => {
    try {
      await before[fn]?.(args);
      const result = toJs(engine[fn](...args));
      const parts = Array.isArray(result) ? result : [result];
      postMessage({ id, result }, parts.filter((p) => p instanceof Uint8Array).map((p) => p.buffer));
    } catch (e) {
      postMessage({ id, error: String(e?.message ?? e) });
    }
  }, (e) => postMessage({ id, error: String(e) }));
};
ready.catch((e) => postMessage({ fatal: String(e?.message ?? e) }));
