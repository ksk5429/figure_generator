"""A frozen figure: its PNG and PDF are drawn from the SVG edited by hand, or the build stops."""

from __future__ import annotations

import sys

import matplotlib as mpl
import pytest
from PIL import Image

from figgen import utils

mpl.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402

RED_CORNER = '<rect width="40" height="40" style="fill:#ff0000"/></svg>'


@pytest.fixture
def frozen(tmp_path, monkeypatch):
    monkeypatch.setattr(utils, "_figure_dir", lambda figure_id: tmp_path)
    with mpl.rc_context():
        utils.load_style("thesis")
        fig, ax = plt.subplots()
        ax.plot([0, 1], [0, 1], "o", markersize=40, color="#00ff00")
        utils.save_figure(fig, "demo")
        svg = (tmp_path / "demo.svg").read_text(encoding="utf-8")
        (tmp_path / "demo.frozen.svg").write_text(svg.replace("</svg>", RED_CORNER), encoding="utf-8")
        (tmp_path / ".frozen").write_text("", encoding="utf-8")
        yield fig, tmp_path
        plt.close(fig)


def test_without_a_converter_the_build_stops(frozen, monkeypatch):
    fig, folder = frozen
    monkeypatch.setattr(utils, "_inkscape", lambda: None, raising=False)
    for package in ("cairosvg", "pymupdf", "fitz"):
        monkeypatch.setitem(sys.modules, package, None)
    before = (folder / "demo.png").read_bytes()
    with pytest.raises(RuntimeError, match="Inkscape"):
        utils.save_figure(fig, "demo")
    assert (folder / "demo.png").read_bytes() == before


@pytest.mark.skipif(getattr(utils, "_inkscape", lambda: "old code")() is None, reason="needs Inkscape")
def test_png_shows_the_edited_svg(frozen):
    fig, folder = frozen
    utils.save_figure(fig, "demo")
    with Image.open(folder / "demo.png") as im:
        colors = {color for _, color in im.convert("RGB").getcolors(2**24)}
        assert {(255, 0, 0), (0, 255, 0)} <= colors  # the corner drawn by hand, and the markers
        assert min(im.info["dpi"]) > 649
