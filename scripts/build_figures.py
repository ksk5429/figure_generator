"""Build all figures, or all figures of one paper.

Usage:
    python scripts/build_figures.py
    python scripts/build_figures.py --paper J3

A matplotlib figure is built by running ``figures/<id>/<id>.py``. TikZ and
Mermaid figures need LaTeX or Node, so they are not built here: their names are
printed and their committed outputs stay as they are. Build one of them with
``make figure FIG=<id>``.

Exit code 1 if a script failed; the other figures are built all the same.
"""

from __future__ import annotations

import argparse
import subprocess
import sys

from figgen import REPO_ROOT
from figgen.io import figure_dirs


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--paper", default=None, help="only figures tagged paper: <code>")
    args = ap.parse_args(argv)

    folders = figure_dirs(args.paper)
    if not folders:
        print(f"no figure found{f' for paper {args.paper}' if args.paper else ''}")
        return 1

    built: list[str] = []
    failed: list[str] = []
    skipped: list[str] = []
    for folder in folders:
        script = folder / f"{folder.name}.py"
        if not script.exists():
            skipped.append(folder.name)
            continue
        print(f">> building {folder.name}", flush=True)
        code = subprocess.run([sys.executable, str(script)], cwd=REPO_ROOT, check=False).returncode
        (failed if code else built).append(folder.name)

    print(f"built {len(built)}, failed {len(failed)}, not built {len(skipped)}")
    if skipped:
        print(f"not built (need LaTeX or Node): {', '.join(skipped)}")
    if failed:
        print(f"FAILED: {', '.join(failed)}")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
