"""Excel'dan chiqarilgan hisobotga o'xshash PDF: har bir katak qirqilgan (clip), punktir chiziqlar,
bo'yalgan sarlavha, gradientli ustunchalar va tik yozilgan sarlavha."""
import io

from pypdf import PdfWriter
from pypdf.generic import (ArrayObject, DecodedStreamObject, DictionaryObject, FloatObject, NameObject, NumberObject)

X = [60, 200, 280, 360, 460]      # ustun chegaralari
TOP, ROW, HEAD = 440, 20, 70      # jadval tepasi (PDF koordinatada), qator va sarlavha balandligi
ROWS = 12


def N(name):
    return NameObject("/" + name)


def excel_pdf():
    w = PdfWriter()
    page = w.add_blank_page(842, 595)
    num = lambda *v: ArrayObject([FloatObject(x) for x in v])
    font = DictionaryObject({N("Type"): N("Font"), N("Subtype"): N("Type1"), N("BaseFont"): N("Helvetica"),
                             N("Encoding"): N("WinAnsiEncoding")})
    fn = DictionaryObject({N("FunctionType"): NumberObject(2), N("Domain"): num(0, 1), N("C0"): num(1, 0, 0),
                           N("C1"): num(1, .8, .8), N("N"): NumberObject(1)})
    shading = DictionaryObject({N("ShadingType"): NumberObject(2), N("ColorSpace"): N("DeviceRGB"),
                                N("Coords"): num(X[3], 0, X[4], 0), N("Function"): fn,
                                N("Extend"): ArrayObject([])})
    pattern = DictionaryObject({N("Type"): N("Pattern"), N("PatternType"): NumberObject(2), N("Shading"): shading,
                                N("Matrix"): num(1, 0, 0, 1, 0, 0)})
    page[N("Resources")] = DictionaryObject({N("Font"): DictionaryObject({N("F1"): w._add_object(font)}),
                                             N("Pattern"): DictionaryObject({N("P1"): w._add_object(pattern)})})
    c = ["q 0 0 842 595 re W n", "1 1 1 rg 0 0 842 595 re f"]

    def text(x, y, s, size=10, color="0 0 0", clip=None, up=False):
        c.append("q" + (f" {clip[0]} {clip[1]} {clip[2]} {clip[3]} re W n" if clip else ""))
        m = f"0 1 -1 0 {x} {y}" if up else f"1 0 0 1 {x} {y}"
        c.append(f"BT {color} rg /F1 {size} Tf {m} Tm ({s}) Tj ET Q")

    text(200, 540, "Sarlavha satri", 16)
    text(330, 515, "DINAMIKA", 16, "1 0 0")
    bottom = TOP - HEAD - ROWS * ROW
    c.append(f"0.87 0.92 0.97 rg {X[0]} {TOP - HEAD} {X[-1] - X[0]} {HEAD} re f")
    for i, name in enumerate(["Hudud nomi", "Jami soni", "Online", "Ulush"]):
        text(X[i] + (40 if i == 1 else 5), TOP - HEAD + 8, name, up=i == 1, clip=(X[i], TOP - HEAD, X[i + 1] - X[i], HEAD))
    for r in range(ROWS):
        y = TOP - HEAD - (r + 1) * ROW
        if r == 0:
            c.append(f"1 0.9 0.6 rg {X[0]} {y} {X[-1] - X[0]} {ROW} re f")
        c.append(f"q /Pattern cs /P1 scn {X[3] + 1} {y + 2} {10 + r * 7} {ROW - 4} re f Q")
        for i, s in enumerate([f"Viloyat {r + 1} HETK", str(13118 + r * 37), str(6984 + r), str(r + 1)]):
            text(X[i] + 5, y + 6, s, clip=(X[i], y, X[i + 1] - X[i], ROW))
    c.append("q 0 0.6 0.9 RG 0.7 w [3 2] 0 d")
    for x in X:
        c.append(f"{x} {bottom} m {x} {TOP} l S")
    for y in [TOP] + [TOP - HEAD - r * ROW for r in range(ROWS + 1)]:
        c.append(f"{X[0]} {y} m {X[-1]} {y} l S")
    c.append("Q")
    text(60, 60, "Jadval ostidagi izoh")
    c.append("Q")
    s = DecodedStreamObject()
    s.set_data("\n".join(c).encode("latin-1"))
    page[N("Contents")] = w._add_object(s)
    out = io.BytesIO()
    w.write(out)
    return out.getvalue()
