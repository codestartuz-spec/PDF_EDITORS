"""Jadvallarni .xlsx faylga yozish."""
import io
import re

import xlsxwriter

_GROUPED = re.compile(r"-?\d{1,3}( \d{3})+([.,]\d+)?")
_PLAIN = re.compile(r"-?\d+([.,]\d+)?")
_ENGLISH = re.compile(r"-?\d{1,3}(,\d{3})+\.\d+|-?\d{1,3}(,\d{3}){2,}")


def number(text):
    """(qiymat, format) yoki None. Shubhali yozuvlar (STIR, hisob raqam, 1,234) matn bo'lib qoladi."""
    s = re.sub(r"[\u00a0\u202f\u2009]", " ", text.strip()).replace("\u2212", "-").replace("\u2013", "-")
    percent = s.endswith("%")
    if percent:
        s = s[:-1].strip()
    digits = re.sub(r"\D", "", s)
    if not digits or len(digits) > 15:
        return None
    grouped = False
    if _ENGLISH.fullmatch(s):
        s, grouped = s.replace(",", ""), True
    elif _GROUPED.fullmatch(s):
        s, grouped = s.replace(" ", ""), True
    elif not _PLAIN.fullmatch(s):
        return None
    whole, _, frac = s.replace(",", ".").partition(".")
    plain = whole.lstrip("-")
    if len(plain) > 1 and plain[0] == "0":
        return None
    if not grouped:
        if len(frac) == 3 and plain != "0":
            return None  # 1,234 - mingmi yoki kasrmi, noma'lum
        if not frac and len(plain) >= 9:
            return None  # STIR, telefon, hisob raqam
    fmt = ("#,##0" if grouped else "0") + ("." + "0" * len(frac) if frac else "")
    value = float(f"{whole}.{frac or 0}")
    return (value / 100, fmt + "%") if percent else (value, fmt)


def _sheet_name(name, used):
    name = re.sub(r"[\[\]:*?/\\]", " ", name).strip(" '")[:28] or "Varaq"
    base, n = name, 2
    while name.lower() in used:
        name, n = f"{base} {n}", n + 1
    used.add(name.lower())
    return name


def write(sheets, numbers=True):
    out = io.BytesIO()
    book = xlsxwriter.Workbook(out, {"in_memory": True})
    formats = {}

    def fmt(**kw):
        key = tuple(sorted(kw.items()))
        if key not in formats:
            formats[key] = book.add_format({"font_name": "Arial", "font_size": 10, "valign": "top", **kw})
        return formats[key]

    used = set()
    for sheet in sheets:
        ws = book.add_worksheet(_sheet_name(sheet["name"], used))
        row, widths = 0, {}
        for block in sheet["blocks"]:
            table = block["kind"] == "table"
            busy = set()  # birlashtirilgan kataklar egallagan joylar
            for r, cells in enumerate(block["rows"]):
                col = 0
                for cell in cells:
                    while (r, col) in busy:
                        col += 1
                    rs = min(cell.get("rs", 1), len(block["rows"]) - r)
                    cs, text = cell.get("cs", 1), cell["t"]
                    for i in range(rs):
                        for j in range(cs):
                            busy.add((r + i, col + j))
                    style = {"border": 1, "text_wrap": True} if table else {}
                    if table and r == 0:
                        style.update(bold=True, bg_color="#EEF1F4")
                    value = number(text) if numbers else None
                    if value:
                        style["num_format"] = value[1]
                    f = fmt(**style)
                    if rs > 1 or cs > 1:
                        ws.merge_range(row + r, col, row + r + rs - 1, col + cs - 1, "", f)
                    if value:
                        ws.write_number(row + r, col, value[0], f)
                    elif text:
                        ws.write_string(row + r, col, text[:32767], f)
                    else:
                        ws.write_blank(row + r, col, None, f)
                    if table and cs == 1:
                        widths[col] = max(widths.get(col, 0), min(max(map(len, text.split("\n"))), 46))
                    col += cs
            row += len(block["rows"]) + (1 if table else 0)
        for col, width in widths.items():
            ws.set_column(col, col, max(width + 2, 7))
    book.close()
    return out.getvalue()
