"""Sahifa mazmunini buyruq (operator) darajasida o'zgartirish.

PDFium o'zi qayta yozgan sahifada gradientlar va ba'zi bezaklar yo'qoladi. Shuning uchun bu yerda
sahifaning asl buyruqlari saqlanadi: kerakli matn olib tashlanadi, almashtiriladi yoki alohida
guruhga ko'chirilib, siljitiladi. Qolgan hamma narsa bayt-bayt o'z holicha qoladi.

Har bir chizish buyrug'i "barg" (leaf) deb ataladi va tartib raqamiga ega. Uning sahifadagi o'rnini
bilish uchun buyruqlarga belgi qo'yilgan vaqtinchalik nusxa PDFium'da ochiladi.
"""
import ctypes
import io
import re

import pypdfium2 as pdfium
import pypdfium2.raw as C
from pypdf import PdfReader, PdfWriter
from pypdf.generic import (ArrayObject, DecodedStreamObject, DictionaryObject, FloatObject, NameObject)

from geometry import mul
from page import _addr, frame, obj_bounds, read_chars, walk

SPACE = rb"\x00\t\n\f\r "
TOKEN = re.compile(rb"[" + SPACE + rb"]+|%[^\r\n]*|(<<|>>|<[0-9A-Fa-f" + SPACE + rb"]*>|[\[\]{}]|/[^" + SPACE
                   + rb"()<>\[\]{}/%]*|[^" + SPACE + rb"()<>\[\]{}/%]+|\()")
PAREN = re.compile(rb"\\.|[()]", re.S)
SHOW, PATH = {b"Tj", b"TJ", b"'", b'"'}, {b"f", b"F", b"f*", b"B", b"B*", b"b", b"b*", b"S", b"s"}
ESC = {b"n": b"\n", b"r": b"\r", b"t": b"\t", b"b": b"\b", b"f": b"\f"}
IDENT = (1, 0, 0, 1, 0, 0)


def lex(data):
    """[(buyruq, argumentlar, xom baytlar)]"""
    ops, args, depth, pos, start, n = [], [], 0, 0, 0, len(data)
    while pos < n:
        m = TOKEN.match(data, pos)
        if not m:
            pos += 1
            continue
        tok, pos = m.group(1), m.end()
        if tok is None:
            continue
        if tok == b"(":
            begin, level = pos - 1, 1
            while level:
                p = PAREN.search(data, pos)
                if not p:
                    pos = n
                    break
                pos = p.end()
                level += {b"(": 1, b")": -1}.get(p.group(), 0)
            args.append(data[begin:pos])
            continue
        if tok in (b"[", b"<<"):
            depth += 1
        elif tok in (b"]", b">>"):
            depth -= 1
        if depth > 0 or tok in (b"]", b">>") or tok[:1] in b"/<0123456789+-." or tok in (b"true", b"false", b"null"):
            args.append(tok)
            continue
        if tok == b"ID":
            end = re.compile(rb"[" + SPACE + rb"]EI(?=[" + SPACE + rb"]|$)").search(data, pos)
            pos = end.end() if end else n
            begin = data.rfind(b"BI", 0, data.find(b"ID", start) + 1)
            ops.append((b"EI", [], data[max(begin, start):pos]))
        elif tok == b"BI":
            depth = 0
            start = m.start(1)
            args = []
            continue
        else:
            ops.append((tok, args, data[start:pos]))
        args, start, depth = [], pos, 0
    return ops


def string(tok):
    if tok[:1] == b"<":
        h = re.sub(rb"[^0-9A-Fa-f]", b"", tok)
        return bytes.fromhex((h + b"0" * (len(h) % 2)).decode())
    body = re.sub(rb"\r\n?", b"\n", tok[1:-1])

    def esc(m):
        s = m.group(1)
        if s[:1] in b"01234567":
            return bytes([int(s, 8) & 255])
        return b"" if s == b"\n" else ESC.get(s, s)

    return re.sub(rb"\\([0-7]{1,3}|.)", esc, body, flags=re.S)


def num(tok):
    try:
        return float(tok)
    except ValueError:
        return 0.0


def nums(values):
    return " ".join(f"{v:.5f}".rstrip("0").rstrip(".") if abs(v) > 5e-6 else "0" for v in values).encode()


def invert(m):
    a, b, c, d, e, f = m
    det = a * d - b * c
    if abs(det) < 1e-12:
        raise ValueError("matritsa teskarilanmaydi")
    return d / det, -b / det, -c / det, a / det, (c * f - d * e) / det, (b * e - a * f) / det


class Leaf:
    __slots__ = ("kind", "font", "codes", "gaps", "glyphs", "text", "box", "hidden")

    def __init__(self, kind):
        self.kind, self.font, self.codes, self.gaps = kind, None, [], []
        self.glyphs = {}   # belgi raqami -> (matritsa, quti)
        self.text = {}     # belgi raqami -> unicode
        self.box = None    # local koordinatalarda
        self.hidden = False  # ko'rinmas matn (skaner ustidagi OCR qatlami)


class Box:
    """Bitta buyruqlar oqimi: sahifaning o'zi yoki ichki shakl (Form XObject)."""

    def __init__(self, data, resources):
        self.ops, self.res, self.leaf, self.child = lex(data), resources, {}, {}


def _get(d, key):
    v = d.get(key) if d is not None else None
    return v.get_object() if v is not None else None


class Content:
    """data - bitta sahifali PDF."""

    def __init__(self, data):
        self.writer = PdfWriter(clone_from=PdfReader(io.BytesIO(data)))
        self.page = self.writer.pages[0]
        self.leaves = []
        self.made = 0
        contents = _get(self.page, "/Contents")
        parts = contents if isinstance(contents, ArrayObject) else [contents] if contents is not None else []
        raw = b"\n".join(p.get_object().get_data() for p in parts)
        res = self.page.get("/Resources")
        node = self.page
        while res is None and node.get("/Parent") is not None:
            node = node["/Parent"].get_object()
            res = node.get("/Resources")
        self.root = self._read(raw, res.get_object() if res is not None else DictionaryObject(), 0)
        self._locate()

    # -------------------------------------------------- o'qish

    def _read(self, data, res, depth):
        box = Box(data, res)
        font, stack = None, []
        fonts, forms = _get(res, "/Font"), _get(res, "/XObject")
        for i, (op, args, _) in enumerate(box.ops):
            kind = None
            if op == b"q":
                stack.append(font)
            elif op == b"Q" and stack:
                font = stack.pop()
            elif op == b"Tf" and args:
                font = args[0].decode("latin-1")
            elif op in SHOW:
                kind = "text"
            elif op in PATH:
                kind = "path"
            elif op == b"EI":
                kind = "image"
            elif op == b"sh":
                kind = "shading"
            elif op == b"Do" and args:
                x = _get(forms, args[0].decode("latin-1"))
                if x is not None and x.get("/Subtype") == "/Form" and depth < 6:
                    own = _get(x, "/Resources")
                    box.child[i] = self._read(x.get_data(), own if own is not None else res, depth + 1)
                    box.child[i].form = x
                else:
                    kind = "image"
            if kind:
                leaf = Leaf(kind)
                if kind == "text":
                    self._codes(leaf, op, args, fonts, font)
                box.leaf[i] = len(self.leaves)
                self.leaves.append(leaf)
        return box

    @staticmethod
    def _codes(leaf, op, args, fonts, name):
        """Matnni alohida kodlarga bo'ladi; gaps[i] - i-koddan oldingi siljish (TJ sonlari)."""
        font = _get(fonts, name)
        ref = fonts.raw_get(name) if font is not None else None
        leaf.font = getattr(ref, "idnum", name)
        wide = 1
        if font is not None and font.get("/Subtype") == "/Type0":
            wide = 2 if str(font.get("/Encoding")) in ("/Identity-H", "/Identity-V") else 0
        gap = 0.0
        for tok in (args if op == b"TJ" else args[-1:]):
            if tok[:1] in b"(<":
                s = string(tok)
                step = wide or max(len(s), 1)
                for k in range(0, len(s), step):
                    leaf.codes.append(s[k:k + step])
                    leaf.gaps.append(gap)
                    gap = 0.0
            elif tok not in (b"[", b"]"):
                gap += num(tok)
        leaf.gaps.append(gap)

    def _locate(self):
        """Belgili nusxadan har bir bargning o'rni va matnini oladi."""
        self.pdf = pdfium.PdfDocument(self.save([(None, None)]))
        page = self.view = self.pdf[0]
        left, _, _, top = frame(page)
        owner = self.owner = {}
        name, size = ctypes.create_string_buffer(128), ctypes.c_ulong()
        for obj, _, matrix in walk(page):
            for k in reversed(range(C.FPDFPageObj_CountMarks(obj))):
                mark = C.FPDFPageObj_GetMark(obj, k)
                C.FPDFPageObjMark_GetName(mark, ctypes.cast(name, ctypes.POINTER(C.FPDF_WCHAR)), 128, size)
                label = name.raw[:max(size.value - 2, 0)].decode("utf-16-le", "replace")
                if not label.startswith("Zk"):
                    continue
                n, g = map(int, label[2:].split("_"))
                leaf = self.leaves[n]
                if leaf.kind == "text":
                    leaf.hidden = C.FPDFTextObj_GetTextRenderMode(obj) == C.FPDF_TEXTRENDERMODE_INVISIBLE
                b = obj_bounds(obj, matrix)
                if b:
                    b = (b[0] - left, top - b[3], b[2] - left, top - b[1])
                    leaf.box = b if leaf.box is None else (
                        min(leaf.box[0], b[0]), min(leaf.box[1], b[1]), max(leaf.box[2], b[2]), max(leaf.box[3], b[3]))
                m = C.FS_MATRIX()
                C.FPDFPageObj_GetMatrix(obj, m)
                leaf.glyphs[g] = ((m.a, m.b, m.c, m.d, m.e, m.f), b)
                owner[_addr(obj)] = (n, g)
                break
        self.chars = read_chars(page)
        for c in self.chars:
            if c.obj in owner:
                n, g = owner[c.obj]
                leaf = self.leaves[n]
                leaf.text[g] = leaf.text.get(g, "") + c.t
                leaf.glyphs[g] = (leaf.glyphs[g][0], (c.x0, c.y0, c.x1, c.y1))
                c.obj = n
            else:
                c.obj = None

    # -------------------------------------------------- yozish

    def _emit(self, box, keep, noclip=False):
        """keep(n): True - qoladi, False - yo'qoladi, to'plam - faqat shu belgilar, bayt - yangi matn.

        keep None bo'lsa, hamma buyruqqa belgi qo'yiladi.
        """
        out, depth = [], 0
        names, used_images = {}, set()
        tlm = IDENT
        # fresh: True - o'rin buyruq bilan aniq berilgan, False - oldingi matndan keyin,
        # None - oldingi matn olib tashlangan. base - matn koordinatasidan sahifaga o'tish matritsasi.
        fresh, base = True, None
        moved = False             # tlm o'rniga boshqa Tm yozilgan
        state = (1.0, 0.0, 0.0)   # Tz, Ts, TL
        stack = []

        def restore():
            nonlocal moved
            if moved:
                out.append(nums(tlm) + b" Tm")
                moved = False

        for i, (op, args, raw) in enumerate(box.ops):
            if op == b"q":
                stack.append(state)
                depth += 1
            elif op == b"Q":
                if not depth:
                    continue
                depth -= 1
                state = stack.pop()
            elif op == b"BT":
                tlm, fresh, moved, base = IDENT, True, False, None
            elif op == b"Tz" and args:
                state = (num(args[0]) / 100 or 1.0, *state[1:])
            elif op == b"Ts" and args:
                state = (state[0], num(args[0]), state[2])
            elif op == b"TL" and args:
                state = (*state[:2], num(args[0]))
            elif op in (b"Td", b"TD") and len(args) > 1:
                restore()
                x, y = num(args[0]), num(args[1])
                if op == b"TD":
                    state = (*state[:2], -y)
                tlm, fresh = mul((1, 0, 0, 1, x, y), tlm), True
            elif op == b"T*":
                restore()
                tlm, fresh = mul((1, 0, 0, 1, 0, -state[2]), tlm), True
            elif op == b"Tm" and len(args) > 5:
                tlm, fresh, moved = tuple(num(a) for a in args[:6]), True, False
            elif op in (b"W", b"W*") and noclip:
                continue

            if i in box.child:
                name, used = self._child(box, i, keep, noclip)
                if used:
                    names[name] = used
                    out.append(b"/" + name.encode() + b" Do")
                continue
            n = box.leaf.get(i)
            if n is None:
                out.append(raw)
                continue
            leaf = self.leaves[n]
            if leaf.kind != "text":
                if keep is None:
                    cut = raw.rstrip()
                    cut = cut[:len(cut) - len(op)] if leaf.kind == "path" else b""
                    out.append(cut + b"\n/Zk%d_0 BMC\n" % n + (op if leaf.kind == "path" else raw) + b"\nEMC")
                elif keep(n) is not False:
                    out.append(raw)
                    if op == b"Do":
                        used_images.add(args[0].decode("latin-1"))
                elif leaf.kind == "path":
                    cut = raw.rstrip()
                    out.append(cut[:len(cut) - len(op)] + b" n")
                continue

            # ' va " avval yangi satrga o'tadi
            if op == b'"' and len(args) > 2:
                out.append(args[0] + b" Tw " + args[1] + b" Tc")
            if op in (b"'", b'"'):
                restore()
                out.append(b"T*")
                tlm, fresh = mul((1, 0, 0, 1, 0, -state[2]), tlm), True
            if keep is None:
                for g, code in enumerate(leaf.codes):
                    shift = b"[%s] TJ " % nums([leaf.gaps[g]]) if leaf.gaps[g] else b""
                    out.append(shift + b"/Zk%d_%d BMC <%s> Tj EMC" % (n, g, code.hex().encode()))
                if leaf.gaps[-1]:
                    out.append(b"[%s] TJ" % nums([leaf.gaps[-1]]))
                continue
            how = keep(n)
            scale = (state[0], 0, 0, 1, 0, state[1])
            first = leaf.glyphs.get(0)
            if fresh is True and first and base is None:
                base = mul(invert(mul(scale, tlm)), first[0])
            if how is True and fresh is not None:
                out.append(b"[" + self._array(leaf) + b"] TJ" if leaf.codes else b"")
                fresh = False
                continue
            if how is False:
                fresh = None
                continue
            # o'rni oldingi matnga bog'liq: aniq koordinata bilan yoziladi
            runs = [(0, None)] if how is True or isinstance(how, bytes) else self._runs(leaf, how)
            for g, codes in runs:
                place = leaf.glyphs.get(g)
                if place is None:
                    continue
                if base is None:
                    raise ValueError("matn o'rni aniqlanmadi")
                at = mul(mul(invert(scale), place[0]), invert(base))
                out.append(nums(at) + b" Tm")
                moved = True
                if codes is not None:
                    out.append(codes)
                else:
                    out.append(how if isinstance(how, bytes) else b"[" + self._array(leaf) + b"] TJ")
            fresh = False if how is True else None
        out += [b"Q"] * depth
        res = box.res
        old = _get(box.res, "/XObject")
        if names or (keep is not None and old):
            # olib tashlangan rasm va shakllar fayl ichida ham qolmasin
            res = DictionaryObject(res)
            forms = DictionaryObject({k: old.raw_get(k) for k in old or () if k in used_images})
            for name, ref in names.items():
                forms[NameObject("/" + name)] = ref
            res[NameObject("/XObject")] = forms
        return b"\n".join(out), res

    @staticmethod
    def _array(leaf, span=None):
        parts = []
        for g in (span or range(len(leaf.codes))):
            if leaf.gaps[g] and not (span and g == span[0]):
                parts.append(nums([leaf.gaps[g]]))
            parts.append(b"<" + leaf.codes[g].hex().encode() + b">")
        if span is None and leaf.gaps[-1]:
            parts.append(nums([leaf.gaps[-1]]))
        return b" ".join(parts)

    def _runs(self, leaf, kept):
        runs, cur = [], []
        for g in range(len(leaf.codes) + 1):
            if g in kept:
                cur.append(g)
            elif cur:
                runs.append((cur[0], b"[" + self._array(leaf, cur) + b"] TJ"))
                cur = []
        return runs

    def _child(self, box, i, keep, noclip):
        child = box.child[i]
        if keep is not None and not any(keep(n) is not False for n in _all(child)):
            return None, None
        data, res = self._emit(child, keep, noclip)
        form = DecodedStreamObject()
        for k, v in child.form.items():
            if k not in ("/Length", "/Filter", "/DecodeParms", "/Resources"):
                form[NameObject(k)] = child.form.raw_get(k)
        form[NameObject("/Resources")] = res
        form.set_data(data)
        self.made += 1
        return f"ZkF{self.made}", self.writer._add_object(form.flate_encode())

    def save(self, layers):
        """layers: [(keep, None)] asosiy qatlam, keyin [(keep, matritsa, noclip)] ko'chirilgan guruhlar."""
        body, res = self._emit(self.root, layers[0][0])
        if len(layers) > 1:
            res = DictionaryObject(res)
            forms = DictionaryObject(_get(res, "/XObject") or {})
            body = b"q\n" + body + b"\nQ"
            for keep, matrix, noclip in layers[1:]:
                data, own = self._emit(self.root, keep, noclip)
                form = DecodedStreamObject()
                form.update({NameObject("/Type"): NameObject("/XObject"), NameObject("/Subtype"): NameObject("/Form"),
                             NameObject("/BBox"): ArrayObject([FloatObject(v) for v in (-20000, -20000, 20000, 20000)]),
                             NameObject("/Resources"): own})
                form.set_data(data)
                self.made += 1
                name = f"ZkG{self.made}"
                forms[NameObject("/" + name)] = self.writer._add_object(form.flate_encode())
                # siljish "cm" bilan beriladi: shunda gradientlar ham guruh bilan birga ko'chadi
                body += b"\nq " + nums(matrix) + b" cm /" + name.encode() + b" Do Q"
            res[NameObject("/XObject")] = forms
        stream = DecodedStreamObject()
        stream.set_data(body)
        old = {k: self.page.raw_get(k) for k in ("/Contents", "/Resources") if k in self.page}
        self.page[NameObject("/Contents")] = self.writer._add_object(stream.flate_encode())
        self.page[NameObject("/Resources")] = res
        out = io.BytesIO()
        self.writer.write(out)
        for k, v in old.items():
            self.page[NameObject(k)] = v
        return out.getvalue()

    # -------------------------------------------------- matnni asl shriftda yozish

    def encode(self, text, font):
        """Matnni shu shriftning sahifada uchragan belgilari bilan yozadi; iloji bo'lmasa None."""
        table = {}
        for leaf in self.leaves:
            if leaf.kind == "text" and leaf.font == font:
                for g, t in leaf.text.items():
                    if g < len(leaf.codes):
                        table.setdefault(t, leaf.codes[g])
        parts = []
        for ch in text:
            if ch in table:
                parts.append(b"<" + table[ch].hex().encode() + b">")
            elif ch == " ":
                parts.append(b"-250")
            else:
                return None
        return b"[" + b" ".join(parts) + b"] TJ"


def _all(box):
    yield from box.leaf.values()
    for child in box.child.values():
        yield from _all(child)
