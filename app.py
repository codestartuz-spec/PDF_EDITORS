"""PDF muharrir serveri - faqat Python'ning o'zi, qo'shimcha kutubxonasiz.

Server faqat sayt fayllarini tarqatadi. PDF'lar bu yerga umuman kelmaydi: POST/PUT so'rovlar
qabul qilinmaydi, yuklash manzili yo'q, diskka hech narsa yozilmaydi.

Kompyuterda:  python app.py            -> http://localhost:8000
Serverda:     gunicorn app:application  yoki cPanel (passenger_wsgi.py)
"""
import argparse
import mimetypes
import sys
import threading
import webbrowser
from email.utils import formatdate, parsedate_to_datetime
from pathlib import Path
from socketserver import ThreadingMixIn
from wsgiref.simple_server import WSGIRequestHandler, WSGIServer, make_server
from wsgiref.util import FileWrapper

WEB = Path(__file__).resolve().parent / "web"

TYPES = {".js": "text/javascript", ".mjs": "text/javascript", ".wasm": "application/wasm",
         ".css": "text/css", ".html": "text/html", ".json": "application/json", ".py": "text/plain",
         ".svg": "image/svg+xml", ".woff2": "font/woff2", ".ttf": "font/ttf",
         ".whl": "application/octet-stream", ".gz": "application/octet-stream"}

HEADERS = [
    # Brauzerga sahifadan boshqa manzilga ma'lumot yuborishni taqiqlaydi.
    ("Content-Security-Policy",
     "default-src 'self'; script-src 'self' 'wasm-unsafe-eval'; style-src 'self' 'unsafe-inline'; "
     "img-src 'self' blob: data:; font-src 'self'; connect-src 'self' data: blob:; worker-src 'self' blob:; "
     "object-src 'none'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'"),
    ("X-Content-Type-Options", "nosniff"),
    ("Referrer-Policy", "no-referrer"),
    ("X-Robots-Tag", "noindex, nofollow"),  # jamoa sayti: qidiruv tizimlariga tushmasin
]


def application(environ, start_response):
    def reply(status, text):
        body = text.encode()
        start_response(status, HEADERS + [("Content-Type", "text/plain; charset=utf-8"),
                                          ("Content-Length", str(len(body)))])
        return [body]

    method = environ["REQUEST_METHOD"]
    if method not in ("GET", "HEAD"):
        return reply("405 Method Not Allowed", "Bu server fayl qabul qilmaydi")
    try:
        # WSGI yo'lni latin-1 ko'rinishida beradi
        name = environ.get("PATH_INFO", "/").encode("latin-1").decode("utf-8").lstrip("/")
        path = (WEB / (name or "index.html")).resolve()
        found = path.is_relative_to(WEB) and path.is_file()
    except (ValueError, OSError):
        found = False
    if not found:
        return reply("404 Not Found", "Topilmadi")

    kind = TYPES.get(path.suffix) or mimetypes.guess_type(path.name)[0] or "application/octet-stream"
    if kind.startswith("text/") or kind == "application/json":
        kind += "; charset=utf-8"
    headers = HEADERS + [("Content-Type", kind), ("Vary", "Accept-Encoding")]
    packed = path.with_name(path.name + ".gz")
    if "gzip" in environ.get("HTTP_ACCEPT_ENCODING", "") and packed.is_file():
        path = packed
        headers.append(("Content-Encoding", "gzip"))

    stat = path.stat()
    # Kutubxonalar kam o'zgaradi: brauzer ularni bir hafta qayta so'ramaydi. Ro'yxat va belgilar
    # esa yangilanishi mumkin, shuning uchun ular har safar tekshiriladi.
    headers += [("Last-Modified", formatdate(stat.st_mtime, usegmt=True)),
                ("Cache-Control", "public, max-age=604800" if "vendor" in path.parts and not {".json", ".svg"} & set(path.suffixes) else "no-cache")]
    try:
        since = parsedate_to_datetime(environ["HTTP_IF_MODIFIED_SINCE"]).timestamp()
    except (KeyError, TypeError, ValueError):
        since = 0
    if int(stat.st_mtime) <= since:
        start_response("304 Not Modified", headers)
        return []
    start_response("200 OK", headers + [("Content-Length", str(stat.st_size))])
    if method == "HEAD":
        return []
    return environ.get("wsgi.file_wrapper", FileWrapper)(path.open("rb"), 1 << 16)


class Server(ThreadingMixIn, WSGIServer):
    daemon_threads = True
    request_queue_size = 128  # standart 5 ta: brauzer birdan ko'p fayl so'raganda yetmaydi
    allow_reuse_address = sys.platform != "win32"  # Windows'da band portni jimgina egallab olmaslik uchun


class Quiet(WSGIRequestHandler):
    def log_message(self, *args):
        pass


def main():
    parser = argparse.ArgumentParser(description="PDF muharrir")
    parser.add_argument("--port", type=int, default=8000)
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--no-browser", action="store_true")
    args = parser.parse_args()
    if not (WEB / "vendor" / "pyodide").is_dir():
        sys.exit("Kutubxonalar topilmadi. Avval ishga tushiring:  python tools/vendor.py")
    for port in range(args.port, args.port + 10):
        try:
            server = make_server(args.host, port, application, Server, Quiet)
            break
        except OSError:
            continue
    else:
        sys.exit(f"{args.port}-{args.port + 9} portlarning hammasi band")
    url = f"http://localhost:{port}"
    print(f"PDF muharrir ishlayapti: {url}\nTo'xtatish: Ctrl+C")
    if not args.no_browser:
        threading.Timer(.5, webbrowser.open, [url]).start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
