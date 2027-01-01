"""Skaner qilingan sahifani to'g'rilash va fonini tozalash."""
import numpy as np
from PIL import Image, ImageFilter


def skew(img):
    """Qiyalik burchagi (gradus). Satrlar gorizontal bo'lganda qatorlar yig'indisi eng notekis bo'ladi."""
    small = img.convert("L")
    small.thumbnail((1100, 1100))
    dark = 255 - np.asarray(small, np.uint8)
    dark = np.where(dark > 90, 255, 0).astype(np.uint8)
    edge = max(dark.shape) // 50       # skaner chetidagi qora hoshiya hisobga kirmaydi
    dark[:edge] = dark[-edge:] = 0
    dark[:, :edge] = dark[:, -edge:] = 0
    dark = Image.fromarray(dark)

    def score(angle):
        rows = np.asarray(dark.rotate(angle, Image.Resampling.BILINEAR), np.float32).sum(axis=1)
        return float(((rows[1:] - rows[:-1]) ** 2).sum())

    best = max(np.arange(-6, 6.01, .5), key=score)
    return float(max(np.arange(best - .4, best + .41, .1), key=score))


def straighten(img):
    angle = skew(img)
    if abs(angle) < .15:
        return img
    return img.rotate(angle, Image.Resampling.BICUBIC, fillcolor="white")


def whiten(img):
    """Qog'oz soyasi va sarg'ish fonni oqartiradi; siyoh, muhr va imzo rangi qoladi."""
    img = img.convert("RGB")
    # fon - har bir joy atrofidagi eng yorug' rang (yozuvlar yo'qolib, faqat qog'oz qoladi)
    k = max(img.width, img.height) / 200
    tiny = img.resize((max(round(img.width / k), 1), max(round(img.height / k), 1)), Image.Resampling.BOX)
    paper = tiny.filter(ImageFilter.MaxFilter(7)).filter(ImageFilter.GaussianBlur(4))
    # to'q bo'yalgan katta joylar (rasm, qora sarlavha) fon deb olinmaydi
    p = np.asarray(paper, np.float32)
    usual = np.median(p.reshape(-1, 3), axis=0)
    p = np.where((p.min(axis=2) < usual.min() * .72)[..., None], usual, p)
    paper = Image.fromarray(p.clip(1, 255).astype(np.uint8)).resize(img.size, Image.Resampling.BILINEAR)
    out = np.empty((img.height, img.width, 3), np.uint8)
    src, back = np.asarray(img), np.asarray(paper)
    for y in range(0, img.height, 256):    # bo'lib-bo'lib: xotira tejaladi
        v = src[y:y + 256].astype(np.float32) / back[y:y + 256]
        out[y:y + 256] = ((v - .12) / .76 * 255).clip(0, 255)
    return Image.fromarray(out)


def trim(img):
    """Chetdagi qora hoshiyani (qopqoq soyasi) oq qiladi."""
    a = np.array(img)
    dark = a.min(axis=2) < 110
    h, w = dark.shape
    for axis, size in ((0, w), (1, h)):
        full = dark.mean(axis=axis)
        for side in (1, -1):
            line, n = full[::side], 0
            while n < size * .06 and line[n] > .45:
                n += 1
            if n:
                n += max(size // 300, 2)
                cut = slice(0, n) if side == 1 else slice(size - n, size)
                a[(slice(None), cut) if axis == 0 else cut] = 255
    return Image.fromarray(a)
