"""Image clean-up before OCR: grayscale, size by pixel width, deskew, watermark suppression.

Deskew: the angle (within ±15°) that makes the horizontal projection of *text-sized*
dark components sharpest. Large components (a diagonal 'DUPLICATE' stamp) are removed
from the estimate so the watermark cannot pull the angle.

Watermark suppression: stamps and watermarks are printed lighter than the text, so a
local (adaptive) threshold keeps the darker strokes and drops the light grey.
"""

from __future__ import annotations

import cv2
import numpy as np
from PIL import Image

TARGET_WIDTH = 2500
MAX_WIDTH = 4000
MAX_SKEW_DEG = 15.0


def to_gray(img: Image.Image) -> np.ndarray:
    gray = np.array(img.convert("L"))
    h, w = gray.shape
    if w < TARGET_WIDTH * 0.8 or w > MAX_WIDTH:  # size by pixels, never by DPI metadata
        scale = TARGET_WIDTH / w
        gray = cv2.resize(gray, (int(w * scale), int(h * scale)),
                          interpolation=cv2.INTER_CUBIC if scale > 1 else cv2.INTER_AREA)
    return gray


def _text_mask(gray: np.ndarray) -> np.ndarray:
    """Binary mask of dark, text-sized components (stamps and rules removed)."""
    _, mask = cv2.threshold(gray, 0, 255, cv2.THRESH_BINARY_INV + cv2.THRESH_OTSU)
    n, labels, stats, _ = cv2.connectedComponentsWithStats(mask, connectivity=8)
    if n <= 1:
        return mask
    heights = stats[1:, cv2.CC_STAT_HEIGHT]
    widths = stats[1:, cv2.CC_STAT_WIDTH]
    med_h = float(np.median(heights[heights > 2])) if np.any(heights > 2) else 10.0
    keep = np.zeros(n, dtype=bool)
    keep[1:] = (heights >= 2) & (heights <= 3 * med_h) & (widths <= 6 * med_h)
    return np.where(keep[labels], 255, 0).astype(np.uint8)


def _sharpness(mask: np.ndarray, angle: float) -> float:
    h, w = mask.shape
    m = cv2.getRotationMatrix2D((w / 2, h / 2), angle, 1.0)
    rotated = cv2.warpAffine(mask, m, (w, h), flags=cv2.INTER_NEAREST, borderValue=0)
    profile = rotated.sum(axis=1, dtype=np.float64)
    return float(np.var(profile))


def estimate_skew(gray: np.ndarray) -> float:
    """Degrees to rotate (counter-clockwise positive, OpenCV convention) to level the text."""
    small = cv2.resize(gray, (1000, int(gray.shape[0] * 1000 / gray.shape[1])), interpolation=cv2.INTER_AREA)
    mask = _text_mask(small)
    coarse = np.arange(-MAX_SKEW_DEG, MAX_SKEW_DEG + 0.01, 0.5)
    best = max(coarse, key=lambda a: _sharpness(mask, a))
    fine = np.arange(best - 0.5, best + 0.51, 0.05)
    return float(max(fine, key=lambda a: _sharpness(mask, a)))


def rotate(gray: np.ndarray, angle: float) -> np.ndarray:
    if abs(angle) < 0.05:
        return gray
    h, w = gray.shape
    m = cv2.getRotationMatrix2D((w / 2, h / 2), angle, 1.0)
    return cv2.warpAffine(gray, m, (w, h), flags=cv2.INTER_CUBIC, borderValue=255)


def suppress_watermark(gray: np.ndarray) -> np.ndarray:
    """Keep strokes clearly darker than their neighbourhood (adaptive threshold)."""
    blur = cv2.GaussianBlur(gray, (3, 3), 0)
    return cv2.adaptiveThreshold(blur, 255, cv2.ADAPTIVE_THRESH_GAUSSIAN_C, cv2.THRESH_BINARY, 41, 25)


def prepare(img: Image.Image) -> tuple[np.ndarray, np.ndarray, float]:
    """Return (deskewed gray, deskewed + watermark-suppressed, skew angle)."""
    gray = to_gray(img)
    angle = estimate_skew(gray)
    level = rotate(gray, angle)
    return level, suppress_watermark(level), angle
