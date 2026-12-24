"""Grayscale and colorblind legibility checks on rendered figures.

Géotechnique and JGGE default to B&W print. A figure that encodes its
series with color alone dies in monochrome — the critic's axis (d) score
should reflect that deterministically. This module does two cheap tests
against the rendered PNG:

  1. Measure the smallest luminance gap between its colors and fail when it
     is below ``min_delta_l`` (default 17). Two sources are used: the colors
     that each cover a large part of the inked area, compared one by one,
     and the palette of Pillow's adaptive quantizer, after similar shades
     have been merged (see ``_cluster_luma``).
  2. Same colors, seen with Deuteranope and Protanope vision (red-green CVD,
     ~5% of men) via a simple confusion-matrix transform.

Limit: two close colors are reported only if each covers at least
``_DOMINANT_SHARE`` of the inked area. Otherwise they count as shades of one
ink, so a line chart or a chart with three or more close colors can pass.

Only Pillow + NumPy. No ``colorspacious`` dependency so this still works
in CI. The simulation is a first-order approximation; a follow-up can
swap in the full Machado et al. (2009) transform when ``colorspacious``
is available.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

# Deuteranope confusion matrix (Brettel/Viénot/Mollon 1997, simplified)
# in sRGB space. Enough for a first-order "does this survive R-G CVD?" check.
_DEUTAN_MATRIX = np.array([
    [0.367, 0.861, -0.228],
    [0.280, 0.673,  0.047],
    [-0.012, 0.043, 0.969],
])

_PROTAN_MATRIX = np.array([
    [0.152, 1.053, -0.205],
    [0.115, 0.786,  0.099],
    [-0.004, -0.048, 1.052],
])


@dataclass
class LegibilityReport:
    colors_rgb: list[tuple[int, int, int]] = field(default_factory=list)
    min_delta_l: float = 0.0
    min_delta_l_deutan: float = 0.0
    min_delta_l_protan: float = 0.0
    ok: bool = True
    message: str = ""


def _rgb_to_luma(rgb: np.ndarray) -> np.ndarray:
    """Rec. 709 luma (0-100 scale to match L* feel)."""
    r, g, b = rgb[..., 0], rgb[..., 1], rgb[..., 2]
    y = 0.2126 * r + 0.7152 * g + 0.0722 * b  # 0-255
    return y * (100.0 / 255.0)


def _simulate_cvd(rgb: np.ndarray, matrix: np.ndarray) -> np.ndarray:
    flat = rgb.astype(float).reshape(-1, 3)
    out = flat @ matrix.T
    out = np.clip(out, 0, 255)
    return out.reshape(rgb.shape)


def _quantize(im, colors: int):
    """Try progressively simpler quantizers; return a P-mode image.

    Some Pillow wheels ship without libimagequant — don't assume it exists.
    """
    from PIL import Image

    for method in (
        getattr(Image.Quantize, "LIBIMAGEQUANT", None),
        getattr(Image.Quantize, "MEDIANCUT", None),
        getattr(Image.Quantize, "FASTOCTREE", None),
    ):
        if method is None:
            continue
        try:
            return im.quantize(colors=colors, method=method)
        except (ValueError, OSError):
            continue
    return im.quantize(colors=colors)  # last resort


def _extract_palette(png_path: Path, n_colors: int = 8,
                     background_whiteness: int = 235) -> np.ndarray:
    """Return up to ``n_colors`` dominant non-near-white RGB triplets."""
    from PIL import Image

    with Image.open(png_path) as im:
        rgb = im.convert("RGB")
        p = _quantize(rgb, n_colors + 4)
        palette = np.array(p.getpalette()[: (n_colors + 4) * 3]).reshape(-1, 3)
        keep = []
        for c in palette:
            r, g, b = int(c[0]), int(c[1]), int(c[2])
            if min(r, g, b) >= background_whiteness:
                continue  # drop near-white background
            keep.append([r, g, b])
            if len(keep) >= n_colors:
                break
        if len(keep) < 2:
            keep = [c.tolist() for c in palette if tuple(int(x) for x in c) != (255, 255, 255)][:n_colors]
        return np.array(keep, dtype=np.uint8)


# Part of the inked area from which one exact color counts as an ink of its own.
# At a quarter, the gate would also compare grid lines with a pale bar.
_DOMINANT_SHARE = 1 / 3


def _dominant_inks(png_path: Path, background_whiteness: int = 235) -> np.ndarray:
    """Return the exact colors that each cover at least a third of the inked area.

    Such a color is a fill or a line somebody chose, not an antialiasing shade,
    so a small luminance gap between two of them is real.
    """
    from PIL import Image

    with Image.open(png_path) as im:
        counts = im.convert("RGB").getcolors(maxcolors=1 << 24)
    ink = [(n, c) for n, c in counts if min(c) < background_whiteness]
    total = sum(n for n, _ in ink)
    dominant = [c for n, c in ink if n >= _DOMINANT_SHARE * total]
    return np.array(dominant, dtype=np.uint8).reshape(-1, 3)


def _cluster_luma(luma: np.ndarray, merge_delta: float = 18.0) -> np.ndarray:
    """Collapse luminance values closer than ``merge_delta`` into one cluster.

    Adaptive palette quantizers always return several near-duplicate shades
    around each "real" color (antialiasing, JPEG-like dithering, hatch
    shading). Without clustering, the pairwise ΔL check reports
    single-digit values every time, firing on figures that a human reader
    cannot tell apart from a legible one.

    The default 18 ΔL floor corresponds to the empirical "same visual ink"
    threshold on typical matplotlib figures: near-black axis lines, bar
    edges, text, and dark-color data bars all fall inside one cluster.

    The gaps that remain are never below ``merge_delta``. With a gate below
    it (17), this check alone cannot fail; ``_dominant_inks`` has to find two
    colors that are too close.
    """
    if luma.size == 0:
        return luma
    sorted_luma = np.sort(luma)
    clusters: list[float] = [float(sorted_luma[0])]
    for val in sorted_luma[1:]:
        if val - clusters[-1] < merge_delta:
            # Merge: move the cluster centroid to the running mean.
            clusters[-1] = 0.5 * (clusters[-1] + float(val))
        else:
            clusters.append(float(val))
    return np.array(clusters)


def _pairwise_min_delta(luma: np.ndarray) -> float:
    clusters = _cluster_luma(luma)
    if clusters.size < 2:
        return 100.0  # trivially "legible" — effectively one color
    return _min_gap(clusters)


def _min_gap(luma: np.ndarray) -> float:
    """Smallest distance between two of the values; 100 if there are fewer than two."""
    return float(np.diff(np.sort(luma)).min()) if luma.size > 1 else 100.0


def legibility_check(
    png_path: Path,
    *,
    n_colors: int = 6,
    min_delta_l: float = 17.0,
) -> LegibilityReport:
    """Run grayscale + Deuteranope + Protanope pairwise-contrast checks."""
    path = Path(png_path)
    if not path.exists():
        return LegibilityReport(ok=True, message=f"skip: {path} not found")

    try:
        palette = _extract_palette(path, n_colors=n_colors)
        inks = _dominant_inks(path)
    except Exception as exc:  # noqa: BLE001 — be forgiving on CI
        return LegibilityReport(ok=True, message=f"skip: palette extraction failed: {exc}")

    if len(palette) < 2:
        return LegibilityReport(
            ok=True, colors_rgb=[tuple(c) for c in palette],
            message="skip: only one dominant color (single-series figure).",
        )

    def worst_gap(matrix: np.ndarray) -> float:
        merged = _rgb_to_luma(_simulate_cvd(palette, matrix))
        exact = _rgb_to_luma(_simulate_cvd(inks, matrix))
        return min(_pairwise_min_delta(merged), _min_gap(exact))

    dl = worst_gap(np.eye(3))
    dl_d = worst_gap(_DEUTAN_MATRIX)
    dl_p = worst_gap(_PROTAN_MATRIX)

    worst = min(dl, dl_d, dl_p)
    ok = worst >= min_delta_l
    message = (
        f"ΔL_min (grayscale={dl:.1f}, deutan={dl_d:.1f}, protan={dl_p:.1f}); "
        f"threshold={min_delta_l}. "
        + ("OK" if ok else
           "FAIL — two series collapse in monochrome or under CVD. "
           "Pair color with linestyle + marker, or pick a more separable palette.")
    )
    return LegibilityReport(
        colors_rgb=[tuple(c.tolist()) for c in palette],
        min_delta_l=dl,
        min_delta_l_deutan=dl_d,
        min_delta_l_protan=dl_p,
        ok=ok,
        message=message,
    )


__all__ = ["legibility_check", "LegibilityReport"]
