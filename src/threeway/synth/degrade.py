"""Image degradation: 'scanned' (noise, blur, skew) and 'photo' (perspective, shadow, JPEG)."""

from __future__ import annotations

import cv2
import numpy as np


def _rotate(img: np.ndarray, angle: float, fill: int) -> np.ndarray:
    h, w = img.shape[:2]
    m = cv2.getRotationMatrix2D((w / 2, h / 2), angle, 1.0)
    return cv2.warpAffine(img, m, (w, h), borderValue=(fill,) * 3)


def _scanned(img: np.ndarray, rng: np.random.Generator) -> np.ndarray:
    img = _rotate(img, float(rng.uniform(-1.5, 1.5)), 255)
    img = cv2.GaussianBlur(img, (0, 0), float(rng.uniform(0.6, 1.4)))
    gray = cv2.cvtColor(img, cv2.COLOR_RGB2GRAY).astype(np.float32)
    gray = gray * float(rng.uniform(0.85, 1.0)) + float(rng.uniform(0, 20))
    gray += rng.normal(0, float(rng.uniform(6, 14)), gray.shape)
    # speckle
    mask = rng.random(gray.shape) < 0.002
    gray[mask] = rng.integers(0, 80, mask.sum())
    gray = np.clip(gray, 0, 255).astype(np.uint8)
    return cv2.cvtColor(gray, cv2.COLOR_GRAY2RGB)


def _photo(img: np.ndarray, rng: np.random.Generator) -> np.ndarray:
    h, w = img.shape[:2]
    pad = int(0.06 * w)
    bg = int(rng.integers(40, 140))
    canvas = cv2.copyMakeBorder(img, pad, pad, pad, pad, cv2.BORDER_CONSTANT, value=(bg,) * 3)
    H, W = canvas.shape[:2]
    j = 0.05
    src = np.float32([[0, 0], [W, 0], [W, H], [0, H]])
    dst = src + rng.uniform(-j, j, src.shape).astype(np.float32) * np.float32([W, H])
    canvas = cv2.warpPerspective(
        canvas, cv2.getPerspectiveTransform(src, dst), (W, H), borderValue=(bg,) * 3
    )
    canvas = _rotate(canvas, float(rng.uniform(-4, 4)), bg)
    # soft shadow gradient + vignette
    xs = np.linspace(0, 1, W, dtype=np.float32)[None, :]
    ys = np.linspace(0, 1, H, dtype=np.float32)[:, None]
    ang = float(rng.uniform(0, np.pi))
    grad = 1 - float(rng.uniform(0.15, 0.4)) * (np.cos(ang) * xs + np.sin(ang) * ys)
    vig = 1 - 0.25 * (((xs - 0.5) ** 2 + (ys - 0.5) ** 2) * 2)
    out = canvas.astype(np.float32) * (grad * vig)[..., None]
    out = cv2.GaussianBlur(out, (0, 0), float(rng.uniform(0.5, 1.2)))
    out += rng.normal(0, 4, out.shape)
    return np.clip(out, 0, 255).astype(np.uint8)


def degrade(img: np.ndarray, level: str, seed: int) -> np.ndarray:
    """Return an RGB uint8 array. ``clean`` returns the input unchanged."""
    rng = np.random.default_rng(seed)
    if level == "clean":
        return img
    if level == "scanned":
        return _scanned(img, rng)
    if level == "photo":
        return _photo(img, rng)
    raise ValueError(f"unknown degradation level: {level}")
