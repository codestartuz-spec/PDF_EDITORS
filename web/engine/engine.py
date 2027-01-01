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
from geometry import box_to_view, to_local, view_size
from page import (add_hidden_words, add_image, add_rect, add_text, commit, frame, read_words,
                  render as render_page, text_lines)

DOCS = {}    # id -> {pdf, data, password}
ASSETS = {}  # id -> rasm baytlari
WORK = {}    # Excel/OCR uchun yig'ilgan vaqtinchalik hujjat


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


def _save(pdf):
    out = io.BytesIO()
    pdf.save(out, flags=C.FPDF_NO_INCREMENTAL)
    return out.getvalue()


# ---------------------------------------------------------------- ko'rsatish

CONTENT = ("retext", "move", "erase")  # sahifa mazmunini o'zgartiradigan, yadro chizadigan tahrirlar


def _preview(doc_id, index, edits_json):
    """Sahifa; agar tahrir bo'lsa, o'zgartirilgan vaqtinchalik nusxasi."""
    src = DOCS[doc_id]["pdf"]
    edits = [e for e in json.loads(edits_json) if e["type"] in CONTENT]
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


def snip(doc_id, index, edits_json, x, y, w, h):
    """Sahifaning bir bo'lagini PNG rasm qilib beradi."""
    _, page = _preview(doc_id, index, edits_json)
    k = 3
    img = render_page(page, k, 0).crop((int(x * k), int(y * k), int((x + w) * k), int((y + h) * k)))
    out = io.BytesIO()
    img.convert("RGB").save(out, "PNG")
    return out.getvalue()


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
        if p.get("crop"):
            l, _, _, t = frame(page)
            x, y, w, h = p["crop"]
            box = (l + x, t - y - h, l + x + w, t - y)
            page.set_mediabox(*box)
            page.set_cropbox(*box)
        if page.get_rotation() != p["rot"]:
            page.set_rotation(p["rot"])
        if p.get("words"):
            _add_ocr(pdf, page, p["words"], p["rot"])
        page.close()

    if content:
        # O'chirilgan matn faylning "keraksiz" qismida ham qolmasligi uchun toza nusxa olinadi.
        clean = pdfium.PdfDocument.new()
        clean.import_pages(pdf)
        pdf = clean
    return pdf


def _add_ocr(pdf, page, words, rot):
    """OCR so'zlari (view koordinatalarda) qidiriladigan qatlam bo'lib qo'shiladi."""
    l, b, r, t = frame(page)
    w, h = r - l, t - b
    local = []
    for v in words:
        ax, ay = to_local(v["x0"], v["y0"], rot, w, h)
        bx, by = to_local(v["x1"], v["y1"], rot, w, h)
        local.append({"t": v["t"], "x0": min(ax, bx), "y0": min(ay, by), "x1": max(ax, bx),
                      "y1": max(ay, by), "angle": -rot})
    add_hidden_words(pdf, page, local)
    commit(page)


def build(plan_json):
    return _save(_assemble(json.loads(plan_json), subset=True))


# ---------------------------------------------------------------- Excel va OCR

def prepare(plan_json):
    """Rejani yig'ib, har bir sahifada matn bor-yo'qligini aytadi."""
    pdf = _assemble(json.loads(plan_json), subset=False)
    WORK.clear()
    WORK["pdf"] = pdf
    out = []
    for i in range(len(pdf)):
        page = pdf[i]
        letters = sum(len(w["t"]) for w in read_words(page))
        l, b, r, t = frame(page)
        picture = 0
        for obj in page.get_objects(filter=[C.FPDF_PAGEOBJ_IMAGE], max_depth=4):
            try:
                x0, y0, x1, y1 = obj.get_bounds()
                picture = max(picture, abs((x1 - x0) * (y1 - y0)) / ((r - l) * (t - b)))
            except pdfium.PdfiumError:
                pass
        # Skaner: deyarli matnsiz, lekin sahifaning katta qismini rasm egallagan
        out.append({"letters": letters, "scan": letters < 30 and picture > .3})
        page.close()
    return json.dumps(out)


def page_png(index, dpi, deskew=False):
    """Sahifaning ko'rinadigan holatdagi PNG rasmi; qiyshiq skaner to'g'rilanadi."""
    page = WORK["pdf"][index]
    img = render_page(page, dpi / 72, page.get_rotation()).convert("RGB")
    page.close()
    if deskew:
        import scan
        img = scan.straighten(img.convert("L"))
        WORK[index] = img
    out = io.BytesIO()
    img.save(out, "PNG", compress_level=1)
    return out.getvalue()


def extract(index, words_json=None, dpi=300):
    """Sahifa jadvallari: [{kind, rows: [[{t, rs, cs, c}]]}]. words_json - OCR natijasi (piksellarda)."""
    import tables
    page = WORK["pdf"][index]
    if words_json:
        k = 72 / dpi
        words = [{**w, **{n: w[n] * k for n in ("x0", "y0", "x1", "y1")}} for w in json.loads(words_json)]
        gray = WORK.pop(index)
        gray = gray.resize((gray.width // 2, gray.height // 2), Image.Resampling.BOX)
        zoom = gray.width / (view_size(page.get_rotation(), *_size(page))[0])
    else:
        rot, (w, h) = page.get_rotation(), _size(page)
        words = []
        for v in read_words(page):
            x0, y0, x1, y1 = box_to_view((v["x0"], v["y0"], v["x1"], v["y1"]), rot, w, h)
            words.append({"t": v["t"], "x0": x0, "y0": y0, "x1": x1, "y1": y1})
        zoom = 2
        gray = render_page(page, zoom, rot).convert("L")
    page.close()
    return json.dumps(tables.extract(words, gray, zoom, scan=bool(words_json)))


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


def build_many(plans_json, names_json):
    """Har bir reja alohida PDF bo'lib, bitta ZIP ichida."""
    return _zip((name, build(json.dumps(plan)))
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
