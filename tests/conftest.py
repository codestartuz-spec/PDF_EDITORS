import io
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "web" / "engine"))

import fonts  # noqa: E402

fonts.FOLDER = ROOT / "web" / "vendor" / "fonts"

from reportlab.lib import colors  # noqa: E402
from reportlab.pdfbase import pdfmetrics  # noqa: E402
from reportlab.pdfbase.ttfonts import TTFont  # noqa: E402
from reportlab.pdfgen import canvas  # noqa: E402
from reportlab.platypus import Table  # noqa: E402

pdfmetrics.registerFont(TTFont("Sans", str(fonts.FOLDER / "LiberationSans-Regular.ttf")))
pdfmetrics.registerFont(TTFont("SansB", str(fonts.FOLDER / "LiberationSans-Bold.ttf")))

INVOICE = [
    ["№", "Mahsulot nomi", "Soni", "Narxi", "Jami"],
    ["1", "Қоғоз А4", "12", "45 000,00", "540 000,00"],
    ["2", "Ручка шариковая", "100", "2 500,50", "250 050,00"],
    ["3", "Printer kartriji", "3", "320 000,00", "960 000,00"],
    ["Jami", "", "", "", "1 750 050,00"],
]


def invoice_pdf():
    """3 sahifa: chiziqli jadval, chiziqsiz jadval, oddiy matn."""
    out = io.BytesIO()
    c = canvas.Canvas(out, pagesize=(595, 842))
    c.setFont("SansB", 16)
    c.drawString(60, 780, "Hisob-faktura 125")
    c.setFont("Sans", 11)
    c.drawString(60, 755, "Buyurtmachi: Toshkent shahri, STIR 301234567")
    t = Table(INVOICE, colWidths=[40, 170, 60, 95, 105], rowHeights=24)
    t.setStyle([("FONT", (0, 0), (-1, -1), "Sans", 10), ("GRID", (0, 0), (-1, -1), .5, colors.black),
                ("BACKGROUND", (0, 0), (-1, 0), colors.lightgrey), ("SPAN", (0, -1), (3, -1))])
    t.wrapOn(c, 500, 500)
    t.drawOn(c, 60, 590)
    c.showPage()

    c.setFont("Sans", 10)
    for i, row in enumerate([["Familiya", "Lavozim", "Oylik"], ["Karimov", "Bosh hisobchi", "7 500 000"],
                             ["Aliyeva", "Menejer", "5 200 000"], ["Иванов", "Водитель", "4 100 000"]]):
        for x, s in zip((60, 220, 400), row):
            c.drawString(x, 760 - i * 18, s)
    c.showPage()

    c.setFont("Sans", 12)
    c.drawString(60, 780, "MAXFIY-PAROL-7788 va oddiy matn")
    c.drawString(60, 740, "Ikkinchi satr")
    c.showPage()
    c.save()
    return out.getvalue()


def report_pdf():
    """To'q rangli sarlavha, oq yozuv, kulrang chiziqlar va ikki qavatli sarlavha."""
    out = io.BytesIO()
    c = canvas.Canvas(out, pagesize=(595, 842))
    rows = [["№", "Muassasa", "Ko'rsatkich", ""], ["", "", "Summa", "Ulush"]]
    rows += [[str(i), f"{i}-мактаб", f"{i} 500,50", f"{i}%"] for i in range(1, 9)]
    t = Table(rows, colWidths=[30, 220, 130, 90], rowHeights=20)
    t.setStyle([("FONT", (0, 0), (-1, -1), "Sans", 10), ("GRID", (0, 0), (-1, -1), .7, colors.HexColor("#bbbbbb")),
                ("BACKGROUND", (0, 0), (-1, 1), colors.HexColor("#1f4e79")), ("TEXTCOLOR", (0, 0), (-1, 1), colors.white),
                ("SPAN", (0, 0), (0, 1)), ("SPAN", (1, 0), (1, 1)), ("SPAN", (2, 0), (3, 0)),
                ("ALIGN", (0, 0), (-1, 1), "CENTER")])
    t.wrapOn(c, 500, 500)
    t.drawOn(c, 60, 500)
    c.save()
    return out.getvalue()


def scan_pdf(angle=1.3):
    """Birinchi sahifaning qiyshiq, shovqinli skaneri."""
    import numpy as np
    import pypdfium2 as pdfium
    img = pdfium.PdfDocument(invoice_pdf())[0].render(scale=200 / 72).to_pil().convert("L")
    img = img.rotate(angle, fillcolor=255, resample=3)
    a = np.asarray(img, np.int16) + np.random.default_rng(1).integers(-14, 15, (img.height, img.width))
    from PIL import Image
    img = Image.fromarray(a.clip(0, 255).astype("uint8"))
    out = io.BytesIO()
    img.save(out, "PDF", resolution=200)
    return out.getvalue()


@pytest.fixture(scope="session")
def invoice():
    return invoice_pdf()


@pytest.fixture(scope="session")
def scanned():
    return scan_pdf()
