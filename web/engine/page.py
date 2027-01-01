"""Bitta PDF sahifa: matnni o'qish va mazmunini o'zgartirish (PDFium orqali)."""
import ctypes
import io
from math import atan2, cos, degrees, hypot, radians, sin

import pypdfium2 as pdfium
import pypdfium2.raw as C
from PIL import Image

import fonts
from geometry import around, bounds, mul, rgb

IDENTITY = (1, 0, 0, 1, 0, 0)


def _addr(ptr):
    return ctypes.cast(ptr, ctypes.c_void_p).value


def _f():
    return ctypes.c_float()


def _d():
    return ctypes.c_double()


def frame(page):
    """(left, bottom, right, top) - sahifaning ko'rinadigan, burilmagan to'rtburchagi."""
    m = page.get_mediabox()
    c = page.get_cropbox()
    box = max(m[0], c[0]), max(m[1], c[1]), min(m[2], c[2]), min(m[3], c[3])
    return box if box[2] - box[0] > 1 and box[3] - box[1] > 1 else m


def render(page, scale, rot=0, paper=(255, 255, 255, 255)):
    """Sahifani PIL rasmga aylantiradi; rot - xohlangan yakuniy burilish."""
    bitmap = page.render(scale=scale, rotation=(rot - page.get_rotation()) % 360,
                         force_bitmap_format=C.FPDFBitmap_BGRA, rev_byteorder=True,
                         fill_color=paper)
    img = Image.frombuffer("RGBA", (bitmap.width, bitmap.height), bytes(bitmap.buffer),
                           "raw", "RGBA", bitmap.stride, 1)
    bitmap.close()
    return img


# ---------------------------------------------------------------- obyektlar

def walk(page):
    """Hamma obyektlar, jumladan ichma-ich shakllar: (obyekt, ota-shakl, ota matritsasi)."""
    out = []

    def visit(count, get, parent, matrix):
        for i in range(count):
            obj = get(i)
            if not obj:
                continue
            out.append((obj, parent, matrix))
            if C.FPDFPageObj_GetType(obj) == C.FPDF_PAGEOBJ_FORM:
                visit(C.FPDFFormObj_CountObjects(obj),
                      lambda k, o=obj: C.FPDFFormObj_GetObject(o, k),
                      obj, mul(get_matrix(obj), matrix))

    visit(C.FPDFPage_CountObjects(page), lambda i: C.FPDFPage_GetObject(page, i), None, IDENTITY)
    return out


def get_matrix(obj):
    m = C.FS_MATRIX()
    C.FPDFPageObj_GetMatrix(obj, m)
    return m.a, m.b, m.c, m.d, m.e, m.f


def set_matrix(obj, m):
    C.FPDFPageObj_SetMatrix(obj, C.FS_MATRIX(*m))


def obj_bounds(obj, matrix):
    v = [_f() for _ in range(4)]
    if not C.FPDFPageObj_GetBounds(obj, *v):
        return None
    return bounds([x.value for x in v], matrix)


def commit(page):
    if not C.FPDFPage_GenerateContent(page):
        raise RuntimeError("Sahifani saqlab bo'lmadi")


def utf16(text):
    data = (text + "\0").encode("utf-16-le")
    buf = ctypes.create_string_buffer(data, len(data))
    return ctypes.cast(buf, C.FPDF_WIDESTRING)


# ---------------------------------------------------------------- matnni o'qish

class Char:
    __slots__ = ("t", "x0", "y0", "x1", "y1", "ox", "oy", "obj", "size", "angle", "i")


def read_chars(page):
    """Belgilar, local koordinatalarda. Bo'sh joy va PDFium qo'shgan belgilar t=' ' bo'ladi."""
    left, _, _, top = frame(page)
    tp = C.FPDFText_LoadPage(page)
    chars = []
    try:
        a, b, c, d = _d(), _d(), _d(), _d()
        m = C.FS_MATRIX()
        high = None
        for i in range(C.FPDFText_CountChars(tp)):
            code = C.FPDFText_GetUnicode(tp, i)
            if 0xD800 <= code < 0xDC00:
                high = code
                continue
            if high and 0xDC00 <= code < 0xE000:
                code = 0x10000 + ((high - 0xD800) << 10) + code - 0xDC00
            high = None
            ch = Char()
            ch.i = i
            ch.t = chr(code) if code > 32 and code not in (0xA0, 0xFFFE, 0xFFFF) else " "
            ch.obj = None
            if code in (0, 10, 13) or C.FPDFText_IsGenerated(tp, i) == 1:
                ch.t = " "
                ch.size = 0
                chars.append(ch)
                continue
            C.FPDFText_GetCharBox(tp, i, a, b, c, d)
            ch.x0, ch.x1 = a.value - left, b.value - left
            ch.y0, ch.y1 = top - d.value, top - c.value
            C.FPDFText_GetCharOrigin(tp, i, a, b)
            ch.ox, ch.oy = a.value - left, top - b.value
            C.FPDFText_GetMatrix(tp, i, m)
            ch.size = C.FPDFText_GetFontSize(tp, i) * (hypot(m.c, m.d) or 1)
            ch.angle = -degrees(atan2(m.b, m.a))
            ch.obj = _addr(C.FPDFText_GetTextObject(tp, i))
            chars.append(ch)
    finally:
        C.FPDFText_ClosePage(tp)
    return chars


def _style(tp, i):
    flags = ctypes.c_int()
    n = C.FPDFText_GetFontInfo(tp, i, None, 0, flags)
    buf = ctypes.create_string_buffer(max(n, 1))
    C.FPDFText_GetFontInfo(tp, i, buf, n, flags)
    name = buf.value.decode("utf-8", "replace")
    weight = C.FPDFText_GetFontWeight(tp, i)
    v = [ctypes.c_uint() for _ in range(4)]
    C.FPDFText_GetFillColor(tp, i, *v)
    low = name.lower()
    if flags.value & 1 or any(s in low for s in ("courier", "mono", "consol")):
        family = "mono"
    elif any(s in low for s in ("arial", "helvet", "sans", "calibri", "verdana", "tahoma")):
        family = "sans"
    elif flags.value & 2 or any(s in low for s in ("times", "serif", "roman", "georgia", "cambria")):
        family = "serif"
    else:
        family = "sans"
    return {
        "family": family, "fontName": name.split("+")[-1],
        # qalinlik soni ba'zan noto'g'ri bo'ladi, shrift nomi ishonchliroq
        "bold": any(s in low for s in ("bold", "black", "heavy")) or (
            weight >= 600 and not any(s in low for s in ("italic", "oblique", "regular", "roman", "light"))),
        "italic": bool(flags.value & 64) or "italic" in low or "oblique" in low,
        "color": "#%02x%02x%02x" % tuple(x.value & 255 for x in v[:3]),
    }


def word_styles(page, words):
    """read_words natijasiga shrift, rang va ko'rinmaslik belgisini qo'shadi."""
    tp, seen = C.FPDFText_LoadPage(page), {}
    try:
        for w in words:
            obj = C.FPDFText_GetTextObject(tp, w["i"])
            key = _addr(obj)
            if key not in seen:
                seen[key] = {**_style(tp, w["i"]),
                             "hidden": C.FPDFTextObj_GetTextRenderMode(obj) == C.FPDF_TEXTRENDERMODE_INVISIBLE}
            w.update(seen[key])
    finally:
        C.FPDFText_ClosePage(tp)
    return words


def text_lines(page, chars):
    """Foydalanuvchi bosib o'zgartira oladigan matn satrlari. ch.obj - matn buyrug'ining raqami."""
    runs, by_obj, space = [], {}, False
    for ch in chars:
        if ch.obj is None:
            space = True
            continue
        run = by_obj.get(ch.obj)
        if run is None:
            run = by_obj[ch.obj] = {"chars": [], "text": ""}
            runs.append(run)
            run["space"] = space
        elif space and not run["text"].endswith(" "):
            run["text"] += " "
        run["chars"].append(ch)
        run["text"] += ch.t
        space = False

    lines = []
    for run in runs:
        ink = [c for c in run["chars"] if c.t != " "]
        first = run["chars"][0]
        a = radians(first.angle)
        # satr yo'nalishi bo'yicha o'q: u - bo'ylama, v - ko'ndalang
        us = [(x * cos(a) + y * sin(a)) for c in (ink or run["chars"]) for x in (c.x0, c.x1) for y in (c.y0, c.y1)]
        run.update(u0=min(us), u1=max(us), v=-first.ox * sin(a) + first.oy * cos(a),
                   size=first.size, angle=first.angle, ink=ink)
        prev = lines[-1] if lines else None
        if (prev and abs(prev["angle"] - run["angle"]) < 1 and abs(prev["v"] - run["v"]) < .25 * prev["size"]
                and -.5 * prev["size"] < run["u0"] - prev["u1"] < 1.1 * prev["size"]):
            gap = run["u0"] - prev["u1"] > .18 * prev["size"]
            if (run["space"] or gap) and not prev["text"].endswith(" ") and not run["text"].startswith(" "):
                prev["text"] += " "
            prev["text"] += run["text"]
            prev["u1"] = max(prev["u1"], run["u1"])
            prev["runs"].append(run)
        else:
            lines.append({**run, "runs": [run]})

    out, tp = [], C.FPDFText_LoadPage(page)
    for line in lines:
        ink = [c for r in line["runs"] for c in r["ink"]]
        if not ink or line["size"] < 1:
            continue
        main = max(line["runs"], key=lambda r: len(r["ink"]))["ink"][0]
        objs = [r["chars"][0].obj for r in line["runs"]]
        out.append({
            "objs": objs, "text": line["text"].strip(),
            "x": ink[0].ox, "y": ink[0].oy, "angle": round(line["angle"], 2),
            "size": round(main.size, 2), "width": line["u1"] - line["u0"],
            "box": [min(c.x0 for c in ink), min(c.y0 for c in ink),
                    max(c.x1 for c in ink), max(c.y1 for c in ink)],
            **_style(tp, main.i)})
    C.FPDFText_ClosePage(tp)
    return out


def read_words(page):
    """So'zlar local koordinatalarda: {t, x0, y0, x1, y1, angle}."""
    words, cur, last = [], None, None
    for ch in read_chars(page):
        if ch.obj is None or ch.t == " ":
            cur = None
            continue
        if cur:
            size = max(last.size, 1)
            a = radians(last.angle)
            du = (ch.ox - last.ox) * cos(a) + (ch.oy - last.oy) * sin(a)
            dv = (ch.oy - last.oy) * cos(a) - (ch.ox - last.ox) * sin(a)
            width = max(last.x1 - last.x0, last.y1 - last.y0) if last.size else 0
            if abs(dv) > .4 * size or du < -.2 * size or du > width + .45 * size:
                cur = None
        if cur is None:
            cur = {"t": "", "x0": ch.x0, "y0": ch.y0, "x1": ch.x1, "y1": ch.y1,
                   "angle": round(ch.angle), "size": ch.size, "i": ch.i, "ox": ch.ox, "oy": ch.oy}
            words.append(cur)
        cur["t"] += ch.t
        cur["last"] = ch.i
        cur["x0"], cur["y0"] = min(cur["x0"], ch.x0), min(cur["y0"], ch.y0)
        cur["x1"], cur["y1"] = max(cur["x1"], ch.x1), max(cur["y1"], ch.y1)
        last = ch
    return words


# ---------------------------------------------------------------- qo'shish

def add_line(pdf, page, text, x, y, angle, style, width=None, invisible=False):
    """Bir satr matn; (x, y) - asos chizig'ining boshi, local koordinatalarda."""
    if not text.strip():
        return
    left, _, _, top = frame(page)
    obj = C.FPDFPageObj_CreateTextObj(pdf, fonts.load(pdf, style), style["size"])
    C.FPDFText_SetText(obj, utf16(text))
    stretch = 1
    if width:
        natural = obj_bounds(obj, IDENTITY)
        if natural and natural[2] - natural[0] > .1:
            stretch = width / (natural[2] - natural[0])
    a = radians(angle)
    set_matrix(obj, (stretch * cos(a), -stretch * sin(a), sin(a), cos(a), left + x, top - y))
    C.FPDFPageObj_SetFillColor(obj, *rgb(style.get("color", "#000000")), 255)
    if invisible:
        C.FPDFTextObj_SetTextRenderMode(obj, C.FPDF_TEXTRENDERMODE_INVISIBLE)
    C.FPDFPage_InsertObject(page, obj)


def add_text(pdf, page, e):
    """Ko'p satrli matn qutisi, joylashuvi brauzerdagi CSS bilan bir xil."""
    size, step = e["size"], e["size"] * 1.2
    ascent, descent = fonts.METRICS[e["family"]]
    for i, line in enumerate(e["text"].split("\n")):
        base = -e["h"] / 2 + i * step + (step - (ascent + descent) * size) / 2 + ascent * size
        x, y = around(e["cx"], e["cy"], -e["w"] / 2, base, e["angle"])
        add_line(pdf, page, line, x, y, e["angle"], e)


def add_image(pdf, page, data, cx, cy, w, h, angle=0):
    left, _, _, top = frame(page)
    if data[:4] == b"%PDF":
        return add_piece(pdf, page, data, cx, cy, w, h, angle)
    image = pdfium.PdfImage.new(pdf)
    obj = image.raw
    if data[:3] == b"\xff\xd8\xff":
        image.load_jpeg(io.BytesIO(data), inline=True)
    else:
        img = Image.open(io.BytesIO(data)).convert("RGBA")
        opaque = img.getextrema()[3][0] == 255
        bitmap = pdfium.PdfBitmap.from_pil(img.convert("RGB") if opaque else img)
        C.FPDFImageObj_SetBitmap(None, 0, obj, bitmap)
        bitmap.close()
    a = radians(angle)
    x, y = around(cx, cy, -w / 2, h / 2, angle)
    set_matrix(obj, (w * cos(a), -w * sin(a), h * sin(a), h * cos(a), left + x, top - y))
    page.insert_obj(image)


def add_piece(pdf, page, data, cx, cy, w, h, angle):
    """Boshqa sahifadan olingan qism: matni matnligicha, chiziqlari chiziqligicha qo'yiladi."""
    left, _, _, top = frame(page)
    src = pdfium.PdfDocument(data)
    one = src[0]
    l, b, r, t = frame(one)
    one.close()
    shared = C.FPDF_NewXObjectFromPage(pdf, src, 0)
    obj = C.FPDF_NewFormObjectFromXObject(shared)
    C.FPDF_CloseXObject(shared)
    a = radians(angle)
    x, y = around(cx, cy, -w / 2, h / 2, angle)
    turn = (w / (r - l) * cos(a), -w / (r - l) * sin(a), h / (t - b) * sin(a), h / (t - b) * cos(a), left + x, top - y)
    set_matrix(obj, turn)  # PDFium qismning chap pastki burchagini (0, 0) ga o'zi keltiradi
    C.FPDFPage_InsertObject(page, obj)
    src.close()


def add_rect(page, x, y, w, h, color, multiply=False):
    left, _, _, top = frame(page)
    obj = C.FPDFPageObj_CreateNewRect(left + x, top - y - h, w, h)
    C.FPDFPageObj_SetFillColor(obj, *rgb(color), 255)
    C.FPDFPath_SetDrawMode(obj, C.FPDF_FILLMODE_WINDING, 0)
    if multiply:
        C.FPDFPageObj_SetBlendMode(obj, b"Multiply")
    C.FPDFPage_InsertObject(page, obj)


def add_hidden_words(pdf, page, words):
    """Ko'rinmas, lekin qidiriladigan va nusxalanadigan matn qatlami."""
    for w in words:
        along, across = w["x1"] - w["x0"], w["y1"] - w["y0"]
        angle = w.get("angle", 0)
        if round(angle / 90) % 2:
            along, across = across, along
        size = max(across * .95, 2)
        x, y = around((w["x0"] + w["x1"]) / 2, (w["y0"] + w["y1"]) / 2, -along / 2, across * .35, angle)
        add_line(pdf, page, w["t"] + " ", x, y, angle, {"family": "sans", "size": size}, along, invisible=True)
