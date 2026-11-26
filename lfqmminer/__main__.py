"""Abre o LFQMMiner.

    python -m lfqmminer                       -> janela do programa (desktop)
    python -m lfqmminer --cli a.pdf b.pdf     -> extrai sem abrir janela
                        [--saida PASTA]
"""

from __future__ import annotations

import argparse
import multiprocessing
import sys
import time
from pathlib import Path


def run_cli(pdfs: list[str], out: str | None) -> int:
    from . import config
    from .controller import Controller
    from .export import export_job
    from .pipeline import JobOptions, run_job
    from .state import save_state

    ctl = Controller()
    router = ctl.router()
    s = ctl.settings
    opts = JobOptions(use_ai=router is not None, crossref=s.crossref, crossref_email=s.crossref_email)
    out_dir = Path(out) if out else s.out / f"extracao_{time.strftime('%Y-%m-%d_%H-%M-%S')}"

    def prog(ev):
        if ev.get("msg"):
            print(f"[{int(ev.get('pct', 0)):3d}%] {ev['msg']}", flush=True)

    job = run_job(pdfs, opts, router, prog)
    info = {"versao": config.VERSION, "data": time.strftime("%Y-%m-%d %H:%M"), "segundos": job.seconds}
    paths = export_job(job.articles, out_dir, info)
    info["paths"] = paths
    save_state(out_dir, job.articles, info)
    print("Excel:", paths["excel"])
    return 0


def main() -> int:
    multiprocessing.freeze_support()
    ap = argparse.ArgumentParser(prog="lfqmminer")
    ap.add_argument("--cli", nargs="+", metavar="PDF", help="extrair sem abrir a janela")
    ap.add_argument("--saida", help="pasta de saída (modo --cli)")
    args = ap.parse_args()
    if args.cli:
        return run_cli(args.cli, args.saida)
    from .gui import main as gui_main

    gui_main()
    return 0


if __name__ == "__main__":
    sys.exit(main())
