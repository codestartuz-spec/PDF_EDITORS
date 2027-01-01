"""PDF hajmini kichraytirish: katta rasmlar ekranda ko'rinadigan o'lchamiga keltiriladi.

Matn, chiziq va shriftlarga tegilmaydi.
"""
import ctypes
import hashlib
import io

import numpy as np
import pypdfium2 as pdfium
import pypdfium2.raw as C
from PIL import Image
from pypdf import PdfReader, PdfWriter
from pypdf.generic import NameObject, NumberObject, StreamObject

from page import obj_bounds, walk

LEVELS = {"good": (170, 78), "small": (110, 58)}   # dpi, JPEG sifati


def _raw(obj):
    n = C.FPDFImageObj_GetImageDataRaw(obj, None, 0)
    buf = ctypes.create_string_buffer(max(n, 1))
    C.FPDFImageObj_GetImageDataRaw(obj, buf, n)
    return buf.raw[:n]


def _jpeg(obj, dpi, quality, wide, high):
    handle = C.FPDFImageObj_GetBitmap(obj)
    if not handle:
        return None
    img = pdfium.PdfBitmap.from_raw(handle).to_pil().convert("RGB")   # xotirani pypdfium2 o'zi bo'shatadi
    k = max(wide / 72 * dpi / img.width, high / 72 * dpi / img.height)
    if k < .8:
        img = img.resize((max(round(img.width * k), 1), max(round(img.height * k), 1)), Image.Resampling.LANCZOS)
    a = np.asarray(img.resize((min(img.width, 400), min(img.height, 400))), np.int16)
    gray = (a.max(axis=2) - a.min(axis=2) > 24).mean() < .0005
    out = io.BytesIO()
    (img.convert("L") if gray else img).save(out, "JPEG", quality=quality, optimize=True)
    return out.getvalue(), img.width, img.height, gray


def shrink(data, level):
    dpi, quality = LEVELS[level]
    pdf = pdfium.PdfDocument(data)
    size, where = {}, {}     # rasm -> eng katta ko'rinadigan o'lchami va qayerdaligi
    for i in range(len(pdf)):
        page = pdf[i]
        for n, (obj, _, matrix) in enumerate(walk(page)):
            if C.FPDFPageObj_GetType(obj) != C.FPDF_PAGEOBJ_IMAGE:
                continue
            b, raw = obj_bounds(obj, matrix), _raw(obj)
            if b and len(raw) > 6000:
                key = hashlib.md5(raw).digest()
                old = size.get(key, (0, 0))
                size[key] = max(old[0], b[2] - b[0]), max(old[1], b[3] - b[1])
                where.setdefault(i, {}).setdefault(key, n)
        page.close()
    new = {}
    for i, found in where.items():
        found = {k: n for k, n in found.items() if k not in new}
        if not found:
            continue
        page = pdf[i]
        objs = walk(page)
        for key, n in found.items():
            try:
                new[key] = _jpeg(objs[n][0], dpi, quality, *size[key])
            except Exception:   # noto'g'ri yoki qo'llab-quvvatlanmaydigan rasm o'z holicha qoladi
                new[key] = None
        page.close()
    pdf.close()

    writer = PdfWriter(clone_from=PdfReader(io.BytesIO(data)))
    for obj in writer._objects:
        if not isinstance(obj, StreamObject) or obj.get("/Subtype") != "/Image" or obj.get("/ImageMask"):
            continue
        if "/Mask" in obj and isinstance(obj["/Mask"], list) or "/Decode" in obj:
            continue
        made = new.get(hashlib.md5(obj._data).digest())
        if not made or len(made[0]) > len(obj._data) * .9:
            continue
        body, w, h, gray = made
        obj._data = body
        for name in ("/DecodeParms", "/Intent", "/Length"):
            obj.pop(NameObject(name), None)
        obj[NameObject("/Filter")] = NameObject("/DCTDecode")
        obj[NameObject("/ColorSpace")] = NameObject("/DeviceGray" if gray else "/DeviceRGB")
        obj[NameObject("/BitsPerComponent")] = NumberObject(8)
        obj[NameObject("/Width")], obj[NameObject("/Height")] = NumberObject(w), NumberObject(h)
    for page in writer.pages:
        page.compress_content_streams()
    writer.compress_identical_objects(remove_duplicates=True, remove_unreferenced=True)
    out = io.BytesIO()
    writer.write(out)
    return min(out.getvalue(), data, key=len)
