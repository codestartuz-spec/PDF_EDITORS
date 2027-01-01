"""Sahifadagi jadvallarni topish.

Ikki belgi ishlatiladi: chizilgan chiziqlar (sahifa rasmidan) va ustunlar orasidagi bo'sh joy.
Chiziqlar rasmdan olingani uchun oddiy va skaner qilingan PDF bir xil yo'l bilan ishlanadi.
Hamma o'lchamlar nuqtalarda (1/72 dyuym), (0,0) chap yuqorida.
"""
from statistics import median

import numpy as np

TOL = 3.5  # chiziqlar shu masofada bo'lsa, tutashgan hisoblanadi


def ruled(words, gray, zoom, scan=False):
    """Chizilgan jadvallar va ularga kirmagan so'zlar."""
    pixels = np.array(gray, np.uint8)
    if not scan:
        _wipe(pixels, words, zoom)
    # skanerda och kulrang fon shovqinli bo'ladi, shuning uchun faqat aniq chiziqlar olinadi
    levels = (150, 190) if scan else (120, 225)
    hs = rules(pixels, zoom, levels)
    vs = rules(pixels.T, zoom, levels)
    blocks, rest = [], list(words)
    for grid in grids(hs, vs, scan):
        block, rest = fill(grid, rest)
        if block:
            blocks.append(block)
    return blocks, rest


def extract(words, gray, zoom, scan=False):
    return simple(*ruled(words, gray, zoom, scan))


def simple(blocks, rest):
    """Ekranda ko'rsatiladigan va Excel'ga yoziladigan ko'rinish."""
    blocks = blocks + loose(rest, blocks)
    blocks.sort(key=lambda b: (b["y"], b["x"]))
    return [{"kind": b["kind"], "rows": b["rows"]} for b in blocks]


# ---------------------------------------------------------------- chiziqlar

def _wipe(pixels, words, zoom):
    """Harflar chiziq deb olinmasligi uchun so'zlar o'rni atrofidagi fon bilan bo'yaladi."""
    h, w = pixels.shape
    for v in words:
        x0, y0 = max(int(v["x0"] * zoom) - 1, 0), max(int(v["y0"] * zoom) - 1, 0)
        x1, y1 = min(int(v["x1"] * zoom) + 2, w), min(int(v["y1"] * zoom) + 2, h)
        if x1 - x0 > 2 and y1 - y0 > 2:
            box = pixels[y0:y1, x0:x1]
            box[:] = np.median(np.concatenate((box[0], box[-1], box[:, 0], box[:, -1])))


def _opening(mask, n):
    """Har bir qatorda uzunligi n dan kam bo'lmagan uzluksiz bo'laklarni qoldiradi."""
    h, w = mask.shape
    if w < n:
        return np.zeros_like(mask)
    total = np.zeros((h, w + 1), np.int32)
    np.cumsum(mask, axis=1, out=total[:, 1:])
    full = (total[:, n:] - total[:, :-n]) == n          # n uzunlikdagi bo'lak boshlari
    total2 = np.zeros((h, w + n), np.int32)
    np.cumsum(np.pad(full, ((0, 0), (n - 1, n - 1))), axis=1, out=total2[:, 1:full.shape[1] + 2 * n - 1])
    return (total2[:, n:] - total2[:, :-n])[:, :w] > 0


def rules(pixels, zoom, levels=(120, 225)):
    """Gorizontal chiziqlar: [(y, x0, x1)]. Vertikal uchun rasm ag'darib beriladi."""
    length, thick = max(int(14 * zoom), 8), max(int(5 * zoom), 4)
    found = np.zeros(pixels.shape, bool)
    for level in levels:
        mask = pixels < level
        # skanerdagi bir-ikki piksellik uzilishlarni yopish
        closed = mask.copy()
        closed[:, 1:-1] |= mask[:, :-2] & mask[:, 2:]
        if zoom > 1.9:
            closed[:, 2:-1] |= mask[:, :-3] & mask[:, 3:]
        if levels[1] > 200:
            # punktir chiziq: 3 nuqtagacha oraliqlar yopiladi (so'zlar allaqachon o'chirilgan)
            closed = ~_opening(~mask, int(3.2 * zoom) + 1)
        runs = _opening(closed, length)
        solid = _opening(runs.T, thick).T
        found |= _opening(runs & ~solid, length)
        # bo'yalgan kataklarning chetlari ham chegara hisoblanadi (ichidagi oq yozuv atrofi emas)
        edge = np.zeros_like(solid)
        edge[1:] |= solid[1:] & ~closed[:-1]
        edge[:-1] |= solid[:-1] & ~closed[1:]
        found |= _opening(edge, length)

    lines = []  # [y yig'indisi, soni, x0, x1, oxirgi qator]
    active = []
    for y in np.flatnonzero(found.any(axis=1)):
        row = np.diff(np.concatenate(([0], found[y].astype(np.int8), [0])))
        active = [s for s in active if y - s[4] <= 2]
        for x0, x1 in zip(np.flatnonzero(row == 1), np.flatnonzero(row == -1)):
            hit = next((s for s in active if x0 <= s[3] + 3 and x1 >= s[2] - 3), None)
            if hit:
                n = x1 - x0
                hit[0] += y * n
                hit[1] += n
                hit[2], hit[3], hit[4] = min(hit[2], x0), max(hit[3], x1), y
            else:
                s = [y * (x1 - x0), x1 - x0, x0, x1, y]
                active.append(s)
                lines.append(s)
    return [((s[0] / s[1] + .5) / zoom, s[2] / zoom, s[3] / zoom) for s in lines]


def _cluster(values):
    out = []
    for v in sorted(values):
        if out and v - out[-1][-1] <= TOL:
            out[-1].append(v)
        else:
            out.append([v])
    return [sum(c) / len(c) for c in out]


def _stops(lines):
    """Chiziqlar o'rni: yonma-yon turganlaridan eng uzuni hisobga olinadi."""
    out = []
    for s in sorted(lines):
        if out and s[0] - out[-1][-1][0] <= TOL:
            out[-1].append(s)
        else:
            out.append([s])
    return [max(c, key=lambda s: s[2] - s[1])[0] for c in out]


def grids(hs, vs, scan=True):
    """Kesishgan chiziqlar guruhlari -> {xs, ys, h, v}."""
    parent = list(range(len(hs) + len(vs)))

    def root(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    for i, (y, x0, x1) in enumerate(hs):
        for j, (x, y0, y1) in enumerate(vs):
            if x0 - TOL <= x <= x1 + TOL and y0 - TOL <= y <= y1 + TOL:
                parent[root(i)] = root(len(hs) + j)
    groups = {}
    for i in range(len(parent)):
        groups.setdefault(root(i), []).append(i)
    out = []
    for members in groups.values():
        h = [hs[i] for i in members if i < len(hs)]
        v = [vs[i - len(hs)] for i in members if i >= len(hs)]
        if len(h) < 2 or len(v) < 2:
            continue
        # harf yoki tagiga chizilgan so'zni katak chegarasidan ajratish
        v = _spanning(v, _stops(h), scan)
        h = _spanning(h, _stops(v), scan)
        if len(h) < 2 or len(v) < 2:
            continue
        xs, ys = _cluster([s[0] for s in v]), _cluster([s[0] for s in h])
        # chap/o'ng tomoni ochiq jadvallar: gorizontal chiziqlar uchlari chegara bo'ladi
        x0, x1 = min(s[1] for s in h), max(s[2] for s in h)
        if xs[0] - x0 > 12:
            xs.insert(0, x0)
            v = v + [(x0, ys[0], ys[-1])]
        if x1 - xs[-1] > 12:
            xs.append(x1)
            v = v + [(x1, ys[0], ys[-1])]
        if len(xs) > 1 and len(ys) > 1 and (len(xs) - 1) * (len(ys) - 1) > 1:
            out.append({"xs": xs, "ys": ys, "h": h, "v": v})
    # katak ichidagi bo'yalgan ustuncha (Excel diagrammasi) alohida jadval emas
    def bar(g):
        return len(g["ys"]) == 2 and any(
            a - TOL <= g["xs"][0] and g["xs"][-1] <= b + TOL and c - TOL <= g["ys"][0] and g["ys"][-1] <= d + TOL
            for o in out if o is not g for a, b in zip(o["xs"], o["xs"][1:]) for c, d in zip(o["ys"], o["ys"][1:]))

    out = [g for g in out if not bar(g)]
    return sorted(out, key=lambda g: (g["xs"][-1] - g["xs"][0]) * (g["ys"][-1] - g["ys"][0]))


def _spanning(lines, stops, scan):
    """Kamida bitta katakning butun tomonini qoplaydigan chiziqlar.

    Ikki uchi ham katak chetiga yetmagan chiziq - katak ichidagi ustuncha qirrasi, chegara emas.
    """
    def side(s, a, b):
        return min(s[2], b) - max(s[1], a) > .8 * (b - a) and (scan or s[1] - a < 1.2 or b - s[2] < 1.2)

    return [s for s in lines if any(side(s, a, b) for a, b in zip(stops, stops[1:]))
            or (stops and (s[2] > stops[-1] + 12 or s[1] < stops[0] - 12))]


def _covers(lines, at, mid):
    return any(abs(s[0] - at) <= TOL and s[1] - 1 <= mid <= s[2] + 1 for s in lines)


def join(words):
    """Katak ichidagi so'zlarni o'qish tartibida birlashtiradi."""
    turned = sum(w.get("angle") in (90, 270) for w in words)
    if turned * 2 > len(words):     # tik yozuv: yotiq holatga keltirib o'qiladi
        up = sum(w.get("angle") == 270 for w in words) * 2 > turned
        words = [{**w, "x0": -w["y1"], "x1": -w["y0"], "y0": w["x0"], "y1": w["x1"]} if up else
                 {**w, "x0": w["y0"], "x1": w["y1"], "y0": -w["x1"], "y1": -w["x0"]} for w in words]
    rows = []
    for w in sorted(words, key=lambda w: (w["y0"] + w["y1"]) / 2):
        mid = (w["y0"] + w["y1"]) / 2
        if rows and abs(mid - rows[-1][0]) < .55 * max(w["y1"] - w["y0"], rows[-1][2]):
            rows[-1][1].append(w)
        else:
            rows.append([mid, [w], w["y1"] - w["y0"]])
    text = ""
    for _, row, _ in rows:
        line = " ".join(w["t"] for w in sorted(row, key=lambda w: w["x0"]))
        text = text[:-1] + line if text.endswith("-") and len(text) > 2 and text[-2].isalpha() else (text + " " + line).strip()
    return text


def cell(words, rs=1, cs=1):
    out = {"t": join(words)}
    if rs > 1:
        out["rs"] = rs
    if cs > 1:
        out["cs"] = cs
    conf = [w["c"] for w in words if "c" in w]
    if conf:
        out["c"] = round(min(conf))
    ids = [w["id"] for w in words if "id" in w]
    if ids:
        out["w"] = ids
    return out


def fill(grid, words):
    xs, ys = grid["xs"], grid["ys"]
    nr, nc = len(ys) - 1, len(xs) - 1
    inside, rest = {}, []
    for w in words:
        x, y = (w["x0"] + w["x1"]) / 2, (w["y0"] + w["y1"]) / 2
        if xs[0] <= x <= xs[-1] and ys[0] <= y <= ys[-1]:
            c = next(i for i in range(nc) if x <= xs[i + 1])
            r = next(i for i in range(nr) if y <= ys[i + 1])
            inside.setdefault((r, c), []).append(w)
        else:
            rest.append(w)
    if not inside:
        return None, words

    # orasida chiziq bo'lmagan qo'shni kataklar birlashtirilgan hisoblanadi
    owner = {(r, c): (r, c) for r in range(nr) for c in range(nc)}

    def root(k):
        while owner[k] != k:
            k = owner[k]
        return k

    for r in range(nr):
        for c in range(nc):
            if c + 1 < nc and not _covers(grid["v"], xs[c + 1], (ys[r] + ys[r + 1]) / 2):
                owner[root((r, c + 1))] = root((r, c))
            if r + 1 < nr and not _covers(grid["h"], ys[r + 1], (xs[c] + xs[c + 1]) / 2):
                owner[root((r + 1, c))] = root((r, c))
    groups = {}
    for k in owner:
        groups.setdefault(root(k), []).append(k)
    start, taken = {}, set()
    for g in groups.values():
        r0, r1 = min(k[0] for k in g), max(k[0] for k in g)
        c0, c1 = min(k[1] for k in g), max(k[1] for k in g)
        if (r1 - r0 + 1) * (c1 - c0 + 1) == len(g):
            start[r0, c0] = (r1 - r0 + 1, c1 - c0 + 1, g)
        else:
            for k in g:
                start[k] = (1, 1, [k])
    rows, spans = [], []
    for r in range(nr):
        row = []
        for c in range(nc):
            if (r, c) in start:
                rs, cs, g = start[r, c]
                own = [w for k in g for w in inside.get(k, [])]
                row.append(cell(own, rs, cs))
                spans.append({"r": r, "c": c, "rs": rs, "cs": cs, "words": own})
        rows.append(row)
    # butunlay bo'sh va birlashmagan qatorlar (qo'sh chiziqlar orasi) tashlanadi
    if all("rs" not in c for row in rows for c in row):
        rows = [row for row in rows if any(c["t"] for c in row)]
    return {"kind": "table", "x": xs[0], "y": ys[0], "y1": ys[-1], "rows": rows,
            "xs": xs, "ys": ys, "spans": spans}, rest


# ---------------------------------------------------------------- chiziqsiz jadvallar

def _lines(words):
    lines = []
    for w in sorted(words, key=lambda w: (w["y0"] + w["y1"]) / 2):
        mid, high = (w["y0"] + w["y1"]) / 2, w["y1"] - w["y0"]
        line = next((l for l in lines[-3:] if abs(mid - l["mid"]) < .5 * max(min(high, l["high"]), 4)), None)
        if line:
            line["words"].append(w)
            line["high"] = max(line["high"], high)
        else:
            lines.append({"mid": mid, "high": high, "words": [w]})
    for line in lines:
        line["words"].sort(key=lambda w: w["x0"])
        line["y0"] = min(w["y0"] for w in line["words"])
        line["y1"] = max(w["y1"] for w in line["words"])
        segs = [[line["words"][0]]]
        typical = median(w["y1"] - w["y0"] for w in line["words"])
        for w in line["words"][1:]:
            if w["x0"] - segs[-1][-1]["x1"] > max(1.1 * typical, 7):
                segs.append([w])
            else:
                segs[-1].append(w)
        line["segs"] = segs
    return sorted(lines, key=lambda l: l["mid"])


def _columns(lines):
    """Deyarli hamma satrda bo'sh turgan vertikal yo'laklar ustunlarni ajratadi."""
    spans = [[(s[0]["x0"], s[-1]["x1"]) for s in l["segs"]] for l in lines if len(l["segs"]) > 1]
    left = min(s[0][0] for s in spans)
    right = max(s[-1][1] for s in spans)
    count = np.zeros(int(right - left) + 2, int)
    for row in spans:
        for a, b in row:
            count[int(a - left):int(b - left) + 1] += 1
    free = count <= .12 * len(spans)
    cuts, start = [], None
    for i, f in enumerate(free):
        if f and start is None:
            start = i
        elif not f and start is not None:
            if start > 0 and i - start >= 4:
                cuts.append(left + (start + i) / 2)
            start = None
    return cuts


def loose(words, taken):
    blocks, group = [], []

    def text(line):
        blocks.append({"kind": "text", "x": line["words"][0]["x0"], "y": line["y0"],
                       "rows": [[cell(s) for s in line["segs"]]]})

    def flush():
        while group and len(group[-1]["segs"]) < 2:
            tail.insert(0, group.pop())
        multi = [l for l in group if len(l["segs"]) > 1]
        cuts = _columns(group) if len(multi) >= 2 else []
        if cuts:
            rows = []
            for line in group:
                cols = [[] for _ in range(len(cuts) + 1)]
                for w in line["words"]:
                    cols[sum((w["x0"] + w["x1"]) / 2 > c for c in cuts)].append(w)
                rows.append([cell(c) for c in cols])
            blocks.append({"kind": "table", "x": group[0]["words"][0]["x0"], "y": group[0]["y0"], "rows": rows})
        else:
            for line in group:
                text(line)
        for line in tail:
            text(line)
        group.clear()
        tail.clear()

    tail = []
    walls = [b["y"] for b in taken]
    for line in _lines(words):
        if group:
            prev = group[-1]
            far = line["y0"] - prev["y1"] > 2.2 * max(line["high"], prev["high"])
            wall = any(prev["mid"] < y < line["mid"] for y in walls)
            singles = len(line["segs"]) < 2 and len(prev["segs"]) < 2
            if far or wall or singles:
                flush()
        if not group and len(line["segs"]) < 2:
            text(line)
        else:
            group.append(line)
    flush()
    return blocks
