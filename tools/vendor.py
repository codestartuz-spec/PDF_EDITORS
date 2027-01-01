"""Barcha bepul kutubxonalarni web/vendor/ papkasiga yuklab oladi.

Sayt tashqi CDN'ga murojaat qilmaydi: hamma narsa shu papkadan beriladi.
Ishga tushirish:  python tools/vendor.py
Har bir fayl rasmiy manbadan olinadi va nazorat yig'indisi (hash) tekshiriladi.
"""
import base64
import gzip
import hashlib
import io
import json
import shutil
import tarfile
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "web" / "vendor"

PYODIDE = "314.0.8"
PYODIDE_PACKAGES = ["numpy", "pillow", "fonttools"]
WHEELS = [
    ("pypdfium2", "5.16.1", "pyemscripten_2026_0_wasm32"),
    ("xlsxwriter", "3.3.8", "none-any"),
    ("pypdf", "7.4.2", "none-any"),
]
LANGS = ["uzb", "uzb_cyrl", "rus", "eng"]
FONTS_URL = ("https://github.com/liberationfonts/liberation-fonts/files/"
             "7261482/liberation-fonts-ttf-2.1.5.tar.gz")
FONTS_SHA256 = "7191c669bf38899f73a2094ed00f7b800553364f90e2637010a69c0e268f25d0"
ICONS = """file-plus-2 files pencil table-2 undo-2 redo-2 download rotate-cw rotate-ccw trash-2
copy scissors file-output image signature eraser highlighter type text-cursor-input mouse-pointer-2
crop square-dashed-mouse-pointer zoom-in zoom-out chevron-left chevron-right check x scan-text
shield-check file-image plus lock triangle-alert bold italic loader-circle maximize upload
align-left circle-help move""".split()


def fetch(url):
    for attempt in range(4):
        try:
            with urllib.request.urlopen(url, timeout=90) as r:
                return r.read()
        except OSError:
            if attempt == 3:
                raise
            time.sleep(2 ** attempt)


def check(data, algo, expected, what):
    got = hashlib.new(algo, data)
    if expected not in (got.hexdigest(), base64.b64encode(got.digest()).decode()):
        raise SystemExit(f"XATO: {what} nazorat yig'indisi mos kelmadi ({got.hexdigest()})")
    return data


def write(path, data):
    path = OUT / path
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)


def npm(name, version):
    """npm paketini ochib, {fayl nomi: baytlar} qaytaradi."""
    meta = json.loads(fetch(f"https://registry.npmjs.org/{name}/{version}"))
    algo, digest = meta["dist"]["integrity"].split("-", 1)
    data = check(fetch(meta["dist"]["tarball"]), algo, digest, name)
    with tarfile.open(fileobj=io.BytesIO(data)) as tar:
        return {m.name.split("/", 1)[1]: tar.extractfile(m).read() for m in tar if m.isfile()}


def get_pyodide():
    files = npm("pyodide", PYODIDE)
    for name in ("pyodide.mjs", "pyodide.asm.mjs", "pyodide.asm.js", "pyodide.asm.wasm",
                 "python_stdlib.zip", "pyodide-lock.json"):
        if name in files:
            write(f"pyodide/{name}", files[name])
    lock = json.loads(files["pyodide-lock.json"])["packages"]
    for name in PYODIDE_PACKAGES:
        p = lock[name]
        url = f"https://cdn.jsdelivr.net/pyodide/v{PYODIDE}/full/{p['file_name']}"
        write(f"pyodide/{p['file_name']}", check(fetch(url), "sha256", p["sha256"], name))


def get_wheel(spec):
    name, version, tag = spec
    meta = json.loads(fetch(f"https://pypi.org/pypi/{name}/{version}/json"))
    u = next(u for u in meta["urls"] if tag in u["filename"])
    write(f"wheels/{u['filename']}", check(fetch(u["url"]), "sha256", u["digests"]["sha256"], name))
    return u["filename"]


def get_tesseract():
    files = npm("tesseract.js", "7.0.0")
    for name in ("tesseract.esm.min.js", "worker.min.js"):
        write(f"tesseract/{name}", files[f"dist/{name}"])
    core = json.loads(files["package.json"])["dependencies"]["tesseract.js-core"].lstrip("^~")
    for name, data in npm("tesseract.js-core", core).items():
        # Faqat LSTM modeli kerak; .wasm.js fayllar wasm'ni o'z ichida saqlaydi.
        if name.endswith("lstm.wasm.js"):
            write(f"tesseract/core/{name}", data)


def get_lang(lang):
    files = npm(f"@tesseract.js-data/{lang}", "1.0.0")
    name = next(n for n in sorted(files) if "best_int" in n and n.endswith(".traineddata.gz"))
    write(f"tesseract/lang/{lang}.traineddata.gz", files[name])


def get_fonts():
    data = check(fetch(FONTS_URL), "sha256", FONTS_SHA256, "Liberation fonts")
    with tarfile.open(fileobj=io.BytesIO(data)) as tar:
        for m in tar:
            name = m.name.split("/")[-1]
            if name.endswith(".ttf") or name == "LICENSE":
                write(f"fonts/{name}", tar.extractfile(m).read())


def get_ui():
    for name, data in npm("@fontsource-variable/onest", "5.2.8").items():
        if name.startswith("files/") and "wght-normal" in name:
            write(f"ui/{name.split('/')[-1]}", data)
    files = npm("lucide-static", "0.544.0")
    symbols = []
    for icon in ICONS:
        svg = files[f"icons/{icon}.svg"].decode()
        body = svg[svg.index(">", svg.index("<svg")) + 1:svg.rindex("</svg>")]
        symbols.append(f'<symbol id="{icon}" viewBox="0 0 24 24">{" ".join(body.split())}</symbol>')
    write("ui/icons.svg", ('<svg xmlns="http://www.w3.org/2000/svg">' + "".join(symbols) + "</svg>").encode())


def compress(path):
    """Serverda protsessor sarflamaslik uchun oldindan siqib qo'yiladi."""
    data = path.read_bytes()
    packed = gzip.compress(data, 9, mtime=0)
    if len(packed) < len(data) * 0.9:
        path.with_name(path.name + ".gz").write_bytes(packed)


def main():
    if OUT.exists():
        shutil.rmtree(OUT)
    with ThreadPoolExecutor(8) as pool:
        jobs = [pool.submit(f) for f in (get_pyodide, get_tesseract, get_fonts, get_ui)]
        jobs += [pool.submit(get_lang, lang) for lang in LANGS]
        wheels = [pool.submit(get_wheel, w) for w in WHEELS]
        for j in jobs:
            j.result()
        names = {w[0]: j.result() for w, j in zip(WHEELS, wheels)}
        write("wheels/index.json", json.dumps(names).encode())
        list(pool.map(compress, [p for p in OUT.rglob("*")
                                 if p.suffix in (".js", ".mjs", ".wasm", ".json", ".ttf", ".svg")]))
    total = sum(p.stat().st_size for p in OUT.rglob("*") if p.is_file())
    print(f"Tayyor: {OUT}  ({total / 1e6:.0f} MB)")


if __name__ == "__main__":
    main()
