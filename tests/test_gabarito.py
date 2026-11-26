"""Roda o gabarito se os PDFs de teste estiverem disponíveis.
Defina LFQMM_PDFS=pasta_com_os_pdfs (padrão: ../artigos)."""
import os
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
PDFS = Path(os.environ.get("LFQMM_PDFS", "/home/claude/artigos"))


@pytest.mark.skipif(not list(PDFS.glob("*.pdf")), reason="PDFs do gabarito não disponíveis")
def test_gabarito_sem_ia():
    out = subprocess.run([sys.executable, str(ROOT / "scripts" / "avaliar_gabarito.py"), str(PDFS)],
                         capture_output=True, text=True, timeout=600).stdout
    assert "DOI: 5/5" in out
    assert "precisão 100% | revocação 100%" in out
    assert "(35/35)" in out
