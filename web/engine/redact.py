"""Sahifa mazmunini tahrirlash: matnni almashtirish, qismlarni surish va sohani chinakam o'chirish.

Oddiy "oq to'rtburchak" ostida matn qolib ketadi va uni nusxalab olish mumkin. Bu yerda matn
PDF ichidan olib tashlanadi. Buni toza bajarib bo'lmasa, sahifa rasmga aylantiriladi va qolgan
matn ko'rinmas qatlam bo'lib qaytariladi.
"""
import io

import pypdfium2 as pdfium
import pypdfium2.raw as C

import fonts
from content import Content
from page import add_hidden_words, add_image, add_line, add_rect, commit, frame, read_chars, read_words, render

_cache = {}  # kalit -> Content (asl sahifalar tahlili)


def single(pdf, index):
    one = pdfium.PdfDocument.new()
    one.import_pages(pdf, [index])
    out = io.BytesIO()
    one.save(out)
    return out.getvalue()


def analyse(pdf, index, key=None):
    if key is None:
        return Content(single(pdf, index))
    if key not in _cache:
        while len(_cache) > 5:
            _cache.pop(next(iter(_cache)))
        _cache[key] = Content(single(pdf, index))
    return _cache[key]


def put(pdf, index, data):
    """Sahifani o'zgartirilgan nusxasi bilan almashtiradi."""
    pdf.import_pages(pdfium.PdfDocument(data), [0], index)
    del pdf[index + 1]
    return pdf[index]


# ---------------------------------------------------------------- surish

def _stretch(e):
    """"move" tahriri: local koordinatada (sx, sy, tx, ty)."""
    bx, by, bw, bh = e["box"]
    sx, sy = e["w"] / max(bw, .01), e["h"] / max(bh, .01)
    return sx, sy, e["x"] - bx * sx, e["y"] - by * sy


def moved(moves, leaf, t=(1, 1, 0, 0)):
    """Bargga tegishli hamma siljishlar ketma-ketligi."""
    for e in moves:
        if leaf in e["objs"]:
            sx, sy, tx, ty = _stretch(e)
            t = t[0] * sx, t[1] * sy, t[2] * sx + tx, t[3] * sy + ty
    return t


def _pdf_matrix(t, left, top):
    """Local siljishni PDF koordinatasidagi matritsaga o'tkazadi."""
    sx, sy, tx, ty = t
    return sx, 0, 0, sy, left + tx - left * sx, top - ty - top * sy


def rearrange(pdf, index, edits, key=None):
    """retext va move tahrirlari."""
    doc = analyse(pdf, index, key)
    left, _, _, top = frame(doc.view)
    moves = [e for e in edits if e["type"] == "move"]
    gone = {n for e in moves if e.get("gone") for n in e["objs"]}
    groups, place, typed = {}, {}, []   # guruh -> {barg: qanday chiziladi}

    for e in edits:
        if e["type"] != "retext":
            continue
        objs = e["objs"]
        if set(objs) & gone:
            continue
        how = None
        if e.get("keepFont") and e["text"].strip():
            if e["text"] == e.get("orig"):
                how = {n: True for n in objs}
            elif len({doc.leaves[n].font for n in objs}) == 1:
                code = doc.encode(e["text"], doc.leaves[objs[0]].font)
                how = code and {objs[0]: code}
        place.update({n: None for n in objs})
        if how:
            # asl shrift bilan: satr o'z boshidan kattalashadi va yangi joyiga suriladi
            k = e["size"] / e.get("osize", e["size"])
            t = k, k, e["x"] - e.get("ox", e["x"]) * k, e["y"] - e.get("oy", e["y"]) * k
            groups["r" + e["id"]] = (how, moved(moves, objs[0], t), True)
        elif e["text"].strip():
            typed.append((e, moved(moves, objs[0])))

    for n in range(len(doc.leaves)):
        mine = tuple(k for k, e in enumerate(moves) if n in e["objs"])
        if n in gone:
            place[n] = None
        elif mine and n not in place:
            place[n] = None
            groups.setdefault(mine, ({}, moved(moves, n), False))[0][n] = True

    layers = [(lambda n: n not in place, None)]
    # oxirgi surilgan narsa ustida turadi
    order = sorted((k for k in groups if isinstance(k, tuple)), key=max) + [k for k in groups if isinstance(k, str)]
    for k in order:
        how, t, noclip = groups[k]
        layers.append((lambda n, how=how: how.get(n, False), _pdf_matrix(t, left, top), noclip))
    page = put(pdf, index, doc.save(layers))
    for e, (sx, sy, tx, ty) in typed:
        add_line(pdf, page, e["text"], e["x"] * sx + tx, e["y"] * sy + ty, e["angle"], {**e, "size": e["size"] * sy})
    if typed:
        commit(page)
    return page


def _rewritten(doc, edits):
    """O'zgartirilgan satrlarning taxminiy o'rni: {barg: quti yoki None}."""
    where = {}
    for e in edits:
        if e["type"] != "retext":
            continue
        where.update({n: None for n in e["objs"]})
        old = [doc.leaves[n].box for n in e["objs"] if doc.leaves[n].box]
        if old and e["text"].strip():
            k = e["size"] / (e.get("osize") or e["size"])
            x0, y0, x1, y1 = _union(old)
            ox, oy = e.get("ox", e["x"]), e.get("oy", e["y"])
            long = len(e["text"]) / max(len(e.get("orig") or e["text"]), 1)
            wide, high = ((x1 - x0) * long, y1 - y0) if abs(e["angle"]) < 45 else (x1 - x0, (y1 - y0) * long)
            x, y = e["x"] + (x0 - ox) * k, e["y"] + (y0 - oy) * k
            where[e["objs"][0]] = (x, y, x + wide * k, y + high * k)
    return where


def boxes(doc, edits):
    """Ko'rinadigan barglarning hozirgi o'rni."""
    moves, where = [e for e in edits if e["type"] == "move"], _rewritten(doc, edits)
    for n, leaf in enumerate(doc.leaves):
        box = where.get(n, leaf.box)
        if box and not any(e.get("gone") and n in e["objs"] for e in moves):
            sx, sy, tx, ty = moved(moves, n)
            x0, y0, x1, y1 = box
            yield n, leaf, (x0 * sx + tx, y0 * sy + ty, x1 * sx + tx, y1 * sy + ty)


def _union(items):
    xs0, ys0, xs1, ys1 = zip(*items)
    return min(xs0), min(ys0), max(xs1), max(ys1)


def pick(doc, edits, x, y, w, h):
    """Belgilangan joydagi narsalar. w, h nol bo'lsa (bosilsa) - shu joydagi jadval yoki abzas."""
    left, bottom, right, top = frame(doc.view)
    pw, ph = right - left, top - bottom
    items = [(n, leaf, b) for n, leaf, b in boxes(doc, edits)
             if b[2] > 0 and b[3] > 0 and b[0] < pw and b[1] < ph]
    # butun sahifa foni hech qachon tanlanmaydi
    back = [n for n, leaf, b in items if leaf.kind != "text" and b[2] - b[0] > .93 * pw and b[3] - b[1] > .93 * ph]
    image = any(doc.leaves[n].kind == "image" for n in back)
    items = [i for i in items if i[0] not in back and not (image and i[1].hidden)]
    if not w and not h:
        area = _table_at(items, x, y) or _paragraph_at(items, x, y)
        if not area:
            return {"objs": [], "image": image}
        x, y, w, h = area[0] - 1, area[1] - 1, area[2] - area[0] + 2, area[3] - area[1] + 2
    chosen = []
    for n, leaf, b in items:
        bw, bh = max(b[2] - b[0], .6), max(b[3] - b[1], .6)
        mx, my = (b[0] + b[2]) / 2, (b[1] + b[3]) / 2
        ox = min(mx + bw / 2, x + w) - max(mx - bw / 2, x)
        oy = min(my + bh / 2, y + h) - max(my - bh / 2, y)
        if ox > 0 and oy > 0 and ox * oy >= .5 * bw * bh:
            chosen.append((n, b))
    if not chosen:
        return {"objs": [], "image": image}
    b = _union([c[1] for c in chosen])
    objs = {c[0] for c in chosen}
    for e in edits:
        if e["type"] == "retext" and objs & set(e["objs"]):
            objs |= set(e["objs"])
    return {"objs": sorted(objs), "box": [b[0], b[1], max(b[2] - b[0], 1), max(b[3] - b[1], 1)]}


def _grow(box, items, gx, gy):
    """Qutiga tegib turgan narsalarni qo'shib, u o'zgarmay qolguncha kengaytiradi."""
    rest = list(items)
    while True:
        near = [b for b in rest if b[0] <= box[2] + gx and b[2] >= box[0] - gx and b[1] <= box[3] + gy and b[3] >= box[1] - gy]
        if not near:
            return box
        rest = [b for b in rest if b not in near]
        box = _union([box, *near])


def _table_at(items, x, y):
    shapes = [b for _, leaf, b in items if leaf.kind != "text"]
    start = [b for b in shapes if b[0] - 2 <= x <= b[2] + 2 and b[1] - 2 <= y <= b[3] + 2]
    if start:
        return _grow(min(start, key=lambda b: (b[2] - b[0]) * (b[3] - b[1])), shapes, 1.5, 1.5)
    # katak o'rtasi: bog'langan chiziqlar guruhlaridan shu nuqtani o'rab turgani
    rest = shapes
    while rest:
        box = _grow(rest[0], rest, 1.5, 1.5)
        if box[0] <= x <= box[2] and box[1] <= y <= box[3]:
            return box
        rest = [b for b in rest if not (b[0] >= box[0] and b[1] >= box[1] and b[2] <= box[2] and b[3] <= box[3])]
    return None


def _paragraph_at(items, x, y):
    texts = [b for _, leaf, b in items if leaf.kind == "text"]
    start = next((b for b in texts if b[0] - 2 <= x <= b[2] + 2 and b[1] - 3 <= y <= b[3] + 3), None)
    if not start:
        return None
    high = start[3] - start[1]
    return _grow(start, texts, high * .8, high * .7)


# ---------------------------------------------------------------- o'chirish

def _inside(b, rects):
    """Belgining sezilarli qismi (chorakdan ko'pi) soha ostida qolsa, u ham o'chadi."""
    w, h = max(b[2] - b[0], .1), max(b[3] - b[1], .1)
    return any(max(min(b[2], r["x"] + r["w"]) - max(b[0], r["x"]), 0) / w
               * max(min(b[3], r["y"] + r["h"]) - max(b[1], r["y"]), 0) / h > .25 for r in rects)


def erase(pdf, page, index, rects):
    """rects: [{x, y, w, h, color}] local koordinatalarda. Yangi (almashtirilgan) sahifani qaytaradi."""
    page.close()
    doc = analyse(pdf, index)
    keep, need_raster = {}, False
    for n, leaf in enumerate(doc.leaves):
        if leaf.kind == "text":
            hit = {g for g, (_, b) in leaf.glyphs.items() if b and _inside(b, rects)}
            if hit:
                ink = {g for g in leaf.glyphs if leaf.text.get(g, " ").strip()}
                keep[n] = (set(leaf.glyphs) - hit) if ink - hit else False
            continue
        if not leaf.box:
            continue
        x0, y0, x1, y1 = leaf.box
        for r in rects:
            if (x0 >= r["x"] - 1 and x1 <= r["x"] + r["w"] + 1
                    and y0 >= r["y"] - 1 and y1 <= r["y"] + r["h"] + 1):
                keep[n] = False
                break
            if (leaf.kind in ("image", "shading")
                    and x0 < r["x"] + r["w"] and x1 > r["x"] and y0 < r["y"] + r["h"] and y1 > r["y"]):
                need_raster = True
    page = put(pdf, index, doc.save([(lambda n: keep.get(n, True), None)])) if keep else pdf[index]

    left, _, _, top = frame(page)
    for i in reversed(range(C.FPDFPage_GetAnnotCount(page))):
        annot = C.FPDFPage_GetAnnot(page, i)
        box = C.FS_RECTF()
        C.FPDFAnnot_GetRect(annot, box)
        C.FPDFPage_CloseAnnot(annot)
        x0, x1 = sorted((box.left - left, box.right - left))
        y0, y1 = sorted((top - box.top, top - box.bottom))
        if any(x0 < r["x"] + r["w"] and x1 > r["x"] and y0 < r["y"] + r["h"] and y1 > r["y"] for r in rects):
            C.FPDFPage_RemoveAnnot(page, i)

    for r in rects:
        add_rect(page, r["x"], r["y"], r["w"], r["h"], r["color"])
    commit(page)
    if need_raster or any(c.obj and c.t != " " and _inside((c.x0, c.y0, c.x1, c.y1), rects) for c in read_chars(page)):
        return rasterize(pdf, page, index, rects)
    return page


def rasterize(pdf, page, index, rects, dpi=200):
    """Sahifani rasmga aylantiradi; o'chirilmagan matn qidiriladigan bo'lib qoladi."""
    l, b, r, t = frame(page)
    w, h = r - l, t - b
    words = [v for v in read_words(page) if not any(
        v["x0"] < q["x"] + q["w"] and v["x1"] > q["x"] and v["y0"] < q["y"] + q["h"] and v["y1"] > q["y"]
        for q in rects)]
    rot = page.get_rotation()
    img = render(page, min(dpi / 72, 5000 / max(w, h)), 0).convert("RGB")
    out = io.BytesIO()
    img.save(out, "JPEG", quality=90)
    page.close()
    del pdf[index]
    new = pdf.new_page(w, h, index)
    add_image(pdf, new, out.getvalue(), w / 2, h / 2, w, h)
    add_hidden_words(pdf, new, words)
    commit(new)
    new.set_rotation(rot)
    return new


def font_files(plan):
    """Reja uchun kerakli shriftlar: {fayl: belgilar}. None - shrift to'liq qo'shiladi."""
    need = {}
    for p in plan:
        items = [e for e in p["edits"] if e["type"] in ("text", "retext")]
        items += [{"family": "sans", "text": w["t"]} for w in p.get("words") or []]
        for e in items:
            name = fonts.file_name(e)
            need[name] = need.get(name, "") + e["text"]
    if any(e["type"] == "erase" for p in plan for e in p["edits"]):
        # sahifa rasmga aylansa, qolgan matni shu shriftda ko'rinmas qatlam bo'ladi
        need[fonts.file_name({"family": "sans"})] = None
    return need
