// Ishni shu brauzerning o'z xotirasida (IndexedDB) saqlab borish. Serverga hech narsa yuborilmaydi.
import { adopt, assets, call, notify, onChange, state, uid } from "./core.js";

const KEEP_DAYS = 7, KEEP_COUNT = 3;
let session = uid(), timer = null, saving = null, again = false, broken = false, release = null;
const stored = new Set(); // shu ish uchun yozib bo'lingan hujjat va rasmlar

const wait = (req) => new Promise((ok, no) => { req.onsuccess = () => ok(req.result); req.onerror = () => no(req.error); });
let base = null;
const open = () => (base ??= new Promise((ok, no) => {
  const req = indexedDB.open("pdf-muharrir", 1);
  req.onupgradeneeded = () => {
    req.result.createObjectStore("work");   // ish: nomi, sahifalar rejasi, vaqti
    req.result.createObjectStore("parts");  // [ish, tur, id] -> baytlar
  };
  req.onsuccess = () => ok(req.result);
  req.onerror = () => no(req.error);
}));

async function tx(names, mode, work) {
  const t = (await open()).transaction(names, mode, { durability: "relaxed" });
  const done = new Promise((ok, no) => { t.oncomplete = ok; t.onerror = t.onabort = () => no(t.error); });
  const result = await work(...names.map((n) => t.objectStore(n)));
  await done;
  return result;
}

const range = (id) => IDBKeyRange.bound([id], [id, []]);

// Ochiq turgan oynalarning ishlari boshqa oynada "tugallanmagan" bo'lib ko'rinmasin
function hold(id) {
  release?.();
  navigator.locks?.request("ish-" + id, () => new Promise((done) => (release = done)));
}
hold(session);

export const isSafe = () => !timer && !saving && !broken;

async function save() {
  timer = null;
  if (saving) return void (again = true);
  saving = (async () => {
    const pages = state.pages;
    if (!pages.length) return;
    const need = new Map();
    for (const p of pages) {
      need.set("doc|" + p.doc, () => call("doc_bytes", [p.doc], { low: true }).then((data) => ({ data, pass: state.locked.has(p.doc) })));
      for (const e of p.edits) {
        if (e.type === "image") need.set("asset|" + e.src, () => call("asset_bytes", [e.src], { low: true }).then((data) => ({ data, view: assets.get(e.src).blob })));
      }
    }
    for (const [key, read] of need) {
      if (stored.has(key)) continue;
      const value = await read();
      await tx(["parts"], "readwrite", (parts) => void parts.put(value, [session, key]));
      stored.add(key);
    }
    for (const key of stored) {
      if (need.has(key)) continue;
      await tx(["parts"], "readwrite", (parts) => void parts.delete([session, key]));
      stored.delete(key);
    }
    await tx(["work"], "readwrite", (work) => void work.put({ name: state.name, pages, current: state.current, time: Date.now() }, session));
  })();
  try {
    await saving;
  } catch (e) {
    console.warn("Ish saqlanmadi", e);
    broken = true; // joy yetmasa yoki brauzer ruxsat bermasa: yopishdan oldin ogohlantiriladi
  }
  saving = null;
  if (again) {
    again = false;
    later();
  }
}

let last = state.pages;
function later() {
  clearTimeout(timer);
  timer = setTimeout(save, 1200);
}
onChange(() => {
  if (state.pages === last || broken) return;
  last = state.pages;
  if (last.length) later();
  else drop(session).then(() => stored.clear());
});
addEventListener("visibilitychange", () => document.hidden && timer && (clearTimeout(timer), save()));

export async function drop(id) {
  try {
    await tx(["work", "parts"], "readwrite", (work, parts) => {
      work.delete(id);
      parts.delete(range(id));
    });
  } catch { /* brauzer xotirasi yopiq */ }
}

// Oldingi, hozir hech qaysi oynada ochiq bo'lmagan ishlar; eskilari o'chiriladi
export async function unfinished() {
  try {
    const held = new Set(((await navigator.locks?.query())?.held ?? []).map((l) => l.name));
    const list = await tx(["work"], "readonly", async (work) => {
      const [keys, values] = await Promise.all([wait(work.getAllKeys()), wait(work.getAll())]);
      return keys.map((id, i) => ({ id, ...values[i] }));
    });
    const free = list.filter((w) => w.id !== session && !held.has("ish-" + w.id)).sort((a, b) => b.time - a.time);
    const fresh = free.filter((w, i) => i < KEEP_COUNT && Date.now() - w.time < KEEP_DAYS * 864e5);
    for (const w of free) if (!fresh.includes(w)) await drop(w.id);
    return fresh;
  } catch {
    return [];
  }
}

// askPassword(nom, yana) - parolli hujjat uchun; parolning o'zi saqlanmaydi
export async function restore(work, askPassword) {
  const parts = await tx(["parts"], "readonly", async (store) => {
    const [keys, values] = await Promise.all([wait(store.getAllKeys(range(work.id))), wait(store.getAll(range(work.id)))]);
    return keys.map((k, i) => [k[1], values[i]]);
  });
  for (const [key, { data, view, pass }] of parts) {
    const [kind, id] = key.split("|");
    if (kind === "asset") {
      await call("add_asset", [id, data]);
      await adopt(id, view);
      continue;
    }
    let res = JSON.parse(await call("open_pdf", [id, data]));
    for (let wrong = false; res.error === "password"; wrong = true) {
      const word = await askPassword(work.name, wrong);
      if (word == null) return false;
      res = JSON.parse(await call("open_pdf", [id, data, word]));
    }
    if (res.error) throw new Error(res.error);
    if (pass) state.locked.add(id);
  }
  session = work.id;
  hold(session);
  stored.clear();
  parts.forEach(([key]) => stored.add(key));
  Object.assign(state, { name: work.name, pages: work.pages, current: work.current ?? 0, dirty: true });
  last = state.pages;
  notify();
  return true;
}
