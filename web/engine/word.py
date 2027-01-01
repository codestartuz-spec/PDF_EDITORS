"""Sahifani Word (.docx) ko'rinishiga o'tkazish.

Matn haqiqiy abzas, jadval haqiqiy jadval bo'ladi. Har bir satrning balandligi va oldidagi bo'sh joy
PDF'dagi o'rnidan hisoblanadi, shuning uchun varaq asliga yaqin chiqadi. Matn bo'lmagan hamma narsa
(logotip, muhr, imzo, diagramma) o'z joyida turadigan rasm bo'ladi.

Hamma o'lchamlar nuqtalarda, (0,0) chap yuqorida.
"""
import copy
import io
import re
import zipfile
from statistics import median
from xml.sax.saxutils import escape

import numpy as np
from PIL import Image, ImageFont

import fonts
from tables import _lines

KNOWN = {re.sub(r"\W", "", n).lower(): n for n in (
    "Arial", "Arial Narrow", "Arial Black", "Times New Roman", "Courier New", "Calibri", "Cambria", "Verdana", "Tahoma",
    "Georgia", "Segoe UI", "Trebuchet MS", "Garamond", "Century Gothic", "Book Antiqua", "Candara", "Consolas",
    "Constantia", "Corbel", "Comic Sans MS", "Franklin Gothic Medium", "Palatino Linotype", "Bookman Old Style",
    "Century", "Aptos", "Impact", "Lucida Console")}
KNOWN |= {"helvetica": "Arial", "liberationsans": "Arial", "liberationserif": "Times New Roman", "times": "Times New Roman",
          "timesroman": "Times New Roman", "liberationmono": "Courier New", "courier": "Courier New", "carlito": "Calibri",
          "calibrilight": "Calibri", "nimbussans": "Arial", "nimbusroman": "Times New Roman"}
DEFAULT = {"sans": "Arial", "serif": "Times New Roman", "mono": "Courier New"}
DEEP = re.compile(r"[gjpqyQ,;()\[\]ДЦЩдцщруфғқҳҚҲ_]")
ROUND = .8     # Word aniq balandlikdagi satrda asos chizig'ini taxminan shu ulushga qo'yadi


def font_name(name, family):
    base = re.split(r"[-,]", name.split("+")[-1])[0]
    key = re.sub(r"\W", "", base).lower()
    for end in ("", "psmt", "mt", "ps", "std", "pro", "regular", "bold"):
        if end and not key.endswith(end):
            continue
        if key[:len(key) - len(end)] in KNOWN:
            return KNOWN[key[:len(key) - len(end)]]
    return DEFAULT[family]


# ---------------------------------------------------------------- skanerdagi yozuvning shrifti

_rulers = {}


def _ruler(family, bold=False):
    key = family, bold
    if key not in _rulers:
        _rulers[key] = ImageFont.truetype(str(fonts.FOLDER / fonts.file_name({"family": family, "bold": bold})), 100)
    return _rulers[key]


def _ink(text, family, bold=False):
    """100 nuqtali yozuvning kengligi va siyoh yuzasi."""
    mask = _ruler(family, bold).getmask(text, "L")
    return mask.size[0], float(np.asarray(mask, np.uint8).sum()) / 255


def guess_style(words, gray, zoom):
    """OCR so'zlariga o'lcham, shrift turi va qalinlikni rasmga qarab beradi."""
    good = [w for w in words if len(w["t"]) > 2 and w.get("c", 99) > 55 and w.get("angle", 0) == 0 and w["x1"] - w["x0"] > 4]
    spread = {}
    for family in ("serif", "sans"):
        for w in good:
            w["fit_" + family] = (w["x1"] - w["x0"]) / max(_ink(w["t"], family)[0], 1) * 100
        by_line = [[w["fit_" + family] for w in l["words"]] for l in _lines(good)]
        ratio = [v / median(row) for row in by_line if len(row) > 2 for v in row]
        spread[family] = float(np.mean(np.abs(np.array(ratio) - 1))) if ratio else 1
    family = "sans" if spread["sans"] < spread["serif"] * .97 else "serif"

    for w in good:
        size = w["fit_" + family]
        x0, y0, x1, y1 = (int(w[k] * zoom) for k in ("x0", "y0", "x1", "y1"))
        box = gray[max(y0, 0):y1 + 1, max(x0, 0):x1 + 1]
        seen = float((255 - box.astype(np.float32)).sum()) / 255 / zoom ** 2 / max(size, 1) ** 2 * 1e4
        w["heavy"] = seen / max(_ink(w["t"], family)[1], 1)
    usual = median([w["heavy"] for w in good]) if good else 1
    lines = _lines(words)
    sizes = []
    for line in lines:
        for seg in line["segs"]:
            own = [w for w in seg if "heavy" in w]
            bold = bool(own) and median([w["heavy"] for w in own]) > 1.14 * usual
            fit = [(w["x1"] - w["x0"]) / max(_ink(w["t"], family, bold)[0], 1) * 100 for w in own]
            high = median([w["y1"] - w["y0"] for w in seg]) / .8
            size = median(fit) if fit else high
            size = min(max(size, .6 * high), 1.5 * high)
            sizes += [size] * sum(len(w["t"]) for w in own)
            for w in seg:
                w.update(family=family, fontName="", bold=bold, italic=False, color="#000000", size=size)
    body = median(sizes) if sizes else 11
    for line in lines:
        for seg in line["segs"]:
            size = seg[0]["size"]
            size = body if abs(size / body - 1) < .1 else size
            size = min(max(round(size * 2) / 2, 5), 90)
            flat = [w["y1"] for w in seg if not DEEP.search(w["t"])]
            base = median(flat) if flat else median([w["y1"] for w in seg]) - .21 * size
            for w in seg:
                w["size"], w["base"] = size, base


def mark_turned(words):
    """Jadvaldan tashqaridagi qiya yozuv (muhr, suv belgisi) matn emas, rasm bo'lib o'tadi."""
    turned = [w for w in words if w.get("angle", 0) % 360 != 0]
    for w in words:
        x, y = (w["x0"] + w["x1"]) / 2, (w["y0"] + w["y1"]) / 2
        w["lost"] = w.get("angle", 0) % 360 != 0 or len(w["t"]) < 3 and any(
            abs((o["x0"] + o["x1"]) / 2 - x) < 1.5 * w["size"] and abs((o["y0"] + o["y1"]) / 2 - y) < 1.5 * w["size"] for o in turned)


# ---------------------------------------------------------------- abzaslar

def _runs(words):
    """Bir xil ko'rinishdagi ketma-ket so'zlar: [(uslub, matn)]"""
    runs = []
    for n, w in enumerate(words):
        if not w["t"]:
            continue
        key = (font_name(w.get("fontName", ""), w.get("family", "sans")), round(w["size"] * 2) / 2,
               bool(w.get("bold")), bool(w.get("italic")), w.get("color", "#000000"), bool(w.get("under")))
        space = " " if runs and not w.get("glued") else ""
        if runs and runs[-1][0] == key:
            runs[-1][1] += space + w["t"]
        else:
            if space:
                runs[-1][1] += space
            runs.append([key, w["t"]])
    return runs


def _line(words):
    words = sorted(words, key=lambda w: w["x0"])
    shown = [w for w in words if w["t"]] or words
    size = median([w["size"] for w in shown])
    return {"words": words, "x0": words[0]["x0"], "x1": max(w["x1"] for w in words), "size": size,
            "base": median([w["base"] for w in shown]), "bold": sum(bool(w.get("bold")) for w in shown) * 2 > len(shown)}


def paragraphs(lines, left, right):
    """Ketma-ket satrlarni abzaslarga yig'adi. left, right - ustun chegaralari."""
    groups = []
    for line in lines:
        g = groups[-1] if groups else None
        if g:
            last, size = g[-1], g[0]["size"]
            step = line["base"] - last["base"]
            pitch = g[1]["base"] - g[0]["base"] if len(g) > 1 else step
            first = line["words"][0]
            room = right - last["x1"]
            start = g[1]["x0"] if len(g) > 1 else min(line["x0"], last["x0"])
            centered = last["x0"] - left > 2 * size and abs((last["x0"] + last["x1"]) / 2 - (line["x0"] + line["x1"]) / 2) < size
            if (.85 * size < step < 2.3 * size and abs(step - pitch) < .2 * size and abs(line["size"] / size - 1) < .13
                    and line["bold"] == last["bold"] and room < first["x1"] - first["x0"] + .6 * size
                    and abs(line["x0"] - start) < .8 * size and -3 * size < last["x0"] - line["x0"] < 6 * size
                    and not (centered and last["x0"] - line["x0"] > size) and not centered):
                g.append(line)
                continue
        groups.append([line])
    out = [_paragraph(g, left, right) for g in groups]
    # bir o'q atrofida turgan qisqa satrlar: o'sha o'qqa nisbatan markazlanadi
    n = 0
    while n < len(groups):
        k = n + 1
        axis = lambda g: (g[0]["x0"] + g[0]["x1"]) / 2
        while (k < len(groups) and len(groups[n]) == len(groups[k]) == 1 and abs(axis(groups[k]) - axis(groups[n])) < 1.5 + .1 * groups[n][0]["size"]
               and groups[k][0]["base"] - groups[k - 1][0]["base"] < 2.6 * groups[k][0]["size"]):
            k += 1
        xs = [g[0]["x0"] for g in groups[n:k]]
        if k - n > 1 and max(xs) - min(xs) > 3:
            shift = 2 * (median([axis(g) for g in groups[n:k]]) - (left + right) / 2)
            for p in out[n:k]:
                p.update(jc="center", left=max(shift, 0), right=max(-shift, 0), first=0)
        n = k
    return out


def _paragraph(g, left, right):
    size = max(l["size"] for l in g)
    x0 = min(l["x0"] for l in g[1:] or g)
    x1 = max(l["x1"] for l in g)
    step = (g[-1]["base"] - g[0]["base"]) / (len(g) - 1) if len(g) > 1 else 1.17 * size
    p = {"kind": "p", "size": size, "step": step, "top": g[0]["base"] - ROUND * step, "count": len(g),
         "bottom": g[-1]["base"] + (1 - ROUND) * step, "jc": "left", "left": x0 - left, "right": 0, "first": g[0]["x0"] - x0, "tabs": []}
    words = []
    for l in g:
        row = [dict(w) for w in l["words"]]
        if words and row and re.search(r"\w-$", words[-1]["t"]) and len(words[-1]["t"]) > 2 and row[0]["t"][:1].islower():
            words[-1]["t"] = words[-1]["t"][:-1]
            row[0]["glued"] = True
        words += row
    p["runs"] = _runs(words)
    wide = right - left
    if len(g) > 1:
        if all(abs(l["x1"] - x1) < 2.5 for l in g[:-1]):
            p["jc"], p["right"] = "both", right - x1
        else:
            p["right"] = max(min(right - x1 - size * .5, 0), -12)
        return p
    l, gap0, gap1 = g[0], g[0]["x0"] - left, right - g[0]["x1"]
    if gap0 > 4 and abs(gap0 - gap1) < .03 * wide + 4:
        p.update(jc="center", left=0)
    elif gap1 < 4 and gap0 > .25 * wide:
        p.update(jc="right", left=0, right=gap1)
    else:
        # bitta satr Word'da ikkiga bo'linib ketmasligi uchun o'ngdan zaxira
        p["right"] = min(gap1 - (l["x1"] - l["x0"]) * .05 - 6, 0)
    return p


def _tabbed(segs, left):
    lines = [_line(s) for s in segs]
    size = max(l["size"] for l in lines)
    step = 1.17 * size
    base = median([l["base"] for l in lines])
    runs = []
    for n, l in enumerate(lines):
        if n:
            runs.append([None, "\t"])
        runs += _runs(l["words"])
    return {"kind": "p", "size": size, "step": step, "top": base - ROUND * step, "bottom": base + (1 - ROUND) * step, "count": 1,
            "jc": "left", "left": lines[0]["x0"] - left, "right": -20, "first": 0, "runs": runs,
            "tabs": [l["x0"] - left for l in lines[1:]]}


# ---------------------------------------------------------------- sahifani qismlarga ajratish

def _gutters(words, least):
    spans = sorted((w["x0"], w["x1"]) for w in words)
    out, edge = [], spans[0][1]
    for a, b in spans[1:]:
        if a - edge >= least:
            out.append((edge, a))
        edge = max(edge, b)
    return out


def _common(a, b, least):
    return [(max(x0, u0), min(x1, u1)) for x0, x1 in a for u0, u1 in b if min(x1, u1) - max(x0, u0) >= least]


def region(words, left, right, depth=0):
    """So'zlardan ketma-ket qismlar: abzas, tabli satr, ustunlar yoki chiziqsiz jadval."""
    lines = _lines([w for w in words])
    if not lines:
        return []
    strips = []
    for l in sorted(lines, key=lambda l: l["y0"]):
        l["a"], l["b"] = l["mid"] - .3 * l["high"], l["mid"] + .3 * l["high"]
        if strips and l["a"] < strips[-1]["b"] and depth < 3:
            s = strips[-1]
            s["lines"].append(l)
            s["b"] = max(s["b"], l["b"])
        else:
            strips.append({"lines": [l], "a": l["a"], "b": l["b"]})
    for n, s in enumerate(strips):
        s["words"] = [w for l in s["lines"] for w in l["words"]]
        s["high"] = median([l["high"] for l in s["lines"]])
        l = s["lines"][0]
        s["segs"] = l["segs"] if len(s["lines"]) == 1 else None
        if s["segs"] and len(s["segs"]) > 1:    # ikki chetga tekislangan oddiy satr
            x0, x1 = l["words"][0]["x0"], l["words"][-1]["x1"]
            gap = max(b[0]["x0"] - a[-1]["x1"] for a, b in zip(s["segs"], s["segs"][1:]))
            near = [q["lines"][0] for q in strips[max(n - 1, 0):n + 2] if q is not s and len(q["lines"]) == 1 and len(q["lines"][0]["segs"]) == 1]
            if x1 > right - 4 and gap < 2.5 * s["high"] and any(q["words"][-1]["x1"] - q["words"][0]["x0"] > .7 * (x1 - x0) for q in near):
                s["segs"] = [l["words"]]

    out, plain = [], []

    def flush():
        if plain:
            out.extend(paragraphs([_line(w) for w in plain], left, right))
            plain.clear()

    i = 0
    while i < len(strips):
        s = strips[i]
        if s["segs"] and len(s["segs"]) == 1:
            plain.append(s["words"])
            i += 1
            continue
        flush()
        least = max(.8 * s["high"], 7)
        cuts, j = _gutters(s["words"], least), i + 1
        while cuts and j < len(strips) and strips[j]["a"] - strips[j - 1]["b"] < 1.9 * s["high"]:
            lone = strips[j]["segs"] and len(strips[j]["segs"]) == 1
            mine = (_gutters(strips[j]["words"], least) if not lone else [])
            x0, x1 = min(w["x0"] for w in strips[j]["words"]), max(w["x1"] for w in strips[j]["words"])
            mine += [(-1e4, x0), (x1, 1e4)]
            both = _common(cuts, mine, least)
            if not both or len(both) < len(cuts) and not lone:
                break
            cuts, j = both, j + 1
        band = strips[i:j]
        multi = [q for q in band if not (q["segs"] and len(q["segs"]) == 1)]
        if all(q["segs"] for q in band):        # oxiridagi yakka satrlar oddiy matn
            while len(band) > 1 and len(band[-1]["segs"]) == 1:
                band.pop()
        i += len(band)
        if not cuts or (len(band) <= 2 and all(q["segs"] for q in band)):
            for q in band:
                out.append(_tabbed(q["segs"] or [l["words"] for l in q["lines"]], left))
            continue
        walls = [left] + [(a + b) / 2 for a, b in cuts] + [max(right, max(w["x1"] for q in band for w in q["words"]))]
        cols = lambda ws: [[w for w in ws if a <= (w["x0"] + w["x1"]) / 2 < b] for a, b in zip([-1e4] + walls[1:-1], walls[1:-1] + [1e4])]
        everything = cols([w for q in band for w in q["words"]])
        prose = all(len(c) > 12 and median([l["words"][-1]["x1"] - l["words"][0]["x0"] for l in _lines(c)])
                    > .75 * (max(w["x1"] for w in c) - min(w["x0"] for w in c)) and len(c) / len(_lines(c)) > 3 for c in everything)
        if all(q["segs"] for q in band) and len(band) > 2 and len(multi) >= .6 * len(band) and not prose:
            ys = [band[0]["a"] - .4 * band[0]["high"]] + [(p["b"] + q["a"]) / 2 for p, q in zip(band, band[1:])] + [band[-1]["b"] + .4 * band[-1]["high"]]
            spans = [{"r": r, "c": c, "rs": 1, "cs": 1, "words": ws} for r, q in enumerate(band) for c, ws in enumerate(cols(q["words"]))]
            out.append({"kind": "t", "xs": walls, "ys": ys, "spans": spans, "top": ys[0], "bottom": ys[-1], "line": None})
        else:
            inner = [region(c, a if n else left, b, depth + 1) for n, (c, a, b) in enumerate(zip(everything, walls, walls[1:]))]
            tops = [p["top"] for c in inner for p in c]
            bottoms = [p["bottom"] for c in inner for p in c]
            out.append({"kind": "c", "xs": walls, "cells": inner, "top": min(tops), "bottom": max(bottoms)})
    flush()
    return out


# ---------------------------------------------------------------- rasmlar

def _blobs(mask, zoom, least, step=3):
    """Siyohli joylar guruhlari: [(x0, y0, x1, y1)] piksellarda."""
    n = max(int(step * zoom), 2)
    h, w = mask.shape
    coarse = np.add.reduceat(np.add.reduceat(mask.astype(np.int32), np.arange(0, h, n), 0), np.arange(0, w, n), 1) > max(n * n * .04, 1)
    left = {(int(r), int(c)) for r, c in zip(*np.nonzero(coarse))}
    boxes = []
    while left:
        todo = [left.pop()]
        r0 = r1 = todo[0][0]
        c0 = c1 = todo[0][1]
        while todo:
            r, c = todo.pop()
            r0, r1, c0, c1 = min(r0, r), max(r1, r), min(c0, c), max(c1, c)
            for a in (r - 1, r, r + 1):
                for b in (c - 1, c, c + 1):
                    if (a, b) in left:
                        left.remove((a, b))
                        todo.append((a, b))
        boxes.append([c0 * n, r0 * n, min((c1 + 1) * n, w), min((r1 + 1) * n, h)])
    merged = True
    while merged:       # ustma-ust tushganlari bitta rasm bo'ladi
        merged, out = False, []
        for b in boxes:
            for o in out:
                if b[0] <= o[2] and b[2] >= o[0] and b[1] <= o[3] and b[3] >= o[1]:
                    o[:] = [min(o[0], b[0]), min(o[1], b[1]), max(o[2], b[2]), max(o[3], b[3])]
                    merged = True
                    break
            else:
                out.append(b)
        boxes = out
    tight = []
    for x0, y0, x1, y1 in boxes:
        part = mask[y0:y1, x0:x1]
        ys, xs = np.flatnonzero(part.any(1)), np.flatnonzero(part.any(0))
        if len(ys) and max(xs[-1] - xs[0], ys[-1] - ys[0]) >= least * zoom:
            tight.append((x0 + int(xs[0]), y0 + int(ys[0]), x0 + int(xs[-1]) + 1, y0 + int(ys[-1]) + 1))
    return tight


def _encode(img):
    png = io.BytesIO()
    few = img.convert("RGB").getcolors(200)
    (img.convert("P", palette=Image.Palette.ADAPTIVE, colors=len(few)) if few else img).save(png, "PNG", optimize=True)
    if png.tell() > 60000:
        jpg = io.BytesIO()
        img.convert("RGB").save(jpg, "JPEG", quality=88)
        if jpg.tell() < .7 * png.tell():
            return "jpeg", jpg.getvalue()
    return "png", png.getvalue()


def _picture(pixels, box, zoom):
    x0, y0, x1, y1 = box
    kind, data = _encode(Image.fromarray(pixels[y0:y1, x0:x1]))
    return {"kind": kind, "data": data, "x": x0 / zoom, "y": y0 / zoom, "w": (x1 - x0) / zoom, "h": (y1 - y0) / zoom}


def _ruled(block, pixels, zoom, scan):
    """Jadval kataklarining foni va ichidagi rasmlari; o'qib bo'lingan joy oq qilinadi."""
    xs, ys = block["xs"], block["ys"]
    table = {"kind": "t", "xs": xs, "ys": ys, "spans": block["spans"], "top": ys[0], "bottom": ys[-1], "line": "#000000"}
    pictures, pad = [], 3 if scan else 2
    px = lambda v: max(int(round(v * zoom)), 0)
    if not scan:
        shades, solid = [], []
        for y in ys:
            strip = pixels[px(y - 1.5):px(y + 1.5) + 1, px(xs[0]):px(xs[-1])]
            if strip.size:
                row = strip[strip.sum(axis=2).mean(axis=1).argmin()]
                row = row[row.sum(axis=1) <= np.percentile(row.sum(axis=1), 50)]
                shades.append(np.median(row, axis=0))
                whole = strip[strip.sum(axis=2).mean(axis=1).argmin()].astype(np.int16)
                solid.append((np.abs(whole - shades[-1]).max(axis=1) < 70).mean())
        if shades:
            c = np.median(shades, axis=0)
            table["style"] = "dashed" if median(solid) < .82 else "single"
            table["line"] = "#%02x%02x%02x" % tuple(int(v) for v in c) if c.min() < 235 else None
    for s in block["spans"]:
        box = px(xs[s["c"]] + pad), px(ys[s["r"]] + pad), px(xs[s["c"] + s["cs"]] - pad), px(ys[s["r"] + s["rs"]] - pad)
        area = pixels[box[1]:box[3], box[0]:box[2]]
        if area.shape[0] < 3 or area.shape[1] < 3:
            continue
        flat = area.reshape(-1, 3)
        code = (flat[:, 0] >> 3).astype(np.int32) << 10 | (flat[:, 1] >> 3).astype(np.int32) << 5 | flat[:, 2] >> 3
        back = np.median(flat[code == np.bincount(code).argmax()], axis=0)
        mask = np.abs(area.astype(np.int16) - back).max(axis=2) > (90 if scan else 28)
        found = _blobs(mask, zoom, 9 if scan else 4) if mask.any() else []
        plain = back.min() >= (225 if scan else 250)
        if found:
            if plain:
                for b in found:
                    pictures.append(_picture(area, b, zoom))
                    pictures[-1]["x"] += box[0] / zoom
                    pictures[-1]["y"] += box[1] / zoom
            else:
                grown = [px(xs[s["c"]] + .4), px(ys[s["r"]] + .4), px(xs[s["c"] + s["cs"]] - .4), px(ys[s["r"] + s["rs"]] - .4)]
                pictures.append(_picture(pixels, grown, zoom))
        elif not plain:
            s["fill"] = "#%02x%02x%02x" % tuple(int(v) for v in back)
    pixels[px(ys[0] - 3):px(ys[-1] + 3), px(xs[0] - 3):px(xs[-1] + 3)] = 255
    return table, pictures


def _underlines(boxes, words, zoom):
    """So'z tagidagi chiziq alohida rasm emas, tagiga chizilgan yozuv bo'ladi."""
    rest = []
    for b in boxes:
        x0, y0, x1, y1 = (v / zoom for v in b)
        own = [w for w in words if y1 - y0 < 2.2 and -1 < y0 - w["base"] < .3 * w["size"] and (w["x0"] + w["x1"]) / 2 > x0 and (w["x0"] + w["x1"]) / 2 < x1]
        if own and abs(min(w["x0"] for w in own) - x0) < 4 and abs(max(w["x1"] for w in own) - x1) < 4:
            for w in own:
                w["under"] = True
        else:
            rest.append(b)
    return rest


# ---------------------------------------------------------------- sahifa

def page(entry, pixels, zoom, edits=()):
    """entry: {w, h, scan, blocks, rest}; pixels - matnsiz (skanerda matni bilan) sahifa rasmi."""
    blocks, rest = copy.deepcopy((entry["blocks"], entry["rest"]))
    scan, W, H = entry["scan"], entry["w"], entry["h"]
    words = [w for b in blocks for s in b["spans"] for w in s["words"]] + rest
    if scan:
        guess_style(words, np.asarray(Image.fromarray(pixels).convert("L")), zoom)
        for line in _lines([w for w in rest if w.get("angle", 0) == 0]):
            for seg in line["segs"]:       # qo'lyozma: harf emas, rasm bo'lib o'tadi
                if sum(w.get("c", 99) * len(w["t"]) for w in seg) / sum(len(w["t"]) for w in seg) < 45:
                    for w in seg:
                        w["lost"] = True
    by_id = {w["id"]: w for w in words}
    for e in edits:
        own = [by_id[i] for i in e["w"] if i in by_id]
        if own:
            own[0].update(t=" ".join(e["t"].split()), x1=max(w["x1"] for w in own if abs(w["y0"] - own[0]["y0"]) < own[0]["size"]), lost=False)
            for w in own[1:]:
                w.update(t="", lost=False)
    rest = [w for w in rest if not w.get("lost")]
    pixels = np.array(pixels)
    if scan:
        for w in words:
            if not w.get("lost"):
                x0, y0, x1, y1 = (w["x0"] - 1.2) * zoom, (w["y0"] - 1.2) * zoom, (w["x1"] + 1.2) * zoom, (w["y1"] + 1.2) * zoom
                pixels[max(int(y0), 0):int(y1) + 1, max(int(x0), 0):int(x1) + 1] = 255
    parts, pictures = [], []
    for b in blocks:
        table, found = _ruled(b, pixels, zoom, scan)
        parts.append(table)
        pictures += found
    mask = pixels.min(axis=2) < (170 if scan else 232)
    found = _blobs(mask, zoom, 13 if scan else 3)
    if scan:    # skaner chetidagi dog' va chiziqlar
        edge = 6 * zoom
        found = [b for b in found if not (min(b[2] - b[0], b[3] - b[1]) < 14 * zoom and (
            b[0] < edge or b[1] < edge or b[2] > mask.shape[1] - edge or b[3] > mask.shape[0] - edge))
            and mask[b[1]:b[3], b[0]:b[2]].sum() > 12 * zoom ** 2]
    found = _underlines(found, rest, zoom)
    pictures = [_picture(pixels, b, zoom) for b in found] + pictures

    edges = [(w["x0"], w["x1"]) for w in rest] + [(b["xs"][0], b["xs"][-1]) for b in blocks]
    left = min((e[0] for e in edges), default=40)
    right = max((e[1] for e in edges), default=W - 40)
    # jadvallar orasidagi matn alohida-alohida joylashtiriladi
    stops = sorted((b["ys"][0], b["ys"][-1]) for b in blocks)
    mid = lambda w: (w["y0"] + w["y1"]) / 2
    for n in range(len(stops) + 1):
        a, b = stops[n - 1][0] if n else -1e4, stops[n][0] if n < len(stops) else 1e4
        own = [w for w in rest if a <= mid(w) < b]
        if own:
            parts += region(own, left, right)
    parts.sort(key=lambda p: p["top"])
    return {"w": W, "h": H, "left": left, "right": right, "parts": parts, "pictures": pictures}


def whole(image, w, h):
    """Sahifa rasm bo'lib tushadi."""
    kind, data = _encode(image)
    return {"w": w, "h": h, "left": 20, "right": w - 20, "parts": [],
            "pictures": [{"kind": kind, "data": data, "x": 0, "y": 0, "w": w, "h": h}]}


# ---------------------------------------------------------------- yozish

tw = lambda v: int(round(v * 20))        # nuqta -> Word birligi (twip)
emu = lambda v: max(int(round(v * 12700)), 1)
BAD = re.compile("[\x00-\x08\x0b\x0c\x0e-\x1f\ud800-\udfff\ufffe\uffff]")


def _text(s):
    return escape(BAD.sub("", re.sub("[\uf0b7\uf0a7\uf02d]", "•", s)))


def _run(style, text):
    if style is None:
        return "<w:r><w:tab/></w:r>"
    font, size, bold, italic, color, under = style
    font = escape(font, {'"': "&quot;"})
    return (f'<w:r><w:rPr><w:rFonts w:ascii="{font}" w:hAnsi="{font}" w:eastAsia="{font}" w:cs="{font}"/>'
            + ("<w:b/><w:bCs/>" if bold else "") + ("<w:i/><w:iCs/>" if italic else "")
            + (f'<w:color w:val="{color[1:].upper()}"/>' if color != "#000000" else "")
            + f'<w:sz w:val="{round(size * 2)}"/><w:szCs w:val="{round(size * 2)}"/>' + ('<w:u w:val="single"/>' if under else "")
            + f'</w:rPr><w:t xml:space="preserve">{_text(text)}</w:t></w:r>')


def _filler(height, inner=""):
    """Aniq balandlikdagi bo'sh abzas."""
    return (f'<w:p><w:pPr><w:spacing w:before="0" w:after="0" w:line="{max(tw(height), 20)}" w:lineRule="exact"/>'
            f'<w:rPr><w:sz w:val="2"/><w:szCs w:val="2"/></w:rPr></w:pPr>{inner}</w:p>')


def _para(p, before):
    ind = f'<w:ind w:left="{tw(p["left"])}" w:right="{tw(p["right"])}"'
    if abs(p["first"]) > 1:
        ind += f' w:firstLine="{tw(p["first"])}"' if p["first"] > 0 else f' w:hanging="{tw(-p["first"])}"'
    tabs = "".join(f'<w:tab w:val="left" w:pos="{max(tw(t), 1)}"/>' for t in p["tabs"])
    return ("<w:p><w:pPr>" + (f"<w:tabs>{tabs}</w:tabs>" if tabs else "")
            + f'<w:spacing w:before="{max(tw(before), 0)}" w:after="0" w:line="{max(tw(p["step"]), 20)}" w:lineRule="exact"/>{ind}/>'
            + (f'<w:jc w:val="{p["jc"]}"/>' if p["jc"] != "left" else "") + "</w:pPr>" + "".join(_run(*r) for r in p["runs"]) + "</w:p>")


def _flow(parts, top, left):
    """Qismlarni ketma-ket yozadi; top - boshlanish balandligi."""
    out, y = [], top
    for p in parts:
        gap = p["top"] - y
        if p["kind"] == "p":
            out.append(_para(p, gap))
            y = max(y, p["top"]) + (p["bottom"] - p["top"])
            continue
        if gap > 1 or not out or out[-1].endswith("</w:tbl>"):
            out.append(_filler(max(gap, 1)))
            y += max(gap, 1)
        out.append(_columns(p, left) if p["kind"] == "c" else _table(p, left))
        y = max(y, p["top"]) + (p["bottom"] - p["top"])
    if not out or out[-1].endswith("</w:tbl>"):
        out.append(_filler(1))
    return "".join(out)


def _table_head(xs, left, line, style="single"):
    sides = ("top", "left", "bottom", "right", "insideH", "insideV")
    border = "".join(f'<w:{s} w:val="{style}" w:sz="4" w:space="0" w:color="{line[1:].upper()}"/>' for s in sides) if line else \
        "".join(f'<w:{s} w:val="nil"/>' for s in sides)
    return (f'<w:tbl><w:tblPr><w:tblW w:w="{tw(xs[-1] - xs[0])}" w:type="dxa"/><w:tblInd w:w="{tw(xs[0] - left)}" w:type="dxa"/>'
            f'<w:tblBorders>{border}</w:tblBorders><w:tblLayout w:type="fixed"/><w:tblCellMar><w:left w:w="0" w:type="dxa"/>'
            '<w:right w:w="0" w:type="dxa"/></w:tblCellMar></w:tblPr><w:tblGrid>'
            + "".join(f'<w:gridCol w:w="{tw(b - a)}"/>' for a, b in zip(xs, xs[1:])) + "</w:tblGrid>")


def _row(height):
    return f'<w:tr><w:trPr><w:cantSplit/><w:trHeight w:val="{max(tw(height), 20)}" w:hRule="atLeast"/></w:trPr>'


def _columns(p, left):
    xs = p["xs"]
    cells = "".join(f'<w:tc><w:tcPr><w:tcW w:w="{tw(b - a)}" w:type="dxa"/></w:tcPr>{_flow(c, p["top"], a)}</w:tc>'
                    for c, a, b in zip(p["cells"], xs, xs[1:]))
    return _table_head(xs, left, None) + _row(p["bottom"] - p["top"]) + cells + "</w:tr></w:tbl>"


def _table(t, left):
    xs, ys = t["xs"], t["ys"]
    start = {(s["r"], s["c"]): s for s in t["spans"]}
    under = {(s["r"] + i, s["c"]): s for s in t["spans"] for i in range(1, s["rs"])}
    out = [_table_head(xs, left, t["line"], t.get("style", "single"))]
    for r in range(len(ys) - 1):
        out.append(_row(ys[r + 1] - ys[r] - (.5 if t["line"] else 0)))    # chiziqning o'zi ham joy oladi
        c = 0
        while c < len(xs) - 1:
            s, more = start.get((r, c)), under.get((r, c))
            s = s or more or {"r": r, "c": c, "rs": 1, "cs": 1, "words": []}
            box = xs[c], ys[s["r"]], xs[c + s["cs"]], ys[s["r"] + s["rs"]]
            body, align, turn = ("", "top", "") if more else _cell(s["words"], *box)
            out.append(f'<w:tc><w:tcPr><w:tcW w:w="{tw(box[2] - box[0])}" w:type="dxa"/>'
                       + (f'<w:gridSpan w:val="{s["cs"]}"/>' if s["cs"] > 1 else "")
                       + ('<w:vMerge/>' if more else '<w:vMerge w:val="restart"/>' if s["rs"] > 1 else "")
                       + (f'<w:shd w:val="clear" w:color="auto" w:fill="{s["fill"][1:].upper()}"/>' if s.get("fill") else "")
                       + (f'<w:textDirection w:val="{turn}"/>' if turn else "")
                       + (f'<w:vAlign w:val="{align}"/>' if align != "top" else "") + f"</w:tcPr>{body or _filler(1)}</w:tc>")
            c += s["cs"]
        out.append("</w:tr>")
    return "".join(out) + "</w:tbl>"


def _cell(words, x0, y0, x1, y1):
    """(ichi, vertikal joylashuv, yozuv yo'nalishi)"""
    words = [w for w in words if w["t"]]
    if not words:
        return "", "top", ""
    turned = [w for w in words if w.get("angle") in (90, 270)]
    if len(turned) * 2 > len(words):
        up = sum(w["angle"] == 270 for w in turned) * 2 > len(turned)
        flat = [{**w, "x0": -w["y1"], "x1": -w["y0"], "y0": w["x0"], "y1": w["x1"]} if up else
                {**w, "x0": w["y0"], "x1": w["y1"], "y0": -w["x1"], "y1": -w["x0"]} for w in words]
        for w in flat:
            w["base"] = w["y1"] - .2 * w["size"]
        body, align, _ = _cell([{**w, "angle": 0} for w in flat], *((-y1, x0, -y0, x1) if up else (y0, -x1, y1, -x0)))
        return body, align, "btLr" if up else "tbRl"
    lines = [_line(l["words"]) for l in _lines(words)]
    size = lines[0]["size"]
    top, bottom = lines[0]["base"] - ROUND * 1.17 * size, lines[-1]["base"] + .2 * 1.17 * size
    above, below = max(top - y0, 0), max(y1 - bottom, 0)
    left, right = min(l["x0"] for l in lines), max(l["x1"] for l in lines)
    gap0, gap1 = left - x0, x1 - right
    # katakdagi hamma satr bir xil tekislanadi
    mids = [(l["x0"] + l["x1"]) / 2 - (x0 + x1) / 2 for l in lines]
    jc = "center" if max(map(abs, mids)) < .06 * (x1 - x0) + 1.5 and gap0 > 3 else "right" if gap1 < min(8, .5 * gap0) else "left"
    if jc == "center" and len(lines) > 1 and max(l["x0"] for l in lines) - left < 1.5:
        jc = "left"
    parts = paragraphs(lines, x0, max(right, x1 - max(gap0, 1))) if jc == "left" else [_paragraph([l], x0, x1) for l in lines]
    for p in parts:
        p["right"] = max(gap1, 0) if jc == "right" else 0
        if jc != "left":
            p.update(jc=jc, left=0, first=0)
        elif p["jc"] != "both":
            p["jc"], p["left"] = "left", max(min(p["left"] if p["count"] > 1 else gap0, .5 * (x1 - x0)), 0)
        if jc == "left" and p["count"] == 1:
            p["left"] = max(p["left"], 0)
    align = "center" if abs(above - below) < .3 * (above + below) + 1.5 else "bottom" if below < above else "top"
    out, y = [], parts[0]["top"]
    for n, p in enumerate(parts):
        out.append(_para(p, above if not n and align == "top" else p["top"] - y if n else 0))
        y = p["bottom"]
    if align == "bottom" and below > 1:
        out.append(_filler(below))
    return "".join(out), align, ""


def _anchor(pic, n):
    ext = f'cx="{emu(pic["w"])}" cy="{emu(pic["h"])}"'
    return (f'<w:r><w:drawing><wp:anchor distT="0" distB="0" distL="0" distR="0" simplePos="0" relativeHeight="{n}" behindDoc="1" '
            'locked="0" layoutInCell="1" allowOverlap="1"><wp:simplePos x="0" y="0"/>'
            f'<wp:positionH relativeFrom="page"><wp:posOffset>{int(pic["x"] * 12700)}</wp:posOffset></wp:positionH>'
            f'<wp:positionV relativeFrom="page"><wp:posOffset>{int(pic["y"] * 12700)}</wp:posOffset></wp:positionV>'
            f'<wp:extent {ext}/><wp:effectExtent l="0" t="0" r="0" b="0"/><wp:wrapNone/><wp:docPr id="{n}" name="Rasm {n}"/>'
            '<wp:cNvGraphicFramePr/><a:graphic><a:graphicData uri="http://schemas.openxmlformats.org/drawingml/2006/picture">'
            f'<pic:pic><pic:nvPicPr><pic:cNvPr id="{n}" name="Rasm {n}"/><pic:cNvPicPr/></pic:nvPicPr><pic:blipFill><a:blip r:embed="rIm{n}"/>'
            f'<a:stretch><a:fillRect/></a:stretch></pic:blipFill><pic:spPr><a:xfrm><a:off x="0" y="0"/><a:ext {ext}/></a:xfrm>'
            '<a:prstGeom prst="rect"><a:avLst/></a:prstGeom></pic:spPr></pic:pic></a:graphicData></a:graphic></wp:anchor></w:drawing></w:r>')


NS = ('xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main" '
      'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships" '
      'xmlns:wp="http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing" '
      'xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main" '
      'xmlns:pic="http://schemas.openxmlformats.org/drawingml/2006/picture"')
HEAD = '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
REL = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
PKG = "http://schemas.openxmlformats.org/package/2006"
CT = "application/vnd.openxmlformats-officedocument.wordprocessingml"


def write(pages):
    body, files, rels, n = [], [], [], 0
    for k, p in enumerate(pages):
        anchors = []
        for pic in p["pictures"]:
            n += 1
            files.append((f"word/media/rasm{n}.{pic['kind']}", pic["data"]))
            rels.append(f'<Relationship Id="rIm{n}" Type="{REL}/image" Target="media/rasm{n}.{pic["kind"]}"/>')
            anchors.append(_anchor(pic, n))
        parts = p["parts"]
        top = max(min((q["top"] for q in parts), default=20) - 1, 0)
        last = max((q["bottom"] for q in parts), default=20)
        # rasmlar sahifadagi birinchi (bir nuqtali) abzasga bog'lanadi
        body.append(_filler(1, "".join(anchors)))
        if parts:
            body.append(_flow(parts, top + 1, p["left"]))
        W, H = min(p["w"], 1584), min(p["h"], 1584)
        bottom = max(min(H - last - 10, 30), 0)
        sect = (f'<w:sectPr><w:type w:val="nextPage"/><w:pgSz w:w="{tw(W)}" w:h="{tw(H)}"' + (' w:orient="landscape"' if W > H else "")
                + f'/><w:pgMar w:top="{tw(top)}" w:right="{max(tw(W - p["right"]), 0)}" w:bottom="{tw(bottom)}" w:left="{max(tw(p["left"]), 0)}" '
                'w:header="0" w:footer="0" w:gutter="0"/></w:sectPr>')
        if k + 1 < len(pages):
            body.append('<w:p><w:pPr><w:spacing w:before="0" w:after="0" w:line="20" w:lineRule="exact"/><w:rPr><w:sz w:val="2"/></w:rPr>'
                        + sect + "</w:pPr></w:p>")
        else:
            body.append(sect)
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("[Content_Types].xml", HEAD + f'<Types xmlns="{PKG}/content-types"><Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
                   '<Default Extension="xml" ContentType="application/xml"/><Default Extension="png" ContentType="image/png"/><Default Extension="jpeg" ContentType="image/jpeg"/>'
                   f'<Override PartName="/word/document.xml" ContentType="{CT}.document.main+xml"/><Override PartName="/word/styles.xml" ContentType="{CT}.styles+xml"/>'
                   f'<Override PartName="/word/settings.xml" ContentType="{CT}.settings+xml"/></Types>')
        z.writestr("_rels/.rels", HEAD + f'<Relationships xmlns="{PKG}/relationships"><Relationship Id="rId1" Type="{REL}/officeDocument" Target="word/document.xml"/></Relationships>')
        z.writestr("word/_rels/document.xml.rels", HEAD + f'<Relationships xmlns="{PKG}/relationships"><Relationship Id="rId1" Type="{REL}/styles" Target="styles.xml"/>'
                   f'<Relationship Id="rId2" Type="{REL}/settings" Target="settings.xml"/>' + "".join(rels) + "</Relationships>")
        z.writestr("word/styles.xml", HEAD + f'<w:styles {NS}><w:docDefaults><w:rPrDefault><w:rPr><w:rFonts w:ascii="Times New Roman" w:hAnsi="Times New Roman" w:eastAsia="Times New Roman" w:cs="Times New Roman"/>'
                   '<w:sz w:val="22"/><w:szCs w:val="22"/></w:rPr></w:rPrDefault><w:pPrDefault/></w:docDefaults><w:style w:type="paragraph" w:default="1" w:styleId="Normal"><w:name w:val="Normal"/></w:style></w:styles>')
        z.writestr("word/settings.xml", HEAD + f'<w:settings {NS}><w:compat><w:compatSetting w:name="compatibilityMode" w:uri="http://schemas.microsoft.com/office/word" w:val="15"/></w:compat></w:settings>')
        z.writestr("word/document.xml", HEAD + f"<w:document {NS}><w:body>{''.join(body)}</w:body></w:document>")
        for name, data in files:
            z.writestr(name, data)
    return out.getvalue()
