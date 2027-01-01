// Kichik oynalar: rasm qirqish, imzo chizish, parol, yuklab olish.
import { $, button, call, download, el, plan, state, toast } from "./core.js";
import { recognizePages } from "./ocr.js";

export function pickFile(accept, multiple = false) {
  return new Promise((resolve) => {
    const input = el("input", { type: "file", accept, multiple });
    input.addEventListener("change", () => resolve(multiple ? [...input.files] : input.files[0]));
    input.addEventListener("cancel", () => resolve(multiple ? [] : null));
    input.click();
  });
}

// body(close) oyna ichini qaytaradi; close(qiymat) natijani beradi
export function dialog(title, body, cls = "") {
  return new Promise((resolve) => {
    let value = null;
    const close = (v) => {
      value = v ?? null;
      box.close();
    };
    const box = el("dialog", { class: cls, "aria-label": title },
      el("header", {}, el("h2", {}, title), button("Yopish", "x", () => close(), { iconOnly: true, class: "btn quiet" })));
    box.append(...[body(close, box)].flat());
    box.addEventListener("close", () => {
      box.remove();
      resolve(value);
    });
    document.body.append(box);
    box.showModal();
  });
}

const toPng = (canvas) => new Promise((r) => canvas.toBlob(r, "image/png"));

export async function cropImage(blob) {
  let bitmap;
  try {
    bitmap = await createImageBitmap(blob);
  } catch {
    toast("Bu rasmni ochib bo'lmadi. PNG yoki JPG tanlang.", true);
    return null;
  }
  const k = Math.min(1, 640 / bitmap.width, 420 / bitmap.height), w = bitmap.width * k, h = bitmap.height * k;
  let r = [0, 0, w, h];
  return dialog("Rasmning kerakli qismi", (close) => {
    const canvas = el("canvas", { width: bitmap.width, height: bitmap.height, style: { width: w + "px", height: h + "px" } });
    canvas.getContext("2d").drawImage(bitmap, 0, 0);
    const frame = el("div", { class: "cropper" });
    const show = () => Object.assign(frame.style, { left: r[0] + "px", top: r[1] + "px", width: r[2] + "px", height: r[3] + "px" });
    show();
    const area = el("div", { class: "croparea", style: { width: w + "px", height: h + "px" }, onpointerdown: (ev) => {
      ev.preventDefault();
      const o = area.getBoundingClientRect(), at = (e) => [Math.max(0, Math.min(e.clientX - o.left, w)), Math.max(0, Math.min(e.clientY - o.top, h))];
      const s = at(ev), old = r;
      area.setPointerCapture(ev.pointerId);
      const move = (e) => {
        const q = at(e);
        r = [Math.min(s[0], q[0]), Math.min(s[1], q[1]), Math.abs(q[0] - s[0]), Math.abs(q[1] - s[1])];
        show();
      };
      area.addEventListener("pointermove", move);
      area.addEventListener("pointerup", () => {
        area.removeEventListener("pointermove", move);
        if (r[2] < 6 || r[3] < 6) r = old;
        show();
      }, { once: true });
    } }, canvas, frame);
    return [
      el("p", { class: "note" }, "Kerakli joyni sichqoncha bilan belgilang yoki rasmni to'liq qo'ying."), area,
      el("footer", {},
        button("Butun rasm", "maximize", () => { r = [0, 0, w, h]; show(); }),
        button("Qo'yish", "check", async () => {
          const whole = r[2] >= w - 1 && r[3] >= h - 1;
          if (whole && blob.type === "image/png") return close(blob);
          const [x, y, cw, ch] = r.map((v) => Math.round(v / k));
          const out = el("canvas", { width: cw, height: ch });
          out.getContext("2d").drawImage(bitmap, x, y, cw, ch, 0, 0, cw, ch);
          close(blob.type === "image/jpeg" ? await new Promise((f) => out.toBlob(f, "image/jpeg", 0.92)) : await toPng(out));
        }, { class: "btn primary" })),
    ];
  });
}

export function signature() {
  return dialog("Imzo chizing", (close) => {
    const dpr = 3, W = 560, H = 220;
    const canvas = el("canvas", { class: "pad", width: W * dpr, height: H * dpr, style: { aspectRatio: `${W}/${H}` } });
    const g = canvas.getContext("2d");
    g.lineCap = g.lineJoin = "round";
    let color = "#12309a", box = null, last = null;
    const at = (e) => {
      const r = canvas.getBoundingClientRect();
      return [((e.clientX - r.left) / r.width) * canvas.width, ((e.clientY - r.top) / r.height) * canvas.height];
    };
    canvas.addEventListener("pointerdown", (e) => {
      canvas.setPointerCapture(e.pointerId);
      last = at(e);
    });
    canvas.addEventListener("pointermove", (e) => {
      if (!last) return;
      for (const ev of e.getCoalescedEvents?.() ?? [e]) {
        const q = at(ev);
        g.strokeStyle = color;
        g.lineWidth = Math.max(4, 10 - Math.hypot(q[0] - last[0], q[1] - last[1]) * 0.12); // tez chizilsa ingichka
        g.beginPath();
        g.moveTo(...last);
        g.lineTo(...q);
        g.stroke();
        for (const [x, y] of [last, q]) box = box ? [Math.min(box[0], x), Math.min(box[1], y), Math.max(box[2], x), Math.max(box[3], y)] : [x, y, x, y];
        last = q;
      }
    });
    for (const t of ["pointerup", "pointercancel"]) canvas.addEventListener(t, () => (last = null));
    const clear = () => {
      g.clearRect(0, 0, canvas.width, canvas.height);
      box = null;
    };
    return [canvas, el("footer", {},
      el("label", { class: "field inline" }, "Siyoh", el("select", { onchange: (e) => { color = e.target.value; } },
        el("option", { value: "#12309a" }, "Ko'k"), el("option", { value: "#111111" }, "Qora"))),
      button("Tozalash", "eraser", clear),
      button("Rasmdan olish", "image", async () => {
        const file = await pickFile("image/*");
        const cut = file && (await cropImage(file));
        if (cut) close(await inkOnly(cut));
      }),
      button("Qo'yish", "check", async () => {
        if (!box) return toast("Avval imzoni chizing");
        const p = 12, [x, y] = [Math.max(box[0] - p, 0), Math.max(box[1] - p, 0)];
        const out = el("canvas", { width: box[2] - x + p, height: box[3] - y + p });
        out.getContext("2d").drawImage(canvas, -x, -y);
        close(await toPng(out));
      }, { class: "btn primary" }))];
  });
}

// Qog'ozdagi imzo yoki muhr surati: oq fon shaffof qilinadi
async function inkOnly(blob) {
  const b = await createImageBitmap(blob), k = Math.min(1, 1200 / b.width);
  const c = el("canvas", { width: b.width * k, height: b.height * k }), g = c.getContext("2d");
  g.drawImage(b, 0, 0, c.width, c.height);
  const img = g.getImageData(0, 0, c.width, c.height), d = img.data;
  for (let i = 0; i < d.length; i += 4) {
    const light = Math.min(d[i], d[i + 1], d[i + 2]);
    d[i + 3] = Math.min(d[i + 3], Math.max(0, Math.min(255, (190 - light) * 4)));
  }
  g.putImageData(img, 0, 0);
  return toPng(c);
}

export const askPassword = (name, again) => dialog("Fayl parol bilan himoyalangan", (close) => {
  const input = el("input", { type: "password", autocomplete: "off", required: true });
  return el("form", { onsubmit: (e) => { e.preventDefault(); close(input.value); } },
    el("p", { class: "note" }, again ? "Parol mos kelmadi, qayta kiriting." : `“${name}” faylini ochish uchun parolini kiriting.`),
    el("label", { class: "field" }, "Parol", input),
    el("footer", {}, el("button", { class: "btn primary", type: "submit" }, "Ochish")));
});

// "1-3, 5" -> [0, 1, 2, 4]
export function parseRange(text, count) {
  const out = [];
  for (const part of text.split(/[,;\s]+/).filter(Boolean)) {
    const m = /^(\d+)(?:[-–](\d+))?$/.exec(part);
    if (!m) return null;
    const a = +m[1], b = +(m[2] ?? m[1]);
    if (a < 1 || b > count || a > b) return null;
    for (let i = a; i <= b; i++) out.push(i - 1);
  }
  return out.length ? out : null;
}

export const LANGS = [["uzb", "O'zbek (lotin)"], ["uzb_cyrl", "O'zbek (kirill)"], ["rus", "Rus"], ["eng", "Ingliz"]];
export const langs = new Set(["uzb", "rus"]);
export const langChips = () => el("div", { class: "chips" }, LANGS.map(([id, name]) =>
  el("label", { class: "chip" }, el("input", { type: "checkbox", checked: langs.has(id), onchange: (e) => (e.target.checked ? langs.add(id) : langs.delete(id)) }), name)));

export function exportDialog(mode = "all") {
  return dialog("Yuklab olish", (close, box) => {
    const count = state.pages.length;
    const chosen = state.pages.map((p, i) => (state.selected.has(p.id) ? i + 1 : 0)).filter(Boolean);
    const name = el("input", { type: "text", value: state.name });
    const range = el("input", { type: "text", value: chosen.join(", ") || `1-${count}`, placeholder: "1-3, 5" });
    const every = el("input", { type: "number", min: 1, value: 1 });
    const ocr = el("input", { type: "checkbox" });
    const status = el("p", { class: "note", role: "status" });
    const option = (id, title, note, extra) => el("label", { class: "option" },
      el("input", { type: "radio", name: "mode", value: id, checked: id === mode }), el("span", {}, el("b", {}, title), el("small", {}, note)), extra);
    const chips = el("div", { hidden: true }, langChips());
    ocr.addEventListener("change", () => (chips.hidden = !ocr.checked));
    const pick = (input, id) => input.addEventListener("focus", () => ($(`input[value=${id}]`, box).checked = true));
    pick(range, "range");
    pick(every, "split");

    const save = button("Yuklab olish", "download", async () => {
      const kind = $("input[name=mode]:checked", box).value, file = name.value.trim().replace(/[\\/:*?"<>|]/g, "_") || "hujjat";
      let pages = state.pages;
      if (kind === "range" || kind === "png") {
        const list = kind === "range" || chosen.length ? parseRange(kind === "range" ? range.value : chosen.join(","), count) : null;
        if (kind === "range" && !list) return void (status.textContent = `Sahifalarni “1-3, 5” ko'rinishida yozing (1 dan ${count} gacha).`);
        if (list) pages = list.map((i) => state.pages[i]);
      }
      save.disabled = true;
      status.textContent = "Tayyorlanmoqda…";
      try {
        if (ocr.checked && kind !== "png") pages = await recognizePages(pages, [...langs], (t) => (status.textContent = t));
        if (kind === "png") {
          const names = pages.map((p) => `${file}-${state.pages.indexOf(p) + 1}.png`);
          const data = await call("build_images", [JSON.stringify(plan(pages)), JSON.stringify(names)]);
          pages.length === 1 ? download(data, names[0], "image/png") : download(data, file + "-rasmlar.zip", "application/zip");
        } else if (kind === "split") {
          const n = Math.max(1, Math.floor(+every.value) || 1), parts = [], names = [];
          for (let i = 0; i < pages.length; i += n) {
            parts.push(plan(pages.slice(i, i + n)));
            names.push(`${file}-${i + 1}${n > 1 && i + 1 < pages.length ? "-" + Math.min(i + n, pages.length) : ""}.pdf`);
          }
          download(await call("build_many", [JSON.stringify(parts), JSON.stringify(names)]), file + "-bo'laklar.zip", "application/zip");
        } else {
          download(await call("build", [JSON.stringify(plan(pages))]), file + ".pdf", "application/pdf");
          if (kind === "all") state.dirty = false;
        }
        close(true);
        toast("Fayl tayyor, “Yuklanmalar” papkasiga saqlandi.");
      } catch (e) {
        console.error(e);
        status.textContent = "Fayl tayyorlanmadi. Sahifalarni kamaytirib qayta urinib ko'ring.";
        save.disabled = false;
      }
    }, { class: "btn primary" });

    return [
      el("label", { class: "field" }, "Fayl nomi", name),
      el("div", { class: "options" },
        option("all", "Bitta PDF", `Hamma ${count} ta sahifa`),
        option("range", "Kerakli sahifalar", "Bitta PDF bo'ladi", range),
        option("split", "Bo'laklarga ajratish", "Har bir faylda nechta sahifa", every),
        option("png", "PNG rasmlar", chosen.length ? `Tanlangan ${chosen.length} ta sahifa` : "Hamma sahifalar")),
      el("label", { class: "check" }, ocr, el("span", {}, el("b", {}, "Skanerdagi matnni tanish (OCR)"), el("small", {}, "PDF ichidan qidirish va nusxa olish mumkin bo'ladi"))),
      chips, status, el("footer", {}, save),
    ];
  });
}
