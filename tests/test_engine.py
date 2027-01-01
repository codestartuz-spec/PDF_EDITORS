import io
import json

import engine
import numpy as np
import openpyxl
import pypdf
import pypdfium2 as pdfium
import pytest
from conftest import INVOICE
from PIL import Image

NEW = {"family": "sans", "bold": False, "italic": False, "size": 12, "color": "#000000"}


def page(doc, i, rot=0, edits=(), **kw):
    return {"doc": doc, "page": i, "rot": rot, "edits": list(edits), **kw}


def build(plan):
    data = bytes(engine.build(json.dumps(plan)))
    return data, pypdf.PdfReader(io.BytesIO(data))


def line(doc, i, text):
    return next(l for l in json.loads(engine.lines(doc, i)) if text in l["text"])


@pytest.fixture(autouse=True)
def docs(invoice):
    engine.DOCS.clear()
    engine.redact._cache.clear()
    assert len(json.loads(engine.open_pdf("a", invoice))["pages"]) == 3


def test_order_rotate_split_duplicate(invoice):
    _, r = build([page("a", 2, 90), page("a", 0)])
    assert len(r.pages) == 2 and r.pages[0].rotation == 90
    assert "MAXFIY" in r.pages[0].extract_text() and "Hisob" in r.pages[1].extract_text()
    _, r = build([page("a", 1), page("a", 2), page("a", 0)])
    assert "MAXFIY" in r.pages[1].extract_text()
    e = {"type": "text", "text": "FAQAT BIRIDA", "cx": 300, "cy": 400, "w": 100, "h": 14.4, "angle": 0, **NEW}
    _, r = build([page("a", 2), page("a", 2, edits=[e])])
    assert "BIRIDA" not in r.pages[0].extract_text() and "BIRIDA" in r.pages[1].extract_text()


def test_split_drops_other_pages():
    data, _ = build([page("a", 0)])
    whole, _ = build([page("a", i) for i in range(3)])
    assert len(data) < len(whole)


def test_merge_with_image_and_blank():
    img = io.BytesIO()
    Image.new("RGB", (300, 200), "red").save(img, "PNG")
    engine.open_image("i", img.getvalue())
    engine.open_blank("b", 595, 842)
    _, r = build([page("a", 0), page("i", 0), page("b", 0), page("a", 1)])
    assert len(r.pages) == 4 and "Karimov" in r.pages[3].extract_text()
    assert round(r.pages[1].mediabox.width) == 842


@pytest.mark.parametrize("keep,text", [(True, "Hisob-faktura 521"), (False, "Oʻzgargan Ўзгарган №77")])
def test_retext(keep, text):
    l = line("a", 0, "Hisob")
    assert l["bold"] and abs(l["size"] - 16) < .1 and l["family"] == "sans"
    data, r = build([page("a", 0, edits=[{**l, "type": "retext", "id": "r", "text": text, "keepFont": keep}])])
    out = r.pages[0].extract_text()
    assert text in out and "125" not in out and "Buyurtmachi" in out
    if keep:
        assert len(data) < 60_000


@pytest.mark.parametrize("rot", [0, 90])
def test_partial_erase_really_removes(rot):
    l = line("a", 2, "MAXFIY")
    x, y = l["box"][0], l["box"][1]
    e = {"type": "erase", "x": x - 2, "y": y - 2, "w": 130, "h": 16, "color": "#000000"}
    data, r = build([page("a", 2, rot, [e])])
    out = r.pages[0].extract_text()
    assert "MAXFIY" not in out and "7788" not in out
    assert "oddiy matn" in out and "Ikkinchi satr" in out
    assert not r.pages[0].images  # rasmga aylantirilmagan, sifat saqlangan
    secret = {c.encode("utf-16-be") for c in ("MAXFIY",)} | {b"MAXFIY"}
    streams = 0
    for n in range(1, r.trailer["/Size"]):
        obj = r.get_object(n)
        if hasattr(obj, "get_data"):
            streams += 1
            assert not any(k in obj.get_data() for k in secret)
    assert streams


def test_erase_on_scan_changes_pixels(scanned):
    engine.open_pdf("s", scanned)
    e = {"type": "erase", "x": 100, "y": 100, "w": 200, "h": 100, "color": "#ffffff"}
    _, r = build([page("s", 0, edits=[e])])
    assert len(r.pages[0].images) == 1
    img = np.asarray(r.pages[0].images[0].image.convert("L"))
    k = img.shape[1] / 595
    assert img[int(105 * k):int(195 * k), int(105 * k):int(295 * k)].min() > 245


def test_hidden_text_layers_name_their_font(scanned):
    """Brauzerda shrift fayli oldindan yuklanadi, shuning uchun ro'yxatda bo'lishi shart."""
    engine.open_pdf("s", scanned)
    words = [{"t": "Қидирув", "x0": 60, "y0": 50, "x1": 120, "y1": 62}]
    ocr = [page("s", 0, words=words)]
    wipe = [page("a", 0, edits=[{"type": "erase", "x": 0, "y": 0, "w": 9, "h": 9, "color": "#ffffff"}])]
    for plan in (ocr, wipe):
        assert json.loads(engine.fonts_needed(json.dumps(plan))) == ["LiberationSans-Regular.ttf"]
    _, r = build(ocr)
    assert "Қидирув" in r.pages[0].extract_text()


def test_overlay_positions_rotated_and_cropped():
    e = {"type": "text", "text": "YUQORI", "cx": 100, "cy": 100, "w": 50, "h": 14.4, "angle": -90, **NEW}
    img = io.BytesIO()
    Image.new("RGBA", (10, 10), (0, 0, 255, 255)).save(img, "PNG")
    engine.add_asset("p", img.getvalue())
    pic = {"type": "image", "src": "p", "cx": 200, "cy": 300, "w": 40, "h": 20, "angle": 0}
    data, r = build([page("a", 1, 90, [e, pic], crop=[50, 50, 400, 400])])
    p = pdfium.PdfDocument(data)[0]
    assert p.get_size() == (400, 400)
    px = p.render(scale=1, rotation=270).to_pil().convert("RGB")
    assert px.getpixel((150, 250)) == (0, 0, 255) and px.getpixel((150, 265)) == (255, 255, 255)
    assert "YUQORI" in r.pages[0].extract_text()


def test_transparent_image_and_highlight_keep_text_visible():
    img = io.BytesIO()
    Image.new("RGBA", (10, 10), (0, 0, 0, 0)).save(img, "PNG")
    engine.add_asset("t", img.getvalue())
    l = line("a", 2, "Ikkinchi")
    x0, y0, x1, y1 = l["box"]
    data, _ = build([page("a", 2, edits=[
        {"type": "image", "src": "t", "cx": 100, "cy": 102, "w": 80, "h": 40, "angle": 0},
        {"type": "highlight", "x": x0, "y": y0, "w": x1 - x0, "h": y1 - y0, "color": "#ffe600"}])])
    px = np.asarray(pdfium.PdfDocument(data)[0].render(scale=2).to_pil().convert("RGB"))
    area = px[int(y0 * 2):int(y1 * 2), int(x0 * 2):int(x1 * 2)]
    assert area.min() < 60 and (area == (255, 230, 0)).all(axis=2).any()


def test_unbalanced_content_matrix():
    """Ba'zi dasturlar sahifa oxirida koordinatani tiklamaydi; qo'shilgan narsa joyidan siljimasin."""
    w = pypdf.PdfWriter()
    p = w.add_blank_page(200, 200)
    s = pypdf.generic.DecodedStreamObject()
    s.set_data(b"0.1 0 0 0.1 50 50 cm 1 0 0 rg 0 0 100 100 re f")
    p[pypdf.generic.NameObject("/Contents")] = w._add_object(s)
    b = io.BytesIO()
    w.write(b)
    engine.open_pdf("u", b.getvalue())
    data, _ = build([page("u", 0, edits=[{"type": "highlight", "x": 100, "y": 20, "w": 50, "h": 50, "color": "#00ff00"}])])
    px = pdfium.PdfDocument(data)[0].render(scale=1).to_pil().convert("RGB")
    assert px.getpixel((125, 45)) == (0, 255, 0) and px.getpixel((55, 145)) == (255, 0, 0)


def test_password(invoice):
    w = pypdf.PdfWriter(clone_from=io.BytesIO(invoice))
    w.encrypt("sir", algorithm="RC4-128")
    b = io.BytesIO()
    w.write(b)
    assert json.loads(engine.open_pdf("x", b.getvalue()))["error"] == "password"
    assert json.loads(engine.open_pdf("x", b.getvalue(), "sir"))["pages"]
    assert json.loads(engine.open_pdf("y", b"salom"))["error"] == "broken"
    _, r = build([page("x", 0)])
    assert not r.is_encrypted


def cells(block):
    return [[c["t"] for c in row] for row in block["rows"]]


def test_ruled_table():
    info = json.loads(engine.prepare(json.dumps([page("a", 0), page("a", 1)])))
    assert [i["scan"] for i in info] == [False, False]
    blocks = json.loads(engine.extract(0))
    table = [b for b in blocks if b["kind"] == "table"]
    assert len(table) == 1
    got = cells(table[0])
    assert got[:4] == INVOICE[:4] and got[4] == ["Jami", "1 750 050,00"]
    assert table[0]["rows"][4][0]["cs"] == 4


def test_dark_header_with_merged_cells():
    from conftest import report_pdf
    engine.open_pdf("r", report_pdf())
    engine.prepare(json.dumps([page("r", 0)]))
    blocks = json.loads(engine.extract(0))
    assert len(blocks) == 1
    assert cells(blocks[0])[:3] == [["№", "Muassasa", "Ko'rsatkich"], ["Summa", "Ulush"], ["1", "1-мактаб", "1 500,50", "1%"]]


def test_borderless_table():
    engine.prepare(json.dumps([page("a", 1)]))
    blocks = json.loads(engine.extract(0))
    assert len(blocks) == 1 and blocks[0]["kind"] == "table"
    assert cells(blocks[0])[1] == ["Karimov", "Bosh hisobchi", "7 500 000"]


def test_scan_is_detected_straightened_and_gridded(scanned):
    import scan
    import tables
    engine.open_pdf("s", scanned)
    assert json.loads(engine.prepare(json.dumps([page("s", 0)])))[0]["scan"]
    img = Image.open(io.BytesIO(engine.page_png(0, 300, True)))
    assert abs(scan.skew(img)) < .2
    half = img.resize((img.width // 2, img.height // 2), Image.Resampling.BOX)
    z = half.width / 595
    px = np.asarray(half)
    found = tables.grids(tables.rules(px, z, (150, 190)), tables.rules(px.T, z, (150, 190)))
    assert len(found) == 1 and len(found[0]["xs"]) == 6 and len(found[0]["ys"]) == 6


def test_xlsx():
    rows = [[{"t": "STIR"}, {"t": "Summa"}], [{"t": "301234567"}, {"t": "1 750 050,00"}],
            [{"t": "=1+1"}, {"t": "12,5%"}], [{"t": "Jami", "cs": 2}]]
    data = engine.xlsx(json.dumps([{"name": "1/bet", "blocks": [{"kind": "table", "rows": rows}]}]))
    ws = openpyxl.load_workbook(io.BytesIO(data)).active
    assert ws["A2"].value == "301234567" and ws["B2"].value == 1750050 and ws["B3"].value == .125
    assert ws["A3"].data_type == "s" and "A4:B4" in str(ws.merged_cells.ranges)


@pytest.mark.parametrize("text,value", [
    ("45 000,00", 45000), ("2500,5", 2500.5), ("1,234,567.89", 1234567.89), ("-12", -12), ("0,125", .125),
    ("1,234", None), ("007", None), ("20208000900100001010", None), ("01.02.2026", None), ("998901234567", None), ("A4", None)])
def test_number(text, value):
    import sheets
    got = sheets.number(text)
    assert (got and got[0]) == value


# ---------------------------------------------------------------- surish va kattalashtirish

def pixels(data, i=0, scale=2):
    return np.asarray(pdfium.PdfDocument(data)[i].render(scale=scale).to_pil().convert("RGB"), np.int16)


@pytest.fixture
def excel():
    from excel_like import excel_pdf
    engine.open_pdf("e", excel_pdf())
    return excel_pdf()


TABLE = (60, 155, 460, 465)  # excel_like jadvali, local koordinatada


def pick(x, y, w=0, h=0, edits=()):
    return json.loads(engine.pick("e", 0, json.dumps(list(edits)), x, y, w, h))


def test_editing_keeps_gradients_and_the_rest_untouched(excel):
    l = line("e", 0, "Sarlavha")
    data, r = build([page("e", 0, edits=[{**l, "type": "retext", "id": "r", "text": "Yangi sarlavha", "keepFont": True}])])
    assert "Yangi sarlavha" in r.pages[0].extract_text()
    a, b = pixels(excel), pixels(data)
    assert np.abs(a[250:] - b[250:]).max() < 12


@pytest.mark.parametrize("how", ["click", "drag"])
def test_move_whole_table(excel, how):
    got = pick(230, 300) if how == "click" else pick(50, 145, 420, 330)
    assert np.allclose(got["box"], (60, 155, 400, 310), atol=2)
    x, y, w, h = got["box"]
    move = {"type": "move", "id": "m", **got, "x": x + 300, "y": y + 40, "w": w, "h": h}
    data, r = build([page("e", 0, edits=[move])])
    a, b = pixels(excel), pixels(data)
    x0, y0, x1, y1 = (v * 2 for v in TABLE)
    old, new = a[y0 - 4:y1 + 4, x0 - 4:x1 + 4], b[y0 + 76:y1 + 84, x0 + 596:x1 + 604]
    assert (np.abs(old - new).max(axis=2) > 40).mean() < .002     # chiziq, fon, gradient va matn birga ko'chgan
    assert b[y0 - 4:y1 + 4, x0 - 4:590].min() > 240                # eski joyi bo'sh
    assert np.abs(a[:290, :] - b[:290, :]).max() < 12              # sarlavhalar joyida
    assert "Viloyat 12 HETK" in r.pages[0].extract_text()


def test_scale_then_edit_inside_moved_table(excel):
    got = pick(230, 300)
    x, y, w, h = got["box"]
    move = {"type": "move", "id": "m", **got, "x": 20, "y": 100, "w": w / 2, "h": h / 2}
    again = pick(100, 200, edits=[move])
    assert np.allclose(again["box"], (20, 100, w / 2, h / 2), atol=1.5) and set(again["objs"]) == set(got["objs"])
    l = line("e", 0, "Viloyat 12")
    for keep, text in ((True, "Viloyat 11 HETK"), (False, "Ғиждувон")):
        _, r = build([page("e", 0, edits=[move, {**l, "type": "retext", "id": "r", "text": text, "keepFont": keep}])])
        seen = []
        r.pages[0].extract_text(visitor_text=lambda t, cm, tm, f, s: seen.append(t))
        out = pdfium.PdfDocument(build([page("e", 0, edits=[move, {**l, "type": "retext", "id": "r", "text": text, "keepFont": keep}])])[0])
        from page import read_words
        word = next(v for v in read_words(out[0]) if v["t"] == (text if not keep else "11") and v["y0"] > 235)
        assert word["x0"] < 60 and word["size"] == pytest.approx(5, abs=.2)
        assert "Viloyat 12" not in r.pages[0].extract_text()


def test_drag_and_resize_a_line_in_its_own_font(excel):
    from page import read_words
    l = line("e", 0, "DINAMIKA")
    e = {**l, "type": "retext", "id": "r", "orig": l["text"], "keepFont": True, "ox": l["x"], "oy": l["y"],
         "osize": l["size"], "x": 100, "y": 120, "size": l["size"] * 2}
    data, _ = build([page("e", 0, edits=[e])])
    w = next(v for v in read_words(pdfium.PdfDocument(data)[0]) if v["t"] == "DINAMIKA")
    assert w["size"] == pytest.approx(32) and w["x0"] == pytest.approx(102, abs=2) and w["y1"] == pytest.approx(120, abs=1)
    red = pixels(data)[190:242, 200:520]
    assert ((red[..., 0] > 200) & (red[..., 1] < 60)).any()


def test_delete_block_and_pick_nothing(excel, scanned):
    got = pick(230, 300)
    x, y, w, h = got["box"]
    _, r = build([page("e", 0, edits=[{"type": "move", "id": "m", **got, "x": x, "y": y, "w": w, "h": h, "gone": True}])])
    text = r.pages[0].extract_text()
    assert "Viloyat" not in text and "izoh" in text
    assert pick(700, 500)["objs"] == []
    engine.open_pdf("s", scanned)
    assert json.loads(engine.pick("s", 0, "[]", 100, 100, 200, 50)) == {"objs": [], "image": True}


def test_form_xobject_and_shared_text_position():
    """Ichki shakldagi va bir-biriga bog'liq o'rinli matnlar."""
    w = pypdf.PdfWriter()
    p = w.add_blank_page(300, 200)
    G = pypdf.generic
    font = G.DictionaryObject({G.NameObject("/Type"): G.NameObject("/Font"), G.NameObject("/Subtype"): G.NameObject("/Type1"),
                               G.NameObject("/BaseFont"): G.NameObject("/Helvetica")})
    res = G.DictionaryObject({G.NameObject("/Font"): G.DictionaryObject({G.NameObject("/F"): w._add_object(font)})})
    form = G.DecodedStreamObject()
    form.update({G.NameObject("/Type"): G.NameObject("/XObject"), G.NameObject("/Subtype"): G.NameObject("/Form"),
                 G.NameObject("/BBox"): G.ArrayObject([G.NumberObject(v) for v in (0, 0, 300, 200)]),
                 G.NameObject("/Matrix"): G.ArrayObject([G.FloatObject(v) for v in (.5, 0, 0, .5, 20, 30)]),
                 G.NameObject("/Resources"): res})
    form.set_data(b"BT /F 20 Tf 90 Tz 3 Ts 14 TL 10 300 Td (Bir ) Tj (Ikki ) Tj (Uch) Tj T* (Tort) Tj 0 -30 Td (Besh) ' ET")
    p[G.NameObject("/Resources")] = G.DictionaryObject({G.NameObject("/XObject"): G.DictionaryObject({G.NameObject("/X"): w._add_object(form)})})
    s = G.DecodedStreamObject()
    s.set_data(b"q 1.2 0 0 1.2 0 0 cm /X Do Q")
    p[G.NameObject("/Contents")] = w._add_object(s)
    b = io.BytesIO()
    w.write(b)
    engine.open_pdf("f", b.getvalue())
    from content import Content
    doc = Content(b.getvalue())
    assert [l.kind for l in doc.leaves] == ["text"] * 5
    ref = pixels(b.getvalue())
    for hide in range(5):
        two = pixels(doc.save([(lambda n: n != hide, None), (lambda n: n == hide, (1, 0, 0, 1, 0, 0), False)]))
        assert np.abs(ref - two).max() < 60


# ---------------------------------------------------------------- boshqa sahifaga ko'chirish

def test_lift_table_to_another_page_keeps_text_and_gradients(excel):
    got = pick(230, 300)
    png, x, y, w, h = engine.lift("e", 0, "[]", json.dumps(got["objs"]), *got["box"], "piece")
    assert np.allclose((x, y, w, h), got["box"], atol=2.5)
    assert Image.open(io.BytesIO(png)).getchannel("A").getextrema()[0] == 0
    gone = {"type": "move", "id": "m", **got, "x": x, "y": y, "w": w, "h": h, "gone": True}
    put = {"type": "image", "id": "i", "src": "piece", "cx": x + w / 2, "cy": y + h / 2, "w": w, "h": h, "angle": 0}
    engine.open_blank("blank", 842, 595)
    data, r = build([page("e", 0, edits=[gone]), page("blank", 0, edits=[put])])
    assert "Viloyat" not in r.pages[0].extract_text() and "Viloyat 12 HETK" in r.pages[1].extract_text()
    assert "DINAMIKA" not in r.pages[1].extract_text()
    a, b = pixels(excel), pixels(data, 1)
    x0, y0, x1, y1 = (v * 2 for v in TABLE)
    assert (np.abs(a[y0 - 4:y1 + 4, x0 - 4:x1 + 4] - b[y0 - 4:y1 + 4, x0 - 4:x1 + 4]).max(axis=2) > 40).mean() < .01
    # burilgan holda
    data, _ = build([page("blank", 0, edits=[{**put, "angle": 90}])])
    assert (pixels(data)[..., 0] < 250).sum() > 1000


def test_lifted_piece_has_no_other_or_erased_text(excel):
    got = pick(230, 300)
    l = line("e", 0, "Viloyat 3 HETK")
    b = l["box"]
    erase = {"type": "erase", "id": "x", "x": b[0] - 1, "y": b[1] - 1, "w": b[2] - b[0] + 2, "h": b[3] - b[1] + 2, "color": "#ffffff"}
    engine.lift("e", 0, json.dumps([erase]), json.dumps(got["objs"]), *got["box"], "piece")
    text = pypdf.PdfReader(io.BytesIO(engine.ASSETS["piece"])).pages[0].extract_text()
    assert "Viloyat 4 HETK" in text and "Viloyat 3 HETK" not in text and "DINAMIKA" not in text


def test_removed_image_leaves_the_file():
    from reportlab.lib.utils import ImageReader
    from reportlab.pdfgen import canvas
    out = io.BytesIO()
    c = canvas.Canvas(out, pagesize=(400, 400))
    c.drawImage(ImageReader(Image.new("RGB", (50, 50), "red")), 20, 300, 50, 50)
    c.drawImage(ImageReader(Image.new("RGB", (40, 40), "blue")), 200, 100, 50, 50)
    c.save()
    engine.open_pdf("p", out.getvalue())
    _, r = build([page("p", 0, edits=[{"type": "erase", "id": "x", "x": 10, "y": 40, "w": 80, "h": 80, "color": "#ffffff"}])])
    assert [i.image.size for i in r.pages[0].images] == [(40, 40)]


def test_pick_follows_a_dragged_line(excel):
    l = line("e", 0, "DINAMIKA")
    e = {**l, "type": "retext", "id": "r", "orig": l["text"], "keepFont": True, "ox": l["x"], "oy": l["y"],
         "osize": l["size"], "x": 600, "y": 520}
    assert pick(610, 515, edits=[e])["objs"] == l["objs"]
    assert pick((l["box"][0] + l["box"][2]) / 2, (l["box"][1] + l["box"][3]) / 2, edits=[e])["objs"] == []


def test_snip_includes_overlays_and_turns():
    e = {"type": "highlight", "id": "h", "x": 300, "y": 400, "w": 50, "h": 20, "color": "#ff0000"}
    a = Image.open(io.BytesIO(engine.snip("a", 0, json.dumps([e]), 300, 400, 50, 20, "PNG", 90, True)))
    assert a.height > a.width and a.getpixel((a.width // 2, a.height // 2)) == (255, 0, 0)
    b = Image.open(io.BytesIO(engine.snip("a", 0, json.dumps([e]), 300, 400, 50, 20, "JPEG")))
    assert b.format == "JPEG" and min(b.getpixel((20, 20))) > 250


def test_dashed_table_with_bars_is_one_table(excel):
    engine.prepare(json.dumps([page("e", 0)]))
    tables = [b for b in json.loads(engine.extract(0)) if b["kind"] == "table"]
    assert len(tables) == 1
    got = cells(tables[0])
    assert got[0] == ["Hudud nomi", "Jami soni", "Online", "Ulush"]
    assert got[12] == ["Viloyat 12 HETK", "13525", "6995", "12"] and len(got) == 13


# ---------------------------------------------------------------- Word, skaner va hajm

def word_text(data):
    import re
    import zipfile
    xml = zipfile.ZipFile(io.BytesIO(data)).read("word/document.xml").decode()
    return xml, [re.sub("<[^>]+>", "", p) for p in re.findall("<w:p>.*?</w:p>", xml)]


def test_word_has_real_table_edits_and_styles():
    engine.prepare(json.dumps([page("a", i) for i in range(3)]))
    blocks = [json.loads(engine.extract(i, None, 300, f"k/{i}")) for i in range(3)]
    cell = next(c for b in blocks[0] for row in b["rows"] for c in row if c["t"] == "Ручка шариковая")
    engine.word_page("k/0", json.dumps([{"w": cell["w"], "t": "Қалам <yangi> & arzon"}]))
    engine.word_page("k/1")
    engine.word_page("k/2")
    xml, lines = word_text(engine.word_file(json.dumps(["k/0", "k/1", "k/2"])))
    assert xml.count("<w:tbl>") == 2 and xml.count("<w:sectPr>") == 3
    assert "Қалам &lt;yangi&gt; &amp; arzon" in lines and "Ручка шариковая" not in xml
    assert '<w:gridSpan w:val="4"/>' in xml and 'w:fill="D3D3D3"' in xml
    assert any("MAXFIY-PAROL-7788 va oddiy matn" in l for l in lines)
    from xml.dom import minidom
    minidom.parseString(xml)
    engine.word_page("k/0", "[]", True)
    xml, _ = word_text(engine.word_file(json.dumps(["k/0"])))
    assert "<w:tbl>" not in xml and xml.count("<wp:anchor") == 1


def test_word_from_scan_words(scanned):
    """OCR o'rniga asl sahifadagi so'zlar beriladi: o'lcham va jadval rasmdan topiladi."""
    from page import read_words
    flat = __import__("conftest").scan_pdf(0)
    engine.open_pdf("s", flat)
    engine.prepare(json.dumps([page("s", 0)]))
    engine.page_png(0, 300, True)
    k = 300 / 72
    words = [{"t": w["t"], "c": 90, **{n: w[n] * k for n in ("x0", "y0", "x1", "y1")}} for w in read_words(engine.DOCS["a"]["pdf"][0])]
    engine.extract(0, json.dumps(words), 300, "s/0")
    engine.word_page("s/0")
    xml, lines = word_text(engine.word_file('["s/0"]'))
    assert "Hisob-faktura 125" in lines and xml.count("<w:tbl>") == 1 and "Arial" in xml
    import re
    sizes = [int(v) / 2 for v in re.findall(r'<w:sz w:val="(\d+)"/><w:szCs w:val="\d+"/></w:rPr><w:t', xml)]
    assert 15 <= sizes[0] <= 17 and 9 <= sorted(sizes)[len(sizes) // 2] <= 11


def test_improve_straightens_and_whitens(scanned):
    import scan
    engine.open_pdf("s", scanned)
    got = json.loads(engine.improve("s", 0, "s2"))
    assert abs(got["angle"] + 1.3) < .25
    img = engine.DOCS["s2"]["pdf"][0].render(scale=2).to_pil().convert("RGB")
    assert abs(scan.skew(img)) < .2
    a = np.asarray(img)
    assert (a.min(axis=2) > 250).mean() > .85 and a.min() < 40


def test_ocr_layer_follows_rotation_and_skips_erased(scanned):
    engine.open_pdf("s", scanned)
    words = [{"t": "salom", "x0": 50, "y0": 60, "x1": 100, "y1": 75}, {"t": "maxfiy", "x0": 200, "y0": 300, "x1": 260, "y1": 315}]
    erase = {"type": "erase", "id": "e", "x": 190, "y": 290, "w": 90, "h": 40, "color": "#ffffff"}
    data, r = build([page("s", 0, 90, [erase], words=words, wrot=0, crop=[20, 20, 400, 500])])
    text = r.pages[0].extract_text()
    assert "salom" in text and "maxfiy" not in text
    from page import read_words
    w = read_words(pdfium.PdfDocument(data)[0])[0]
    assert abs(w["x0"] - 30) < 3 and abs(w["y0"] - 42) < 6


def test_ocr_words_stay_apart(scanned):
    """So'zlar orasi tor bo'lsa ham qidiruvda bo'sh joy saqlanadi."""
    engine.open_pdf("s", scanned)
    words = [{"t": "KAFOLAT", "x0": 50, "y0": 60, "x1": 110, "y1": 76}, {"t": "XATI", "x0": 112, "y0": 60, "x1": 145, "y1": 76}]
    data, _ = build([page("s", 0, words=words, wrot=0)])
    assert pdfium.PdfDocument(data)[0].get_textpage().search("KAFOLAT XATI").get_next()


def test_shrink_keeps_text_and_look(excel):
    noisy = Image.fromarray(np.random.default_rng(2).integers(0, 255, (1500, 1500, 3), np.uint8)).resize((2400, 2400))
    b = io.BytesIO()
    noisy.save(b, "PNG")
    engine.add_asset("big", b.getvalue())
    put = {"type": "image", "id": "i", "src": "big", "cx": 700, "cy": 100, "w": 100, "h": 100, "angle": 0}
    plan = json.dumps([page("e", 0, edits=[put]), page("a", 0)])
    full, small = engine.build(plan), engine.build(plan, "small")
    assert len(small) < len(full) / 10
    assert "Viloyat 12 HETK" in pypdf.PdfReader(io.BytesIO(small)).pages[0].extract_text()
    a, c = pixels(full), pixels(small)
    assert np.abs(a[300:] - c[300:]).max() < 12
