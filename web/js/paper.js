// Bitta sahifani ekranda chizish: yadro bergan rasm va uning ustidagi qo'shilgan narsalar.
import { assets, call, cssFont, el } from "./core.js";

const cache = new Map(); // kalit -> ImageBitmap (eng eskisi birinchi)
const LIMIT = 80;

const contentOf = (page) => page.edits.filter((e) => e.type === "retext" || e.type === "move");

async function bitmap(page, scale, opts) {
  const edits = JSON.stringify(contentOf(page));
  const key = `${page.doc}|${page.page}|${scale.toFixed(3)}|${edits}`;
  if (cache.has(key)) {
    const hit = cache.get(key);
    cache.delete(key);
    cache.set(key, hit);
    return hit;
  }
  const [w, h, data] = await call("render", [page.doc, page.page, scale, edits], opts);
  const image = await createImageBitmap(new ImageData(new Uint8ClampedArray(data.buffer, data.byteOffset, data.byteLength), w, h));
  cache.set(key, image);
  if (cache.size > LIMIT) cache.delete(cache.keys().next().value);
  return image;
}

export async function paint(canvas, page, scale, opts) {
  const token = (canvas._token = {});
  const longest = Math.max(page.w, page.h) * scale;
  if (longest > 5000) scale *= 5000 / longest;
  try {
    const image = await bitmap(page, scale, { ...opts, stale: () => canvas._token !== token || (opts?.low && !canvas.isConnected) });
    if (canvas._token !== token) return;
    canvas.width = image.width;
    canvas.height = image.height;
    canvas.getContext("2d").drawImage(image, 0, 0);
    canvas.classList.add("ready");
  } catch (e) {
    if (e.message !== "stale") canvas.classList.add("failed");
  }
}

// Burilish va masshtabni CSS bajaradi: ichkaridagi hamma narsa burilmagan nuqtalarda joylashadi.
export function place(paper, page, scale, crop) {
  const [x, y, w, h] = crop ?? [0, 0, page.w, page.h];
  const shift = { 0: [0, 0], 90: [h, 0], 180: [w, h], 270: [0, w] }[page.rot];
  paper.style.width = page.w + "px";
  paper.style.height = page.h + "px";
  paper.style.transform = `translate(${shift[0] * scale}px,${shift[1] * scale}px) rotate(${page.rot}deg) scale(${scale}) translate(${-x}px,${-y}px)`;
  return page.rot % 180 ? [h * scale, w * scale] : [w * scale, h * scale];
}

export function itemNode(e) {
  const node = el("div", { class: "item " + e.type, data: { id: e.id } });
  const s = node.style;
  if (e.type === "erase" || e.type === "highlight") {
    Object.assign(s, { left: e.x + "px", top: e.y + "px", width: e.w + "px", height: e.h + "px", background: e.color });
  } else if (e.type === "text" || e.type === "image") {
    Object.assign(s, { left: e.cx - e.w / 2 + "px", top: e.cy - e.h / 2 + "px", width: e.w + "px", height: e.h + "px", transform: `rotate(${e.angle}deg)` });
    if (e.type === "image") node.append(el("img", { src: assets.get(e.src).url, alt: "", draggable: false }));
    else {
      Object.assign(s, { font: cssFont(e), lineHeight: 1.2, color: e.color });
      node.textContent = e.text;
    }
  } else return null;
  return node;
}

export function overlays(page) {
  return page.edits.map(itemNode).filter(Boolean);
}

const seen = new IntersectionObserver((entries) => {
  for (const { target, isIntersecting } of entries) {
    if (!isIntersecting) continue;
    seen.unobserve(target);
    target._paint();
  }
}, { rootMargin: "400px" });

export function thumb(page, box) {
  const [, , cw, ch] = page.crop ?? [0, 0, page.w, page.h];
  const [vw, vh] = page.rot % 180 ? [ch, cw] : [cw, ch];
  const scale = Math.min(box / vw, (box * 1.3) / vh);
  const canvas = el("canvas");
  const paper = el("div", { class: "paper" }, canvas, overlays(page));
  const [w, h] = place(paper, page, scale, page.crop);
  const node = el("div", { class: "sheet", style: { width: w + "px", height: h + "px" } }, paper);
  canvas._paint = () => paint(canvas, page, Math.ceil(scale * Math.min(devicePixelRatio, 2) * 10) / 10, { low: true });
  seen.observe(canvas);
  return node;
}
