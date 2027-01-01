"""Skaner qilingan sahifani OCR'dan oldin to'g'rilash."""
import numpy as np
from PIL import Image


def skew(img):
    """Qiyalik burchagi (gradus). Satrlar gorizontal bo'lganda qatorlar yig'indisi eng notekis bo'ladi."""
    small = img.copy()
    small.thumbnail((900, 900))
    dark = 255 - np.asarray(small, np.uint8)
    dark = Image.fromarray(np.where(dark > 90, 255, 0).astype(np.uint8))

    def score(angle):
        rows = np.asarray(dark.rotate(angle, Image.Resampling.BILINEAR), np.float32).sum(axis=1)
        return float(((rows[1:] - rows[:-1]) ** 2).sum())

    best = max(np.arange(-4, 4.01, .5), key=score)
    return float(max(np.arange(best - .4, best + .41, .1), key=score))


def straighten(img):
    angle = skew(img)
    if abs(angle) < .15:
        return img
    return img.rotate(angle, Image.Resampling.BICUBIC, fillcolor=255)
