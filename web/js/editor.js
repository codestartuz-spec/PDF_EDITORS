// Taxrirlash oynasi: bitta sahifa, asboblar va tanlangan narsaning sozlamalari.
import { $, FAMILIES, addAsset, adopt, around, assets, blankPage, button, call, commit, cssFont, download, el, icon, measure, notify, state, toLocal, toView, toast, uid, updatePage } from "./core.js";
import { choosePage, cropImage, pickFile, signature } from "./dialogs.js";
import { overlays, paint, place, thumb } from "./paper.js";

const TOOLS = [
  ["select", "Tanlash", "mouse-pointer-2", "Qo'shilgan narsani bosib tanlang, suring yoki burchagidan o'lchamini o'zgartiring."],
  ["retext", "Matnni o'zgartirish", "text-cursor-input", "Satrni bosib yozing, ushlab suring, burchagidan tortib kattalashtiring. Enter saqlaydi, Esc bekor qiladi."],
  ["move", "Surish", "move", "Jadval yoki abzasni bosing yoki kerakli joyning atrofini chizing. Keyin suring, burchagidan torting yoki o'ngdagi tugma bilan boshqa sahifaga o'tkazing."],
  ["text", "Matn qo'shish", "type", "Yangi matn turadigan joyni bosing."],
  ["image", "Rasm", "image", ""],
  ["sign", "Imzo", "signature", ""],
  ["erase", "O'chirish", "eraser", "O'chiriladigan joyni belgilang. Ostidagi matn fayldan butunlay olib tashlanadi."],
  ["highlight", "Belgilash", "highlighter", "Ajratib ko'rsatiladigan joyni belgilang."],
  ["snip", "Rasm qilib olish", "scissors", "Sahifaning bir bo'lagini belgilang, keyin o'ngdan tanlang: rasm fayl qilib saqlash, nusxalash yoki boshqa sahifaga qo'yish."],
  ["crop", "Chetini kesish", "crop", "Sahifaning qoladigan qismini belgilang."],
];
const ui = { tool: "select", item: null, line: null, block: null, zoom: 0, erase: "#ffffff", mark: "#ffe45c", style: { family: "sans", size: 14, bold: false, italic: false, color: "#000000" } };
let clipboard = null, scale = 1, drawn = {}, railNodes = new Map();

const page = () => state.pages[state.current];
const item = () => page()?.edits.find((e) => e.id === ui.item);
const setEdits = (edits) => updatePage(page().id, { edits });
const patch = (id, change) => setEdits(page().edits.map((e) => (e.id === id ? { ...e, ...change } : e)));

function addItem(e) {
  e.id = uid();
  ui.item = e.id;
  setEdits([...page().edits, e]);
}

function setTool(tool) {
  closeInput();
  if (tool === "image") return insertImage();
  if (tool === "sign") return insertSignature();
  ui.tool = tool;
  if (tool !== "select") ui.item = null;
  ui.line = ui.block = null;
  render();
}

// ------------------------------------------------------------ rasm va imzo

function centerOf(p) {
  const [x, y, w, h] = p.crop ?? [0, 0, p.w, p.h];
  return [x + w / 2, y + h / 2, w, h];
}

function placeImage(src, width) {
  const p = page(), [cx, cy, w, h] = centerOf(p), a = assets.get(src);
  const k = Math.min(width ?? Infinity, a.w * 0.75, (p.rot % 180 ? h : w) * 0.6, ((p.rot % 180 ? w : h) * 0.6 * a.w) / a.h) / a.w;
  ui.tool = "select";
  addItem({ type: "image", src, cx, cy, w: a.w * k, h: a.h * k, angle: -p.rot });
}

export async function insertImage(file) {
  file ??= await pickFile("image/*");
  const blob = file && (await cropImage(file));
  if (blob) placeImage(await addAsset(blob));
}

async function insertSignature() {
  const blob = await signature();
  if (blob) placeImage(await addAsset(blob), 150);
}

// ------------------------------------------------------------ mavjud matn

const lineCache = new Map();
function linesOf(p) {
  const key = p.doc + "|" + p.page;
  if (!lineCache.has(key)) {
    lineCache.set(key, call("lines", [p.doc, p.page]).then(JSON.parse).catch(() => []));
  }
  return lineCache.get(key);
}

// Jadval bilan birga surilgan satr ekranda yangi joyida ko'rinadi (redact.moved bilan bir xil hisob)
function shiftOf(p, leaf) {
  let t = [1, 1, 0, 0];
  for (const e of p.edits) {
    if (e.type !== "move" || !e.objs.includes(leaf)) continue;
    const [bx, by, bw, bh] = e.box, sx = e.w / Math.max(bw, 0.01), sy = e.h / Math.max(bh, 0.01);
    t = [t[0] * sx, t[1] * sy, t[2] * sx + e.x - bx * sx, t[3] * sy + e.y - by * sy];
  }
  return t;
}

const editOf = (p, line) => p.edits.find((e) => e.type === "retext" && e.objs[0] === line.objs[0]);
const isGone = (p, line) => p.edits.some((e) => e.type === "move" && e.gone && e.objs.includes(line.objs[0]));

// Satrning ekrandagi o'rni: asos chizig'i boshi, o'lchami va uzunligi
function shape(p, line, cur = editOf(p, line) ?? line) {
  const [sx, sy, tx, ty] = shiftOf(p, line.objs[0]);
  const wide = (e) => measure({ ...e, size: 100 }).w || 1;
  const ratio = cur.text === line.text && cur.family === line.family && cur.bold === line.bold ? 1 : cur.text ? wide(cur) / wide(line) : 0.2;
  return { x: cur.x * sx + tx, y: cur.y * sy + ty, size: cur.size * sy, width: (line.width * ratio * cur.size * sx) / line.size, angle: cur.angle };
}

const UP = 0.82, DOWN = 0.24; // harf balandligi asos chizig'idan tepaga va pastga
const shapeStyle = (s) => ({
  left: s.x + "px", top: s.y - UP * s.size + "px", width: Math.max(s.width, 3) + "px", height: (UP + DOWN) * s.size + "px",
  transformOrigin: `0 ${UP * s.size}px`, transform: `rotate(${s.angle}deg)`,
});

const handles = (flip, sides) => [-1, 0, 1].flatMap((x) => [-1, 0, 1].map((y) => [x, y])).filter(([x, y]) => (x && y) || (sides && (x || y))).map(([x, y]) => el("i", {
  class: "handle", data: { x, y }, style: {
    left: 50 + 50 * x + "%", top: 50 + 50 * y + "%",
    cursor: x && y ? (x * y > 0 !== flip ? "nwse-resize" : "nesw-resize") : !x !== flip ? "ns-resize" : "ew-resize",
  },
}));

let shown = []; // shu sahifadagi satrlar
const activeLine = () => shown.find((l) => l.objs[0] === ui.line);

async function showLines(layer) {
  const p = page();
  const lines = await linesOf(p);
  if (page() !== p || ui.tool !== "retext" || !layer.isConnected) return;
  const first = shown !== lines;
  shown = lines;
  if (!lines.length) {
    $("#hint").textContent = "Bu sahifada matn yo'q, u rasm (skaner). “Surish” bilan bo'lagini suring yoki “O'chirish” va “Matn qo'shish” bilan qayta yozing.";
  }
  layer.replaceChildren(...lines.filter((l) => !isGone(p, l)).map((line) => {
    const edit = editOf(p, line);
    return el("button", {
      type: "button", class: "line" + (edit ? " changed" : ""), style: shapeStyle(shape(p, line)), title: edit?.text ?? line.text, data: { line: line.objs[0] },
      onclick: (ev) => ev.detail === 0 && editLine(line), // klaviatura; sichqonchani pointerDown ushlaydi
    });
  }));
  const on = activeLine();
  if (on) {
    layer.append(el("div", { class: "frame", style: shapeStyle(shape(p, on)) },
      el("i", { class: "grip", title: "Surish" }, icon("move")), handles(Math.abs(Math.round(on.angle / 90)) % 2 === 1 !== (p.rot % 180 === 90))));
  }
  if (first && on) drawPanel();
}

// Satrga o'zgarish kiritadi: birinchi marta bo'lsa, yangi tahrir ochadi
function changeLine(line, change) {
  const p = page(), edit = editOf(p, line);
  const { objs, x, y, angle, size, family, bold, italic, color, text } = line;
  const next = { type: "retext", id: uid(), objs, x, y, angle, size, family, bold, italic, color, text, orig: text, ox: x, oy: y, osize: size, keepFont: true, ...edit, ...change };
  const same = next.keepFont && ["x", "y", "size", "text"].every((k) => next[k] === line[k]);
  setEdits([...p.edits.filter((e) => e !== edit), ...(same ? [] : [next])]);
}

let input = null;
function closeInput(save = true) {
  if (!input) return;
  const { node, done } = input;
  input = null;
  const text = node.innerText.replace(/\n$/, "").replace(/\u00a0/g, " ");
  node.remove();
  done(save ? text : null);
}

function openInput(node, text, done, multiline) {
  closeInput();
  node.contentEditable = "plaintext-only";
  node.spellcheck = false;
  node.textContent = text;
  node.classList.add("typing");
  node.setAttribute("role", "textbox");
  node.setAttribute("aria-label", "Matn");
  input = { node, done };
  node.addEventListener("keydown", (ev) => {
    ev.stopPropagation();
    if (ev.key === "Escape") closeInput(false);
    if (ev.key === "Enter" && (!multiline || ev.ctrlKey)) {
      ev.preventDefault();
      closeInput();
    }
  });
  // sozlamalar paneliga o'tilganda yozish oynasi yopilmaydi: u yerdagi tugma avval matnni saqlaydi
  node.addEventListener("blur", (ev) => input?.node === node && !ev.relatedTarget?.closest?.("#panel") && closeInput());
  $("#stage .paper").append(node);
  node.focus();
  getSelection().selectAllChildren(node);
}

const ASCENT = { sans: 0.905, serif: 0.891, mono: 0.833 }, DESCENT = { sans: 0.212, serif: 0.216, mono: 0.3 };

function editLine(line) {
  closeInput();
  ui.line = line.objs[0];
  render();
  const p = page(), cur = editOf(p, line) ?? line, s = shape(p, line);
  const base = (1.2 - ASCENT[cur.family] - DESCENT[cur.family]) / 2 + ASCENT[cur.family];
  const node = el("div", {
    class: "input", style: {
      left: s.x + "px", top: s.y - base * s.size + "px", font: cssFont(cur, s.size), lineHeight: 1.2, color: cur.color, minWidth: s.width + "px",
      transformOrigin: `0 ${base * s.size}px`, transform: `rotate(${s.angle}deg)`,
    },
  });
  // och rangli yozuv oq fonda ko'rinmay qolmasin
  const light = parseInt(cur.color.slice(1, 3), 16) + parseInt(cur.color.slice(3, 5), 16) + parseInt(cur.color.slice(5), 16) > 600;
  if (light) node.style.background = "#3a4250";
  openInput(node, cur.text, (text) => (text == null || text === cur.text ? render() : changeLine(line, { text })));
}

function editText(e, fresh) {
  const node = el("div", { class: "input free", style: { font: cssFont(e), lineHeight: 1.2, color: e.color } });
  const [x, y] = around(e.cx, e.cy, -e.w / 2, -e.h / 2, e.angle);
  Object.assign(node.style, { left: x + "px", top: y + "px", transformOrigin: "0 0", transform: `rotate(${e.angle}deg)` });
  $(`#stage [data-id="${e.id}"]`)?.remove();
  openInput(node, e.text, (text) => {
    if (fresh) {
      if (text?.trim()) addItem(resized({ ...e, text }));
      else render();
    } else if (text == null || text === e.text) render();
    else if (!text.trim()) setEdits(page().edits.filter((k) => k.id !== e.id));
    else patch(e.id, resized({ ...e, text }));
  }, true);
}

// O'lcham o'zgarsa ham matnning chap yuqori burchagi joyida qoladi
function resized(e) {
  const [x, y] = around(e.cx, e.cy, -e.w / 2, -e.h / 2, e.angle);
  const { w, h } = measure(e);
  const [cx, cy] = around(x, y, w / 2, h / 2, e.angle);
  return { ...e, w, h, cx, cy };
}

// ------------------------------------------------------------ sichqoncha

function point(ev) {
  const r = $("#stage .sheet").getBoundingClientRect(), p = page();
  const [x, y] = toLocal((ev.clientX - r.left) / scale, (ev.clientY - r.top) / scale, p.rot, p.w, p.h);
  return [Math.max(0, Math.min(x, p.w)), Math.max(0, Math.min(y, p.h))];
}

function track(ev, move, end) {
  const target = $("#stage .sheet");
  target.setPointerCapture(ev.pointerId);
  const stop = (e) => {
    target.removeEventListener("pointermove", move);
    target.removeEventListener("pointerup", stop);
    target.removeEventListener("pointercancel", stop);
    end(e);
  };
  target.addEventListener("pointermove", move);
  target.addEventListener("pointerup", stop);
  target.addEventListener("pointercancel", stop);
}

function pointerDown(ev) {
  if (ev.button || ev.target.closest(".input")) return;
  const wasTyping = !!input, grabbed = ev.target.closest(".handle"), grip = ev.target.closest(".grip"), onLine = ev.target.closest(".line");
  const onFrame = ev.target.closest(".frame");
  closeInput();
  const p = page(), start = point(ev);
  ev.preventDefault();

  if (ui.tool === "retext") return lineDown(ev, start, grabbed, grip, onLine);
  if (ui.tool === "move") return blockDown(ev, start, grabbed, onFrame);
  if (ui.tool === "snip" && ui.block) {
    ui.block = null;
    render();
  }

  if (ui.tool === "text") {
    if (wasTyping) return;
    const e = resized({ type: "text", text: "", ...ui.style, cx: start[0], cy: start[1], w: 0, h: 0, angle: -p.rot });
    return editText(e, true);
  }
  if (["erase", "highlight", "snip", "crop"].includes(ui.tool)) {
    const box = el("div", { class: "drag " + ui.tool });
    $("#stage .paper").append(box);
    let rect;
    return track(ev, (m) => {
      const q = point(m);
      rect = [Math.min(start[0], q[0]), Math.min(start[1], q[1]), Math.abs(q[0] - start[0]), Math.abs(q[1] - start[1])];
      Object.assign(box.style, { left: rect[0] + "px", top: rect[1] + "px", width: rect[2] + "px", height: rect[3] + "px" });
    }, () => {
      box.remove();
      if (rect && rect[2] > 3 && rect[3] > 3) finishRect(rect);
    });
  }
  if (ui.tool !== "select") return;

  const handle = grabbed;
  const hit = ev.target.closest(".item");
  if (!handle && !hit) {
    if (ui.item) {
      ui.item = null;
      render();
    }
    return;
  }
  const id = handle ? ui.item : hit.dataset.id;
  const e = p.edits.find((k) => k.id === id);
  if (ui.item !== id) {
    ui.item = id;
    render();
  }
  let next = e;
  track(ev, (m) => {
    const q = point(m), dx = q[0] - start[0], dy = q[1] - start[1];
    if (!handle && Math.hypot(dx, dy) * scale < 3 && next === e) return;
    next = handle ? stretch(e, +handle.dataset.x, +handle.dataset.y, dx, dy)
      : "cx" in e ? { ...e, cx: e.cx + dx, cy: e.cy + dy } : { ...e, x: e.x + dx, y: e.y + dy };
    drawItems({ ...p, edits: p.edits.map((k) => (k === e ? next : k)) });
  }, () => next !== e && patch(id, next));
}

// Surilayotgan qismning ekrandagi nusxasi: yadro qayta chizguncha u qo'l ostida yuradi
function ghostOf(box) {
  const src = $("#stage .paper > canvas"), p = page(), k = src.width / p.w;
  const [x, y, w, h] = [Math.max(box[0] - 1, 0), Math.max(box[1] - 1, 0), box[2] + 2, box[3] + 2];
  const canvas = el("canvas", { class: "ghost", width: Math.max(1, Math.round(w * k)), height: Math.max(1, Math.round(h * k)) });
  canvas.getContext("2d").drawImage(src, x * k, y * k, w * k, h * k, 0, 0, canvas.width, canvas.height);
  const veil = el("div", { class: "veil", style: { left: x + "px", top: y + "px", width: w + "px", height: h + "px" } });
  return { veil, canvas, move: (b) => Object.assign(canvas.style, { left: b[0] - 1 + "px", top: b[1] - 1 + "px", width: b[2] + 2 + "px", height: b[3] + 2 + "px" }) };
}

// ------------------------------------------------------------ mavjud satrni surish va kattalashtirish

function lineDown(ev, start, handle, grip, onLine) {
  const line = handle || grip ? activeLine() : onLine && shown.find((l) => l.objs[0] === +onLine.dataset.line);
  if (!line) {
    if (ui.line != null) {
      ui.line = null;
      render();
    }
    return;
  }
  const p = page(), from = shape(p, line), cur = editOf(p, line) ?? line;
  const [sx, sy, tx, ty] = shiftOf(p, line.objs[0]);
  let next = null, ghost = null;
  const bounds = (s) => {
    const pts = [[0, -UP], [0, DOWN]].flatMap(([, v]) => [0, s.width].map((u) => around(s.x, s.y, u, v * s.size, s.angle)));
    const xs = pts.map((q) => q[0]), ys = pts.map((q) => q[1]);
    return [Math.min(...xs), Math.min(...ys), Math.max(...xs) - Math.min(...xs), Math.max(...ys) - Math.min(...ys)];
  };
  track(ev, (m) => {
    const q = point(m), dx = q[0] - start[0], dy = q[1] - start[1];
    if (!next && Math.hypot(dx, dy) * scale < 4) return;
    if (!ghost) {
      ui.line = line.objs[0];
      ghost = ghostOf(bounds(from));
      $("#stage .lines").replaceChildren(ghost.veil, ghost.canvas, el("div", { class: "frame" }));
    }
    if (handle) {
      const hx = +handle.dataset.x, hy = +handle.dataset.y, high = (UP + DOWN) * from.size;
      const [ux, uy] = around(0, 0, dx, dy, -from.angle);
      const k = Math.max(3 / from.size, ((from.width + hx * ux) / from.width + (high + hy * uy) / high) / 2);
      const grow = from.size * (k - 1); // qarama-qarshi burchak joyida qoladi
      const [x, y] = around(from.x, from.y, hx < 0 ? -from.width * (k - 1) : 0, hy > 0 ? UP * grow : -DOWN * grow, from.angle);
      next = { ...from, x, y, size: from.size * k, width: from.width * k };
    } else next = { ...from, x: from.x + dx, y: from.y + dy };
    ghost.move(bounds(next));
    Object.assign($("#stage .lines .frame").style, shapeStyle(next));
  }, () => {
    if (!next) return grip || handle ? render() : editLine(line);
    changeLine(line, { x: (next.x - tx) / sx, y: (next.y - ty) / sy, size: handle ? next.size / sy : cur.size });
  });
}

// ------------------------------------------------------------ jadval yoki belgilangan qismni surish

const block = () => (item()?.type === "move" ? item() : ui.block);
const boxOf = (e) => [e.x, e.y, e.w, e.h];

function saveBlock(next) {
  if (next.scan) return liftScan(next);
  if (ui.block) {
    ui.block = null;
    addItem({ ...next, type: "move" });
  } else patch(next.id, next);
}

function blockDown(ev, start, handle, onFrame) {
  const e = block();
  if (e && (handle || onFrame)) {
    const ghost = ghostOf(boxOf(e)), frame = $("#stage .items .frame");
    let next = e;
    return track(ev, (m) => {
      const q = point(m), dx = q[0] - start[0], dy = q[1] - start[1];
      if (next === e && Math.hypot(dx, dy) * scale < 3) return;
      if (next === e) frame.before(ghost.veil, ghost.canvas);
      next = handle ? stretch(e, +handle.dataset.x, +handle.dataset.y, dx, dy, true) : { ...e, x: e.x + dx, y: e.y + dy };
      ghost.move(boxOf(next));
      Object.assign(frame.style, { left: next.x + "px", top: next.y + "px", width: next.w + "px", height: next.h + "px" });
    }, () => next !== e && saveBlock(next));
  }
  const box = el("div", { class: "drag" });
  $("#stage .paper").append(box);
  let rect = null;
  track(ev, (m) => {
    const q = point(m);
    rect = [Math.min(start[0], q[0]), Math.min(start[1], q[1]), Math.abs(q[0] - start[0]), Math.abs(q[1] - start[1])];
    Object.assign(box.style, { left: rect[0] + "px", top: rect[1] + "px", width: rect[2] + "px", height: rect[3] + "px" });
  }, () => {
    box.remove();
    pickBlock(rect && rect[2] * scale > 4 && rect[3] * scale > 4 ? rect : [...start, 0, 0]);
  });
}

async function pickBlock(rect) {
  const p = page();
  ui.item = ui.block = null;
  render();
  try {
    const got = JSON.parse(await call("pick", [p.doc, p.page, JSON.stringify(p.edits), ...rect]));
    if (page() !== p || ui.tool !== "move") return;
    if (got.objs.length) {
      const key = String([...got.objs].sort());
      const old = p.edits.find((e) => e.type === "move" && !e.gone && String([...e.objs].sort()) === key);
      const last = p.edits.filter((e) => e.type === "move").at(-1);
      if (old && old === last) ui.item = old.id;
      else ui.block = { ...got, x: got.box[0], y: got.box[1], w: got.box[2], h: got.box[3] };
      return render();
    }
    if (got.image && rect[2]) {
      const [x, y, w, h] = rect;
      ui.block = { scan: true, objs: [], box: rect, x, y, w, h };
      return render();
    }
    toast(got.image ? "Bu skaner. Kerakli joyning atrofini chizib belgilang." : "Bu joyda suriladigan narsa yo'q");
  } catch {
    toast("Bu qismni belgilab bo'lmadi", true);
  }
}

// Qog'oz rangi: bo'lak chetidagi nuqtalarning o'rtachasi
async function paperColor(blob) {
  const bitmap = await createImageBitmap(blob), W = bitmap.width, H = bitmap.height, g = el("canvas", { width: W, height: H }).getContext("2d");
  g.drawImage(bitmap, 0, 0);
  const d = g.getImageData(0, 0, W, H).data, edge = [[], [], []];
  for (let i = 0; i < W * H; i++) {
    const cx = i % W, cy = (i / W) | 0;
    if (cx && cy && cx < W - 1 && cy < H - 1) continue;
    for (let c = 0; c < 3; c++) edge[c].push(d[i * 4 + c]);
  }
  return "#" + edge.map((v) => v.sort((a, b) => a - b)[v.length >> 1].toString(16).padStart(2, "0")).join("");
}

const snapshot = async (p, box, kind, everything, rot = 0) =>
  new Blob([await call("snip", [p.doc, p.page, JSON.stringify(p.edits), ...box, kind, rot, everything])], { type: "image/" + kind.toLowerCase() });

// Belgilangan qismdan alohida narsa yasaydi. hide(edits) - o'sha qismni asl joyidan olib tashlaydigan tahrirlar.
// Oddiy PDF'da matn matnligicha, chiziq chiziqligicha qoladi; skanerda esa rasm bo'lagi bo'ladi.
async function detach(p, b) {
  const box = boxOf(b), id = uid();
  if (b.scan || b.shot) {
    const blob = await snapshot(p, box, "JPEG", !!b.shot), [x, y, w, h] = box;
    const src = await addAsset(blob), color = b.scan ? await paperColor(blob) : null;
    return {
      piece: { type: "image", id, src, cx: x + w / 2, cy: y + h / 2, w, h, angle: 0 },
      hide: (edits) => [...edits, { type: "erase", id: uid(), x, y, w, h, color }],
    };
  }
  const src = uid();
  const [png, x, y, w, h] = await call("lift", [p.doc, p.page, JSON.stringify(p.edits), JSON.stringify(b.objs), ...box, src]);
  await adopt(src, new Blob([png], { type: "image/png" }));
  return {
    piece: { type: "image", piece: true, id, src, cx: x + w / 2, cy: y + h / 2, w, h, angle: 0 },
    hide: (edits) => (b.id ? edits.map((e) => (e.id === b.id ? { ...e, gone: true } : e)) : [...edits, { ...b, type: "move", id: uid(), gone: true }]),
  };
}

// Skaner bo'lagini shu sahifaning o'zida suradi yoki kattalashtiradi
async function liftScan(next) {
  const p = page(), from = { ...next, x: next.box[0], y: next.box[1], w: next.box[2], h: next.box[3] };
  try {
    const { piece, hide } = await detach(p, from);
    if (page() !== p) return;
    ui.tool = "select";
    ui.block = null;
    ui.item = piece.id;
    setEdits([...hide(p.edits), { ...piece, cx: next.x + next.w / 2, cy: next.y + next.h / 2, w: next.w, h: next.h }]);
  } catch {
    toast("Bu qismni surib bo'lmadi", true);
    render();
  }
}

// ------------------------------------------------------------ boshqa sahifaga o'tkazish va rasm qilib olish

const middle = (e) => ("cx" in e ? [e.cx, e.cy] : [e.x + e.w / 2, e.y + e.h / 2]);
const movedTo = (e, cx, cy) => ("cx" in e ? { ...e, cx, cy } : { ...e, x: cx - e.w / 2, y: cy - e.h / 2 });

// Narsalarni boshqa sahifaga ko'rinib turgan joyi va yo'nalishi bilan o'tkazadi, sig'masa kichraytiradi
function carry(list, from, to) {
  const turn = from.rot - to.rot, [ax, ay, aw, ah] = to.crop ?? [0, 0, to.w, to.h], main = list[0];
  const side = Math.abs(turn) % 180 === 90, [mw, mh] = side ? [main.h, main.w] : [main.w, main.h];
  const k = Math.min(1, (aw * 0.98) / mw, (ah * 0.98) / mh), [ox, oy] = middle(main);
  const seen = toLocal(...toView(ox, oy, from.rot, from.w, from.h), to.rot, to.w, to.h);
  const hold = (v, a, size, half) => Math.max(a + half, Math.min(v, a + size - half));
  const cx = hold(seen[0], ax, aw, (mw * k) / 2), cy = hold(seen[1], ay, ah, (mh * k) / 2);
  return list.map((e) => {
    const [ex, ey] = middle(e), [x, y] = around(cx, cy, (ex - ox) * k, (ey - oy) * k, turn);
    const size = side && !("cx" in e) ? { w: e.h * k, h: e.w * k } : { w: e.w * k, h: e.h * k };
    return movedTo({ ...e, ...size, id: uid(), ...("cx" in e ? { angle: e.angle + turn } : {}), ...(e.type === "text" ? { size: e.size * k } : {}) }, x, y);
  });
}

const added = (e) => ["text", "image", "highlight"].includes(e.type);

// Belgilangan qism va uning ustiga qo'yilgan narsalar (imzo, yangi matn)
async function gather(p, b) {
  if (added(b)) return { list: [b], rest: (edits) => edits.filter((e) => e.id !== b.id) };
  const { piece, hide } = await detach(p, b), [x, y, w, h] = boxOf(b);
  const over = b.shot ? [] : p.edits.filter((e) => {
    const [cx, cy] = middle(e);
    return added(e) && cx > x && cx < x + w && cy > y && cy < y + h;
  });
  return { list: [piece, ...over], rest: (edits) => hide(edits.filter((e) => !over.includes(e))) };
}

async function sendAway(b) {
  const p = page(), choice = await choosePage(!b.shot);
  if (!choice || page() !== p) return;
  try {
    const { list, rest } = await gather(p, b);
    const to = choice.to === "new" ? await blankPage(p) : state.pages.find((q) => q.id === choice.to);
    if (page() !== p || !to) return;
    const put = carry(list, p, to);
    let pages = state.pages.map((q) => (q.id === p.id && !choice.copy ? { ...q, edits: rest(q.edits) } : q));
    if (choice.to === "new") pages.splice(state.current + 1, 0, to);
    pages = pages.map((q) => (q.id === to.id ? { ...q, edits: [...q.edits, ...put] } : q));
    const at = pages.findIndex((q) => q.id === to.id);
    Object.assign(ui, { tool: "select", item: put[0].id, block: null, line: null });
    shown = [];
    state.current = at;
    commit(pages);
    $("#rail .on")?.scrollIntoView({ block: "nearest" });
    toast(`${at + 1}-sahifaga ${choice.copy ? "nusxasi qo'yildi" : "ko'chirildi"}. Endi joyini moslang.`);
  } catch (e) {
    console.error(e);
    toast("Bu qismni o'tkazib bo'lmadi", true);
  }
}

async function savePicture(b, kind) {
  const p = page();
  try {
    const blob = await snapshot(p, boxOf(b), kind === "COPY" ? "PNG" : kind, true, p.rot);
    if (kind === "COPY") {
      await navigator.clipboard.write([new ClipboardItem({ "image/png": blob })]);
      return toast("Rasm nusxalandi. Word, Telegram yoki boshqa dasturda Ctrl+V bosing.");
    }
    download(blob, `${state.name}-${state.current + 1}-sahifa.${kind === "PNG" ? "png" : "jpg"}`, blob.type);
    toast("Rasm “Yuklanmalar” papkasiga saqlandi.");
  } catch (e) {
    console.error(e);
    toast(kind === "COPY" ? "Brauzer nusxalashga ruxsat bermadi. PNG qilib saqlang." : "Rasmni saqlab bo'lmadi", true);
  }
}

const pictureButtons = (b) => [
  el("h2", {}, "Rasm qilib olish"),
  el("div", { class: "row" }, button("PNG", "download", () => savePicture(b, "PNG")), button("JPG", "download", () => savePicture(b, "JPEG"))),
  button("Rasmni nusxalash", "copy", () => savePicture(b, "COPY")),
];

function stretch(e, sx, sy, dx, dy, block) {
  if (block && sx && sy) {
    const k = Math.max(0.05, ((e.w + sx * dx) / e.w + (e.h + sy * dy) / e.h) / 2), w = e.w * k, h = e.h * k;
    return { ...e, w, h, x: sx < 0 ? e.x + e.w - w : e.x, y: sy < 0 ? e.y + e.h - h : e.y };
  }
  if (!("cx" in e)) {
    const x0 = e.x + (sx < 0 ? dx : 0), x1 = e.x + e.w + (sx > 0 ? dx : 0);
    const y0 = e.y + (sy < 0 ? dy : 0), y1 = e.y + e.h + (sy > 0 ? dy : 0);
    return { ...e, x: Math.min(x0, x1 - 4), y: Math.min(y0, y1 - 4), w: Math.max(x1 - x0, 4), h: Math.max(y1 - y0, 4) };
  }
  const [ux, uy] = around(0, 0, dx, dy, -e.angle); // siljish narsaning o'z o'qlarida
  const k = Math.max(0.03, ((e.w + sx * ux) / e.w + (e.h + sy * uy) / e.h) / 2);
  const w = e.w * k, h = e.h * k;
  const [cx, cy] = around(e.cx, e.cy, (sx * (w - e.w)) / 2, (sy * (h - e.h)) / 2, e.angle);
  return { ...e, w, h, cx, cy, ...(e.type === "text" ? { size: e.size * k } : {}) };
}

function finishRect([x, y, w, h]) {
  const p = page();
  if (ui.tool === "erase") addItem({ type: "erase", x, y, w, h, color: ui.erase });
  else if (ui.tool === "highlight") addItem({ type: "highlight", x, y, w, h, color: ui.mark });
  else if (ui.tool === "crop") updatePage(p.id, { crop: [x, y, w, h] });
  else {
    ui.block = { shot: true, objs: [], box: [x, y, w, h], x, y, w, h };
    render();
  }
}

// ------------------------------------------------------------ chizish

function drawItems(p) {
  const layer = $("#stage .items");
  layer.replaceChildren(...overlays(p));
  const e = ui.tool === "move" || ui.tool === "snip" ? block() : p.edits.find((k) => k.id === ui.item);
  if (e && e.type !== "retext" && ["select", "move", "snip"].includes(ui.tool)) {
    const free = "cx" in e;
    const box = free ? [e.cx - e.w / 2, e.cy - e.h / 2, e.w, e.h] : [e.x, e.y, e.w, e.h];
    const frame = el("div", { class: "frame", style: { left: box[0] + "px", top: box[1] + "px", width: box[2] + "px", height: box[3] + "px", transform: `rotate(${e.angle ?? 0}deg)` } });
    if (!e.shot) frame.append(...handles(p.rot % 180 === 90, ui.tool === "move" && !e.scan));
    layer.append(frame);
  }
}

function drawStage() {
  const p = page(), stage = $("#stage");
  const [vw, vh] = p.rot % 180 ? [p.h, p.w] : [p.w, p.h];
  const fit = Math.min((stage.clientWidth - 64) / vw, (stage.clientHeight - 64) / vh);
  scale = ui.zoom || Math.max(0.1, fit);
  $("#zoom").textContent = Math.round(scale * 75) + "%";
  const sharp = scale * Math.min(devicePixelRatio, 3);

  let sheet = $(".sheet", stage);
  if (!sheet || drawn.id !== p.id) {
    const canvas = el("canvas");
    const paper = el("div", { class: "paper" }, canvas, el("div", { class: "items" }), el("div", { class: "lines" }), el("div", { class: "outside" }));
    sheet = el("div", { class: "sheet", onpointerdown: pointerDown, ondblclick: (ev) => {
      const e = item();
      if (e?.type === "text" && ev.target.closest(".item, .frame")) editText(e);
    } }, paper);
    stage.replaceChildren(sheet);
    drawn = { id: p.id };
  }
  const paper = $(".paper", sheet), [w, h] = place(paper, p, scale);
  Object.assign(sheet.style, { width: w + "px", height: h + "px" });
  paper.style.setProperty("--px", 1 / scale + "px");
  sheet.dataset.tool = ui.tool;
  const key = JSON.stringify([p.doc, p.page, sharp, p.edits.filter((e) => e.type === "retext" || e.type === "move")]);
  if (drawn.key !== key) {
    drawn.key = key;
    paint($("canvas", paper), p, sharp);
  }
  drawItems(p);
  const lines = $(".lines", paper);
  if (ui.tool === "retext") showLines(lines);
  else lines.replaceChildren();
  const out = $(".outside", paper);
  out.hidden = !p.crop;
  if (p.crop) Object.assign(out.style, { left: p.crop[0] + "px", top: p.crop[1] + "px", width: p.crop[2] + "px", height: p.crop[3] + "px" });
}

function drawRail() {
  const next = new Map();
  $("#rail").replaceChildren(...state.pages.map((p, i) => {
    let node = railNodes.get(p);
    if (!node) {
      node = el("button", { type: "button", class: "mini", onclick: () => go(state.pages.findIndex((q) => q.id === p.id)) }, thumb(p, 92), el("span", { class: "num" }));
    }
    node.querySelector(".num").textContent = i + 1;
    node.setAttribute("aria-label", `${i + 1}-sahifa`);
    node.classList.toggle("on", i === state.current);
    next.set(p, node);
    return node;
  }));
  railNodes = next;
}

export function go(i) {
  if (i < 0 || i >= state.pages.length || i === state.current) return;
  closeInput();
  state.current = i;
  ui.item = ui.line = ui.block = null;
  shown = [];
  notify();
  $("#rail .on")?.scrollIntoView({ block: "nearest" });
}

// ------------------------------------------------------------ sozlamalar paneli

const swatches = (colors, value, pick) => el("div", { class: "swatches" },
  colors.map(([c, name]) => el("button", { type: "button", class: "swatch" + (c === value ? " on" : ""), style: { background: c }, title: name, "aria-label": name, onclick: () => pick(c) })));

function styleFields(s, change) {
  return [
    el("label", { class: "field" }, "Shrift", el("select", { onchange: (e) => change({ family: e.target.value }) },
      Object.entries({ sans: "Oddiy (Arial kabi)", serif: "Kitobiy (Times kabi)", mono: "Teng enli (Courier kabi)" })
        .map(([v, t]) => el("option", { value: v, selected: v === s.family }, t)))),
    el("div", { class: "row" },
      el("button", { type: "button", class: "btn", onclick: () => change({ size: Math.max(4, Math.round(s.size * 2 - 2) / 2) }) }, "A−", el("span", {}, "Kichik")),
      el("button", { type: "button", class: "btn", onclick: () => change({ size: Math.min(200, Math.round(s.size * 2 + 2) / 2) }) }, "A+", el("span", {}, "Katta"))),
    el("div", { class: "row" },
      el("label", { class: "field" }, "O'lcham", el("input", { type: "number", min: 4, max: 200, step: 0.5, value: Math.round(s.size * 10) / 10, onchange: (e) => change({ size: Math.max(4, Math.min(200, +e.target.value || s.size)) }) })),
      el("label", { class: "field" }, "Rang", el("input", { type: "color", value: s.color, onchange: (e) => change({ color: e.target.value }) }))),
    el("div", { class: "row" },
      el("button", { type: "button", class: "btn toggle", "aria-pressed": String(s.bold), onclick: () => change({ bold: !s.bold }) }, icon("bold"), el("span", {}, "Qalin")),
      el("button", { type: "button", class: "btn toggle", "aria-pressed": String(s.italic), onclick: () => change({ italic: !s.italic }) }, icon("italic"), el("span", {}, "Yotiq"))),
  ];
}

const ERASE = [["#ffffff", "Oq"], ["#000000", "Qora"]];
const MARK = [["#ffe45c", "Sariq"], ["#9be8a8", "Yashil"], ["#8fd8f5", "Moviy"], ["#ffb3cf", "Pushti"]];

function drawPanel() {
  const p = page(), e = item(), panel = $("#panel"), parts = [];
  const title = (t) => parts.push(el("h2", {}, t));
  const remove = button("O'chirib tashlash", "trash-2", removeItem, { class: "btn danger" });
  const line = ui.tool === "retext" ? activeLine() : null, edit = line && editOf(p, line);
  const restyle = (change) => {
    ui.style = { ...ui.style, ...change };
    if (line) {
      closeInput();
      changeLine(line, "size" in change ? { size: change.size / shiftOf(page(), line.objs[0])[1] } : { ...change, keepFont: false });
    } else if (e?.type === "text") patch(e.id, resized({ ...e, ...change }));
    else drawPanel();
  };
  if (line) {
    const cur = edit ?? line;
    title("Satr");
    parts.push(...styleFields({ ...cur, size: shape(p, line).size }, restyle),
      edit && button("Asl holiga qaytarish", "undo-2", () => { closeInput(false); setEdits(page().edits.filter((k) => k.id !== edit.id)); }),
      button("O'chirib tashlash", "trash-2", () => { closeInput(false); changeLine(line, { text: "" }); }, { class: "btn danger" }));
  } else if (ui.tool === "snip" && ui.block) {
    parts.push(...pictureButtons(ui.block), button("Boshqa sahifaga", "file-output", () => sendAway(ui.block)));
  } else if (ui.tool === "move" && block()) {
    const b = block();
    const k = (b.w / b.box[2] + b.h / b.box[3]) / 2;
    title("Belgilangan qism");
    parts.push(
      button("Boshqa sahifaga", "file-output", () => sendAway(b), { class: "btn primary" }),
      el("label", { class: "field" }, "O'lchami, %", el("input", { type: "number", min: 10, max: 500, step: 5, value: Math.round(k * 100), onchange: (ev) => {
        const z = Math.max(0.1, Math.min(5, +ev.target.value / 100 || k));
        saveBlock({ ...b, w: b.box[2] * z, h: b.box[3] * z });
      } })),
      el("p", { class: "note" }, "Strelka tugmalari bilan aniq suring, Shift bilan tezroq."),
      !ui.block && button("Asl joyiga qaytarish", "undo-2", removeItem),
      button("O'chirib tashlash", "trash-2", dropBlock, { class: "btn danger" }),
      ...pictureButtons(b));
  } else if (e?.type === "text") {
    title("Matn");
    parts.push(...styleFields(e, restyle), button("Matnni yozish", "pencil", () => editText(e)), button("Boshqa sahifaga", "file-output", () => sendAway(e)), remove);
  } else if (e?.type === "image") {
    title(e.piece ? "Ko'chirilgan qism" : "Rasm");
    parts.push(
      button("Boshqa sahifaga", "file-output", () => sendAway(e)),
      button("90° burish", "rotate-cw", () => patch(e.id, { angle: e.angle + 90 })),
      button("Qirqish", "crop", async () => {
        const blob = await cropImage(await (await fetch(assets.get(e.src).url)).blob());
        if (!blob) return;
        const src = await addAsset(blob), a = assets.get(src), k = e.w / assets.get(e.src).w;
        patch(e.id, { src, w: a.w * k, h: a.h * k });
      }),
      button("Nusxa olish", "copy", () => copyItem()), remove);
  } else if (e) {
    title(e.type === "erase" ? "O'chirilgan joy" : "Belgilangan joy");
    parts.push(swatches(e.type === "erase" ? ERASE : MARK, e.color, (color) => patch(e.id, { color })), remove);
  } else if (ui.tool === "text") {
    title("Yangi matn");
    parts.push(...styleFields(ui.style, restyle));
  } else if (ui.tool === "erase" || ui.tool === "highlight") {
    const erase = ui.tool === "erase";
    title(erase ? "Nima bilan yopilsin" : "Belgi rangi");
    parts.push(swatches(erase ? ERASE : MARK, erase ? ui.erase : ui.mark, (c) => {
      ui[erase ? "erase" : "mark"] = c;
      drawPanel();
    }));
  } else if (ui.tool === "crop" && p.crop) {
    title("Chetini kesish");
    parts.push(
      button("Hamma sahifaga qo'llash", "files", () => commit(state.pages.map((q) => {
        const [x, y, w, h] = p.crop;
        return q.w >= x + w - 1 && q.h >= y + h - 1 ? { ...q, crop: p.crop } : q;
      }))),
      button("Kesishni bekor qilish", "undo-2", () => updatePage(p.id, { crop: null })),
      el("p", { class: "note" }, "Kesilgan chet ko'rinmaydi, lekin faylda qoladi. Maxfiy ma'lumot uchun “O'chirish” asbobini ishlating."));
  } else {
    title(`${state.current + 1}-sahifa`);
    parts.push(
      el("div", { class: "row" },
        button("Chapga", "rotate-ccw", () => turn(-90)),
        button("O'ngga", "rotate-cw", () => turn(90))),
      el("p", { class: "note" }, `${Math.round((p.rot % 180 ? p.h : p.w) * 0.3528)} × ${Math.round((p.rot % 180 ? p.w : p.h) * 0.3528)} mm`));
  }
  panel.replaceChildren(...parts.filter(Boolean));
}

const turn = (by) => updatePage(page().id, (p) => ({ rot: (p.rot + by + 360) % 360 }));

async function dropBlock() {
  const b = block();
  if (b.scan) {
    const p = page(), { hide } = await detach(p, b);
    ui.block = null;
    return page() === p && setEdits(hide(p.edits));
  }
  if (ui.block) saveBlock({ ...b, gone: true });
  else patch(b.id, { gone: true });
  ui.item = null;
  render();
}

function removeItem() {
  const id = ui.item;
  ui.item = null;
  setEdits(page().edits.filter((e) => e.id !== id));
}

async function copyItem(cut) {
  const p = page(), b = ui.tool === "move" || ui.tool === "snip" ? block() : item();
  if (!b || !(b.objs || added(b)) || b.type === "retext") return;
  const { list, rest } = await gather(p, b).catch(() => ({}));
  if (!list || page() !== p) return void toast("Nusxa olib bo'lmadi", true);
  clipboard = { list, from: p };
  if (cut === true && !b.shot) {
    ui.item = ui.block = null;
    setEdits(rest(p.edits));
  }
  toast(`${cut === true ? "Qirqib olindi" : "Nusxa olindi"}. Kerakli sahifada Ctrl+V bosing.`);
}

function pasteItem() {
  if (!clipboard) return false;
  const p = page(), { list, from } = clipboard, here = from.id === p.id;
  const put = here ? list.map((e) => ({ ...e, id: uid() })).map((e) => (p.edits.some((k) => String(middle(k)) === String(middle(e))) || from === p ? movedTo(e, middle(e)[0] + 12, middle(e)[1] + 12) : e)) : carry(list, from, p);
  Object.assign(ui, { tool: "select", item: put[0].id, block: null, line: null });
  clipboard = { list: put, from: p };
  setEdits([...p.edits, ...put]);
  return true;
}

export function render() {
  if (!page()) return;
  loadFonts();
  if (ui.item && (!item() || item().gone)) ui.item = null;
  drawRail();
  drawStage();
  drawPanel();
  for (const b of $("#tools").children) b.setAttribute("aria-pressed", String(b.dataset.tool === ui.tool));
  $("#hint").textContent = TOOLS.find((t) => t[0] === ui.tool)[3];
  $("#where").textContent = `${state.current + 1} / ${state.pages.length}`;
}

// Matn o'lchovi to'g'ri chiqishi uchun shriftlar oldindan yuklanadi
let fontsAsked = false;
function loadFonts() {
  if (fontsAsked) return;
  fontsAsked = true;
  for (const family of Object.keys(FAMILIES)) for (const bold of [false, true]) for (const italic of [false, true]) {
    document.fonts.load(cssFont({ family, bold, italic, size: 16 })).catch(() => {});
  }
}

const zoom = (k) => {
  ui.zoom = Math.max(0.2, Math.min(6, scale * k));
  drawStage();
};

export function init() {
  $("#tools").append(...TOOLS.map(([id, name, ic]) => el("button", { type: "button", class: "tool", data: { tool: id }, onclick: () => setTool(id) }, icon(ic), el("span", {}, name))));
  $("#pager").append(
    button("Oldingi sahifa", "chevron-left", () => go(state.current - 1), { iconOnly: true, class: "btn quiet" }),
    el("span", { id: "where" }),
    button("Keyingi sahifa", "chevron-right", () => go(state.current + 1), { iconOnly: true, class: "btn quiet" }),
    el("i", { class: "sep" }),
    button("Kichraytirish", "zoom-out", () => zoom(1 / 1.25), { iconOnly: true, class: "btn quiet" }),
    el("span", { id: "zoom" }),
    button("Kattalashtirish", "zoom-in", () => zoom(1.25), { iconOnly: true, class: "btn quiet" }),
    button("Ekranga sig'dirish", "maximize", () => { ui.zoom = 0; drawStage(); }, { iconOnly: true, class: "btn quiet" }));
  $("#stage").addEventListener("wheel", (e) => {
    if (!e.ctrlKey) return;
    e.preventDefault();
    zoom(e.deltaY < 0 ? 1.1 : 1 / 1.1);
  }, { passive: false });
  new ResizeObserver(() => state.view === "edit" && page() && !input && drawStage()).observe($("#stage"));
}

export function key(ev) {
  const ctrl = ev.ctrlKey || ev.metaKey, k = ev.key.toLowerCase();
  if (ctrl && (ev.code === "KeyC" || ev.code === "KeyX") && (item() || ui.block)) return copyItem(ev.code === "KeyX"), true;
  if (ctrl) return false; // Ctrl+V "paste" hodisasida ushlanadi
  if (k === "delete" || k === "backspace") {
    if (ui.tool === "move" && block()) return dropBlock(), true;
    if (activeLine()) return changeLine(activeLine(), { text: "" }), true;
    return item() ? (removeItem(), true) : false;
  }
  if (k === "escape" && (ui.line != null || ui.block)) return (ui.line = ui.block = null), render(), true;
  if (k === "escape") return ui.item ? ((ui.item = null), render(), true) : (setTool("select"), true);
  if (k === "pagedown") return go(state.current + 1), true;
  if (k === "pageup") return go(state.current - 1), true;
  const step = ev.shiftKey ? 10 : 1, e = item();
  const d = { arrowleft: [-step, 0], arrowright: [step, 0], arrowup: [0, -step], arrowdown: [0, step] }[k];
  if (!d) return false;
  const [mx, my] = around(0, 0, d[0], d[1], -page().rot), line = activeLine();
  if (ui.tool === "move" && block()) return saveBlock({ ...block(), x: block().x + mx, y: block().y + my }), true;
  if (ui.tool === "retext" && line) {
    const cur = editOf(page(), line) ?? line, [sx, sy] = shiftOf(page(), line.objs[0]);
    return changeLine(line, { x: cur.x + mx / sx, y: cur.y + my / sy }), true;
  }
  if (!e) return go(state.current + (d[0] + d[1] > 0 ? 1 : -1)), true;
  patch(e.id, "cx" in e ? { cx: e.cx + mx, cy: e.cy + my } : { x: e.x + mx, y: e.y + my });
  return true;
}

export const paste = pasteItem;
