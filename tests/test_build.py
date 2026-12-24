"""What ``make figures`` and ``make gallery`` treat as a figure."""

from __future__ import annotations

import importlib.util
import os
import subprocess
import sys
from types import SimpleNamespace

import pytest

from figgen import REPO_ROOT
from figgen.io import figure_dirs


def _load(rel_path: str):
    path = REPO_ROOT / rel_path
    spec = importlib.util.spec_from_file_location(path.stem, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_figure_dirs_are_the_folders_with_a_config():
    ids = [d.name for d in figure_dirs()]
    assert "example_scour" in ids
    assert "_compare" not in ids and "_review" not in ids
    j5 = [d.name for d in figure_dirs("J5")]
    assert j5 and all(name.startswith("j5-") for name in j5)


def test_build_goes_on_after_a_failure_and_names_the_rest(monkeypatch, capsys):
    build = _load("scripts/build_figures.py")
    ran = []

    def fake_run(cmd, **_):
        assert cmd[0] == sys.executable
        ran.append(os.path.basename(cmd[1]))
        return SimpleNamespace(returncode=int(ran[-1] == "example_scour.py"))

    monkeypatch.setattr(build.subprocess, "run", fake_run)
    assert build.main([]) == 1
    scripts = [d.name for d in figure_dirs() if (d / f"{d.name}.py").exists()]
    assert ran == [f"{name}.py" for name in scripts]
    out = capsys.readouterr().out
    assert "FAILED: example_scour" in out
    others = [d.name for d in figure_dirs() if d.name not in scripts]
    assert f"not built (need LaTeX or Node): {', '.join(others)}" in out


def test_every_figure_has_a_source_for_its_gallery_page():
    gallery = _load("gallery/build_gallery.py")
    for folder in figure_dirs():
        assert (folder / gallery._source_name(folder, folder.name)).exists(), folder.name


def test_freshness_follows_the_history_not_the_checkout_time(monkeypatch, tmp_path):
    gallery = _load("gallery/build_gallery.py")
    folder = tmp_path / "figures" / "demo"
    folder.mkdir(parents=True)

    def git(*args: str, date: str = "2026-01-01T00:00:00Z") -> None:
        env = dict(os.environ, GIT_AUTHOR_DATE=date, GIT_COMMITTER_DATE=date)
        subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.com",
                        "-c", "commit.gpgsign=false", *args],
                       cwd=tmp_path, env=env, check=True, capture_output=True)

    def fresh() -> bool:
        gallery._commit_times.cache_clear()
        return gallery._is_fresh(folder, "demo")

    monkeypatch.setattr(gallery, "REPO_ROOT", tmp_path)
    script, png = folder / "demo.py", folder / "demo.png"
    script.write_text("one", encoding="utf-8")
    png.write_bytes(b"one")
    git("init", "-q")
    git("add", ".")
    git("commit", "-qm", "both")
    os.utime(png, (0, 0))  # the checkout gave the output an older time than the script
    assert fresh()

    script.write_text("two", encoding="utf-8")
    git("commit", "-qam", "script only", date="2026-01-02T00:00:00Z")
    assert not fresh()

    png.write_bytes(b"two, not committed")
    assert fresh()


if __name__ == "__main__":
    pytest.main([__file__])
