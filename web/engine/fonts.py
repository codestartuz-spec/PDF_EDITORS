"""Yangi matn uchun shriftlar (Liberation, OFL litsenziyasi) - lotin va kirill harflari bilan."""
import ctypes
import io
from pathlib import Path

import pypdfium2.raw as C

FOLDER = Path("/fonts")
FAMILIES = {"sans": "LiberationSans", "serif": "LiberationSerif", "mono": "LiberationMono"}
METRICS = {"sans": (.905, .212), "serif": (.891, .216), "mono": (.833, .300)}

_loaded = {}   # (hujjat, fayl) -> PDFium shrift
_subsets = {}  # fayl -> ishlatilgan belgilargina qolgan shrift


def file_name(style):
    kind = ("Bold" if style.get("bold") else "") + ("Italic" if style.get("italic") else "")
    return f"{FAMILIES[style['family']]}-{kind or 'Regular'}.ttf"


def begin(texts=None):
    """texts: {fayl: belgilar}. Berilsa, PDF'ga shriftning faqat kerakli qismi qo'shiladi."""
    _loaded.clear()
    _subsets.clear()
    for name, chars in (texts or {}).items():
        if chars is None:
            continue
        from fontTools import subset
        opts = subset.Options(layout_features=[], name_IDs=[1, 2, 4, 6], notdef_outline=True,
                              hinting=False, legacy_cmap=True)
        opts.drop_tables += ["FFTM"]
        font = subset.load_font(str(FOLDER / name), opts)
        s = subset.Subsetter(opts)
        s.populate(text=chars + " ?")
        s.subset(font)
        out = io.BytesIO()
        subset.save_font(font, out, opts)
        _subsets[name] = out.getvalue()


def load(pdf, style):
    name = file_name(style)
    key = (id(pdf), name)
    if key not in _loaded:
        data = _subsets.get(name) or (FOLDER / name).read_bytes()
        buf = (ctypes.c_uint8 * len(data)).from_buffer_copy(data)
        font = C.FPDFText_LoadFont(pdf, buf, len(data), C.FPDF_FONT_TRUETYPE, True)
        if not font:
            raise RuntimeError("Shrift yuklanmadi")
        _loaded[key] = font
    return _loaded[key]
