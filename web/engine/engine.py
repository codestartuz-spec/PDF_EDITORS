"""Brauzer ichida (Pyodide) ishlaydigan PDF yadrosi. JS faqat shu fayldagi funksiyalarni chaqiradi.

Asl fayllar o'zgarmaydi. Foydalanuvchi qilgan ishlar "reja" (plan) bo'lib keladi:
  [{doc, page, rot, crop: [x, y, w, h] | None, edits: [...]}, ...]
va `build` shu rejadan yangi PDF yig'adi.
"""
import ctypes
import io
import json

import pypdfium2 as pdfium
import pypdfium2.raw as C
from PIL import Image, ImageOps

import fonts
import redact
from geometry import box_to_view, to_local, to_view, view_size
from page import (add_hidden_words, add_image, add_rect, add_text, commit, frame, read_words,
                  render as render_page, text_lines, word_styles)

DOCS = {}    # id -> {pdf, data, password}
ASSETS = {}  # id -> rasm baytlari
WORK = {}    # Excel/OCR uchun yig'ilgan vaqtinchalik hujjat
READ = {}    # kalit -> o'qilgan sahifa (so'zlar, jadvallar), Word shundan yig'iladi


def _bytes(data):
    return data.to_bytes() if hasattr(data, "to_bytes") and not isinstance(data, (bytes, bytearray)) else bytes(data)


def _register(doc_id, data, password=None):
    pdf = pdfium.PdfDocument(data, password=password)
    try:
        pdf.init_forms()
    except pdfium.PdfiumError:
        pass
    DOCS[doc_id] = {"pdf": pdf, "data": data, "password": password}
    pages = []
    for i in range(len(pdf)):
        page = pdf[i]
        l, b, r, t = frame(page)
        pages.append({"w": r - l, "h": t - b, "rot": page.get_rotation()})
        page.close()
    return pages


def open_pdf(doc_id, data, password=None):
    try:
        return json.dumps({"pages": _register(doc_id, _bytes(data), password)})
    except pdfium.PdfiumError as e:
        if getattr(e, "err_code", None) == C.FPDF_ERR_PASSWORD or "password" in str(e).lower():
            return json.dumps({"error": "password"})
        return json.dumps({"error": "broken"})


def open_image(doc_id, data):
    """Rasmni bitta sahifali PDF qiladi (A4 ichiga sig'diriladi)."""
    data = _bytes(data)
    try:
        img = Image.open(io.BytesIO(data))
        img.load()
    except Exception:
        return json.dumps({"error": "broken"})
    turned = ImageOps.exif_transpose(img)
    if img.format != "JPEG" or turned.size != img.size or img.getexif().get(274, 1) != 1 or img.mode == "CMYK":
        out = io.BytesIO()
        if img.format == "JPEG":
            turned.convert("RGB").save(out, "JPEG", quality=92)
        else:
            turned.convert("RGBA").save(out, "PNG")
        data = out.getvalue()
    w, h = turned.size
    page_w, page_h = (842, 595) if w > h else (595, 842)
    k = min(page_w / w, page_h / h)
    pdf = pdfium.PdfDocument.new()
    page = pdf.new_page(w * k, h * k)
    add_image(pdf, page, data, w * k / 2, h * k / 2, w * k, h * k)
    commit(page)
    return json.dumps({"pages": _register(doc_id, _save(pdf))})


def open_blank(doc_id, w, h):
    pdf = pdfium.PdfDocument.new()
    pdf.new_page(w, h)
    return json.dumps({"pages": _register(doc_id, _save(pdf))})


def add_asset(asset_id, data):
    ASSETS[asset_id] = _bytes(data)


def doc_bytes(doc_id):
    """Ishni brauzer xotirasida saqlash uchun hujjatning o'zi."""
    return bytes(DOCS[doc_id]["data"])


def asset_bytes(asset_id):
    return bytes(ASSETS[asset_id])


def _save(pdf):
    out = io.BytesIO()
    pdf.save(out, flags=C.FPDF_NO_INCREMENTAL)
    return out.getvalue()


# ---------------------------------------------------------------- ko'rsatish

CONTENT = ("retext", "move", "erase")  # sahifa mazmunini o'zgartiradigan, yadro chizadigan tahrirlar


def _preview(doc_id, index, edits_json, everything=False):
    """Sahifa; agar tahrir bo'lsa, o'zgartirilgan vaqtinchalik nusxasi."""
    src = DOCS[doc_id]["pdf"]
    edits = [e for e in json.loads(edits_json) if everything or e["type"] in CONTENT]
    if not edits:
        return src, src[index]
    fonts.begin()
    pdf = pdfium.PdfDocument.new()
    pdf.import_pages(src, [index])
    return pdf, _apply(pdf, 0, edits, (doc_id, index))


def render(doc_id, index, scale, edits_json="[]"):
    """Burilmagan sahifa rasmi: (kenglik, balandlik, RGBA baytlar)."""
    _, page = _preview(doc_id, index, edits_json)
    img = render_page(page, scale, 0)
    page.close()
    return img.width, img.height, img.tobytes()


def lines(doc_id, index):
    doc = redact.analyse(DOCS[doc_id]["pdf"], index, (doc_id, index))
    return json.dumps(text_lines(doc.view, doc.chars))


def pick(doc_id, index, edits_json, x, y, w, h):
    """Belgilangan (yoki bosilgan) joydagi jadval, matn va chiziqlar."""
    doc = redact.analyse(DOCS[doc_id]["pdf"], index, (doc_id, index))
    return json.dumps(redact.pick(doc, json.loads(edits_json), x, y, w, h))


def _zoom(page, dpi):
    w, h = _size(page)
    return min(dpi / 72, 7000 / max(w, h))


def snip(doc_id, index, edits_json, x, y, w, h, kind="PNG", rot=0, everything=False):
    """Sahifaning bir bo'lagini rasm qilib beradi; everything - qo'shilgan matn va rasmlar bilan birga."""
    _, page = _preview(doc_id, index, edits_json, everything)
    k = _zoom(page, 300)
    img = render_page(page, k, 0)
    page.close()
    img = img.crop((max(int(x * k), 0), max(int(y * k), 0), min(round((x + w) * k), img.width), min(round((y + h) * k), img.height)))
    img = img.convert("RGB")
    if rot:
        img = img.rotate(-rot, expand=True)
    out = io.BytesIO()
    img.save(out, kind, dpi=(k * 72, k * 72), **({"quality": 93} if kind == "JPEG" else {}))
    return out.getvalue()


def lift(doc_id, index, edits_json, objs_json, x, y, w, h, asset_id):
    """Tanlangan narsalarni (matn, chiziq, rasm) boshqa sahifaga qo'yiladigan alohida qismga aylantiradi.

    Qism asset bo'lib saqlanadi, ekran uchun shaffof rasmi va o'rni qaytadi.
    """
    src, objs = DOCS[doc_id]["pdf"], set(json.loads(objs_json))
    edits = [e for e in json.loads(edits_json) if e["type"] in ("retext", "move") or (
        e["type"] == "erase" and e["x"] < x + w and e["x"] + e["w"] > x and e["y"] < y + h and e["y"] + e["h"] > y)]
    count = len(redact.analyse(src, index, (doc_id, index)).leaves)
    others = [n for n in range(count) if n not in objs]
    edits.append({"type": "move", "id": "rest", "objs": others, "box": [0, 0, 1, 1], "x": 0, "y": 0, "w": 1, "h": 1, "gone": True})
    fonts.begin(redact.font_files([{"edits": edits}]))
    pdf = pdfium.PdfDocument.new()
    pdf.import_pages(src, [index])
    page = _apply(pdf, 0, edits, (doc_id, index))
    for i in reversed(range(C.FPDFPage_GetAnnotCount(page))):
        C.FPDFPage_RemoveAnnot(page, i)
    page.set_rotation(0)
    # haqiqiy chegarasi rasmdan olinadi
    ink = render_page(page, 2, 0, (255, 255, 255, 0)).getchannel("A").getbbox()
    if ink:
        x, y, w, h = ink[0] / 2 - .5, ink[1] / 2 - .5, (ink[2] - ink[0]) / 2 + 1, (ink[3] - ink[1]) / 2 + 1
    l, _, _, t = frame(page)
    box = (l + x, t - y - h, l + x + w, t - y)
    page.set_mediabox(*box)
    page.set_cropbox(*box)
    img = render_page(page, min(4, 3000 / max(w, h)), 0, (255, 255, 255, 0))
    page.close()
    clean = pdfium.PdfDocument.new()
    clean.import_pages(pdf)
    ASSETS[asset_id] = _save(clean)
    out = io.BytesIO()
    img.save(out, "PNG")
    return out.getvalue(), x, y, w, h


# ---------------------------------------------------------------- yig'ish

def _apply(pdf, index, edits, key=None):
    page = pdf[index]
    changes = [e for e in edits if e["type"] in ("retext", "move")]
    erases = [e for e in edits if e["type"] == "erase"]
    if changes:
        page.close()
        page = redact.rearrange(pdf, index, changes, key)
    if erases:
        page = redact.erase(pdf, page, index, erases)
    rest = [e for e in edits if e["type"] not in CONTENT]
    for e in rest:
        if e["type"] == "highlight":
            add_rect(page, e["x"], e["y"], e["w"], e["h"], e["color"], multiply=True)
        elif e["type"] == "text":
            add_text(pdf, page, e)
        elif e["type"] == "image":
            add_image(pdf, page, ASSETS[e["src"]], e["cx"], e["cy"], e["w"], e["h"], e["angle"])
    if rest:
        commit(page)
    return page


def fonts_needed(plan_json):
    return json.dumps(sorted(redact.font_files(json.loads(plan_json))))


def _assemble(plan, subset):
    edits = [e for p in plan for e in p["edits"]]
    fonts.begin(redact.font_files(plan) if subset else None)
    ids = list(dict.fromkeys(p["doc"] for p in plan))
    source = DOCS[ids[0]]
    used = [p["page"] for p in plan]
    content = any(e["type"] in CONTENT for e in edits)

    # Butun fayl saqlanayotgan bo'lsa, nusxaning o'zida ishlaymiz: shakl maydonlari va
    # mundarija yo'qolmaydi. Aks holda faqat kerakli sahifalar yangi faylga ko'chiriladi.
    if len(ids) == 1 and not content and not source["password"] and sorted(used) == list(range(len(source["pdf"]))):
        pdf = pdfium.PdfDocument(source["data"])
        order = used
    else:
        pdf = pdfium.PdfDocument.new()
        place = {}
        for doc_id in ids:
            mine = [k for k, p in enumerate(plan) if p["doc"] == doc_id]
            rounds = []  # bir sahifa ikki marta kerak bo'lsa, alohida ko'chiriladi
            for k in mine:
                for r in rounds:
                    if plan[k]["page"] not in {plan[j]["page"] for j in r}:
                        r.append(k)
                        break
                else:
                    rounds.append([k])
            for r in rounds:
                start = len(pdf)
                pdf.import_pages(DOCS[doc_id]["pdf"], [plan[k]["page"] for k in r])
                place.update({k: start + n for n, k in enumerate(r)})
        order = [place[k] for k in range(len(plan))]
    if order != list(range(len(order))):
        C.FPDF_MovePages(pdf, (ctypes.c_int * len(order))(*order), len(order), 0)

    for i, p in enumerate(plan):
        page = _apply(pdf, i, p["edits"], (p["doc"], p["page"])) if p["edits"] else pdf[i]
        if p.get("words"):
            _add_ocr(pdf, page, p)
        if p.get("crop"):
            l, _, _, t = frame(page)
            x, y, w, h = p["crop"]
            box = (l + x, t - y - h, l + x + w, t - y)
            page.set_mediabox(*box)
            page.set_cropbox(*box)
        if page.get_rotation() != p["rot"]:
            page.set_rotation(p["rot"])
        page.close()

    if content:
        # O'chirilgan matn faylning "keraksiz" qismida ham qolmasligi uchun toza nusxa olinadi.
        clean = pdfium.PdfDocument.new()
        clean.import_pages(pdf)
        pdf = clean
    return pdf


def _add_ocr(pdf, page, plan):
    """OCR so'zlari (wrot burilishdagi view koordinatalarda) qidiriladigan qatlam bo'lib qo'shiladi."""
    words, rot = plan["words"], plan.get("wrot", plan["rot"])
    hidden = [e for e in plan["edits"] if e["type"] == "erase"]
    l, b, r, t = frame(page)
    w, h = r - l, t - b
    local = []
    for v in words:
        ax, ay = to_local(v["x0"], v["y0"], rot, w, h)
        bx, by = to_local(v["x1"], v["y1"], rot, w, h)
        box = min(ax, bx), min(ay, by), max(ax, bx), max(ay, by)
        if any(box[0] < e["x"] + e["w"] and box[2] > e["x"] and box[1] < e["y"] + e["h"] and box[3] > e["y"] for e in hidden):
            continue    # o'chirilgan joydagi matn qidiruvda ham chiqmaydi
        local.append({"t": v["t"], "x0": box[0], "y0": box[1], "x1": box[2], "y1": box[3], "angle": -rot})
    add_hidden_words(pdf, page, local)
    commit(page)


def build(plan_json, level=""):
    """level: "" - asl sifat, "good" yoki "small" - hajmi kichraytirilgan."""
    data = _save(_assemble(json.loads(plan_json), subset=True))
    if level:
        import shrink
        data = shrink.shrink(data, level)
    return data


# ---------------------------------------------------------------- Excel va OCR

def prepare(plan_json):
    """Rejani yig'ib, har bir sahifada matn bor-yo'qligini aytadi."""
    pdf = _assemble(json.loads(plan_json), subset=False)
    WORK.clear()
    WORK["pdf"] = pdf
    out = []
    for i in range(len(pdf)):
        page = pdf[i]
        words = word_styles(page, read_words(page))
        letters = sum(len(w["t"]) for w in words if not w["hidden"])
        hidden = sum(len(w["t"]) for w in words if w["hidden"])
        l, b, r, t = frame(page)
        picture = 0
        for obj in page.get_objects(filter=[C.FPDF_PAGEOBJ_IMAGE], max_depth=4):
            try:
                x0, y0, x1, y1 = obj.get_bounds()
                picture = max(picture, abs((x1 - x0) * (y1 - y0)) / ((r - l) * (t - b)))
            except pdfium.PdfiumError:
                pass
        # Skaner: deyarli matnsiz, lekin sahifaning katta qismini rasm egallagan
        out.append({"letters": letters, "scan": letters < 30 and picture > .3, "hidden": hidden > 30})
        page.close()
    return json.dumps(out)


def page_png(index, dpi, deskew=False):
    """Sahifaning ko'rinadigan holatdagi PNG rasmi; qiyshiq skaner to'g'rilanadi va tozalanadi."""
    page = WORK["pdf"][index]
    img = render_page(page, dpi / 72, page.get_rotation()).convert("RGB")
    page.close()
    if deskew:
        import scan
        img = scan.straighten(scan.whiten(scan.trim(img)))
        keep = io.BytesIO()
        img.resize((round(img.width * 200 / dpi), round(img.height * 200 / dpi)), Image.Resampling.LANCZOS).save(keep, "JPEG", quality=90)
        WORK[index] = keep.getvalue()
        img = img.convert("L")
    out = io.BytesIO()
    img.save(out, "PNG", compress_level=1)
    return out.getvalue()


def extract(index, words_json=None, dpi=300, key=""):
    """Sahifa jadvallari: [{kind, rows: [[{t, rs, cs, c, w}]]}]. words_json - OCR natijasi (piksellarda).

    key berilsa, o'qilgan narsa Word uchun eslab qolinadi; w - shu katakdagi so'zlar raqami.
    """
    import tables
    page = WORK["pdf"][index]
    if words_json:
        k = 72 / dpi
        words = [{**w, **{n: w[n] * k for n in ("x0", "y0", "x1", "y1")}} for w in json.loads(words_json)]
        scan = WORK.pop(index)
        gray = Image.open(io.BytesIO(scan)).convert("L")
        gray = gray.resize((gray.width * 3 // 4, gray.height * 3 // 4), Image.Resampling.BOX)
        zoom = gray.width / (view_size(page.get_rotation(), *_size(page))[0])
    else:
        rot, (w, h), scan = page.get_rotation(), _size(page), None
        words = []
        for v in word_styles(page, read_words(page)):
            if v["hidden"]:
                continue
            x0, y0, x1, y1 = box_to_view((v["x0"], v["y0"], v["x1"], v["y1"]), rot, w, h)
            words.append({**v, "x0": x0, "y0": y0, "x1": x1, "y1": y1, "angle": (v["angle"] + rot) % 360,
                          "base": to_view(v["ox"], v["oy"], rot, w, h)[1]})
        zoom = 2
        gray = render_page(page, zoom, rot).convert("L")
    for n, v in enumerate(words):
        v["id"] = n
    blocks, rest = tables.ruled(words, gray, zoom, scan=bool(words_json))
    if key:
        run = key.split("/")[0]
        for old in [k for k in READ if k.split("/")[0] != run]:
            del READ[old]
        w, h = view_size(page.get_rotation(), *_size(page))
        READ[key] = {"pdf": WORK["pdf"], "index": index, "jpg": scan, "scan": bool(words_json), "w": w, "h": h,
                     "blocks": blocks, "rest": rest}
    page.close()
    return json.dumps(tables.simple(blocks, rest))


def _without_text(pdf, index, rest, zoom):
    """Sahifaning matnsiz rasmi. Jadvaldan tashqaridagi qiya yozuv rasmda qoladi."""
    doc = redact.analyse(pdf, index)
    keep = {c.obj for w in rest if w["lost"] for c in doc.chars[w["i"]:w["last"] + 1]}
    one = pdfium.PdfDocument(doc.save([(lambda n: doc.leaves[n].kind != "text" or n in keep, None)]))
    return render_page(one[0], zoom, one[0].get_rotation()).convert("RGB")


def word_page(key, edits_json="[]", exact=False):
    """O'qilgan sahifani Word ko'rinishiga keltiradi. edits: [{w: [so'zlar], t: yangi matn}]"""
    import numpy as np
    import word
    entry = READ[key]
    if exact:
        if entry["jpg"]:
            img = Image.open(io.BytesIO(entry["jpg"])).convert("RGB")
        else:
            page = entry["pdf"][entry["index"]]
            img = render_page(page, _zoom(page, 200), page.get_rotation()).convert("RGB")
        entry["word"] = word.whole(img, entry["w"], entry["h"])
        return
    if entry["jpg"]:
        img = Image.open(io.BytesIO(entry["jpg"])).convert("RGB")
        zoom = img.width / entry["w"]
    else:
        zoom = min(3, 5000 / max(entry["w"], entry["h"]))
        word.mark_turned(entry["rest"])
        img = _without_text(entry["pdf"], entry["index"], entry["rest"], zoom)
    entry["word"] = word.page(entry, np.asarray(img), zoom, json.loads(edits_json))


def word_file(keys_json):
    import word
    return word.write([READ[k].pop("word") for k in json.loads(keys_json)])


# ---------------------------------------------------------------- skanerni yaxshilash

def improve(doc_id, index, new_id, straight=True, white=True):
    """Skaner sahifaning to'g'rilangan va tozalangan nusxasi yangi hujjat bo'ladi. Qiyalik burchagi qaytadi."""
    import scan
    page = DOCS[doc_id]["pdf"][index]
    w, h = _size(page)
    dpi = 150
    for obj in page.get_objects(filter=[C.FPDF_PAGEOBJ_IMAGE], max_depth=4):
        dpi = max(dpi, obj.get_px_size()[0] / max((obj.get_bounds()[2] - obj.get_bounds()[0]) / 72, .1))
    img = render_page(page, _zoom(page, min(dpi, 300)), 0).convert("RGB")
    page.close()
    turn = DOCS[doc_id]["pdf"][index].get_rotation()
    img = scan.trim(img)
    if white:
        img = scan.whiten(img)
    angle = 0
    if straight:
        seen = img.rotate(-turn, expand=True) if turn else img
        angle = scan.skew(seen)
        if abs(angle) >= .15:
            img = img.rotate(angle, Image.Resampling.BICUBIC, fillcolor="white")
    out = io.BytesIO()
    img.save(out, "JPEG", quality=88)
    pdf = pdfium.PdfDocument.new()
    new = pdf.new_page(w, h)
    add_image(pdf, new, out.getvalue(), w / 2, h / 2, w, h)
    commit(new)
    _register(new_id, _save(pdf))
    return json.dumps({"angle": round(angle, 1), "w": w, "h": h})


def _size(page):
    l, b, r, t = frame(page)
    return r - l, t - b


def xlsx(sheets_json, numbers=True):
    import sheets
    return sheets.write(json.loads(sheets_json), numbers)


# ---------------------------------------------------------------- bir nechta fayl

def _zip(files):
    import zipfile
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_STORED) as z:
        for name, data in files:
            z.writestr(name, data)
    return out.getvalue()


def build_many(plans_json, names_json, level=""):
    """Har bir reja alohida PDF bo'lib, bitta ZIP ichida."""
    return _zip((name, build(json.dumps(plan), level))
                for plan, name in zip(json.loads(plans_json), json.loads(names_json)))


def build_images(plan_json, names_json, dpi=200):
    pdf = pdfium.PdfDocument(build(plan_json))
    files = []
    for i, name in enumerate(json.loads(names_json)):
        page = pdf[i]
        out = io.BytesIO()
        render_page(page, dpi / 72, page.get_rotation()).convert("RGB").save(out, "PNG")
        files.append((name, out.getvalue()))
        page.close()
    return files[0][1] if len(files) == 1 else _zip(files)
