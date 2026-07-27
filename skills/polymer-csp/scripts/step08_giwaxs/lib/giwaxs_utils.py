"""giwaxs_utils.py — shared helpers for step 08 GIWAXS scoring.

Uses numpy/PIL — runs on login node (small images, fast).
"""
import numpy as np
from PIL import Image


def load_image_as_pattern(path, grid_shape=(275, 500)):
    """Load PNG/TIFF GIWAXS image → 2D float array, normalize 0-1, resize to grid."""
    im = Image.open(path).convert("L")
    if im.size[::-1] != grid_shape:
        im = im.resize((grid_shape[1], grid_shape[0]), Image.BILINEAR)
    arr = np.array(im, dtype=float)
    if arr.max() > 0:
        arr = arr / arr.max()
    return arr


def log_normalize(pattern, eps=1e-6):
    """Apply log(I + eps) and normalize to 0-1."""
    p = np.log(pattern + eps)
    p = p - p.min()
    if p.max() > 0:
        p = p / p.max()
    return p


def score_l2(p1, p2):
    """L2 distance between two log-normalized patterns of identical shape."""
    return float(np.sqrt(np.mean((p1 - p2) ** 2)))


def score_cosine(p1, p2):
    """Cosine similarity (higher = more similar)."""
    a = p1.flatten(); b = p2.flatten()
    na = np.linalg.norm(a); nb = np.linalg.norm(b)
    if na == 0 or nb == 0: return 0.0
    return float(np.dot(a, b) / (na * nb))
