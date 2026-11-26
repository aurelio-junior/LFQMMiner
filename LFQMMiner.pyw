"""Clique duas vezes para abrir o LFQMMiner (Windows, sem janela preta)."""
import multiprocessing
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

if __name__ == "__main__":
    multiprocessing.freeze_support()
    from lfqmminer.gui import main

    main()
