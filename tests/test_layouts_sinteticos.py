"""PDFs sintéticos com layouts diferentes dos artigos de teste: português,
4 colunas, tabela girada (vertical) e página escaneada."""
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
reportlab = pytest.importorskip("reportlab")
from reportlab.lib.pagesizes import A4, landscape  # noqa: E402
from reportlab.pdfgen import canvas  # noqa: E402

from lfqmminer.pdf.reader import read_pdf  # noqa: E402
from lfqmminer.pipeline import JobOptions, run_job  # noqa: E402

PT_TEXT = [
    "Resumo",
    "O estudo fitoquímico das folhas de Croton exemplaris levou ao isolamento de dois flavonoides.",
    "1. Introdução",
    "Espécies de Croton são usadas na medicina popular.",
    "2. Parte Experimental",
    "2.1. Extração e isolamento",
    "As folhas secas (1,2 kg) foram maceradas em etanol e o extrato foi particionado.",
    "A fração AcOEt forneceu 12 mg de quercetina (1) e 8,5 mg de canferol (2) após coluna de Sephadex.",
    "2.2. Atividade antibacteriana",
    "A CIM foi determinada por microdiluição; ciprofloxacino foi usado como controle positivo.",
    "3. Resultados e Discussão",
    "A quercetina (1) foi o composto mais ativo frente a S. aureus.",
]


def _pt_article(path: Path) -> None:
    c = canvas.Canvas(str(path), pagesize=A4)
    W, H = A4
    c.setFont("Helvetica-Bold", 15)
    c.drawString(60, H - 60, "Flavonoides antibacterianos de Croton exemplaris")
    c.setFont("Helvetica", 9)
    c.drawString(60, H - 78, "https://doi.org/10.9999/teste.2026.001")
    # duas colunas
    y = H - 110
    colw = (W - 140) / 2
    lines = PT_TEXT
    half = len(lines) // 2
    for col, chunk in enumerate((lines[:half], lines[half:])):
        x = 60 + col * (colw + 20)
        yy = y
        for t in chunk:
            bold = t[:2].strip().rstrip(".").isdigit() or t in ("Resumo",)
            c.setFont("Helvetica-Bold" if bold else "Helvetica", 9)
            # quebra simples
            words, line = t.split(), ""
            for w in words:
                if c.stringWidth(line + " " + w, "Helvetica", 9) > colw:
                    c.drawString(x, yy, line.strip())
                    yy -= 12
                    line = ""
                line += " " + w
            c.drawString(x, yy, line.strip())
            yy -= 16
    # tabela de largura total
    ty = 430
    c.setFont("Helvetica-Bold", 9)
    c.drawString(60, ty, "Tabela 1. Atividade antibacteriana (CIM, µg/mL) dos compostos isolados.")
    c.line(60, ty - 6, W - 60, ty - 6)
    cols = [60, 220, 340, 460]
    c.setFont("Helvetica-Bold", 9)
    for x, h in zip(cols, ["Composto", "S. aureus", "E. coli", "C. albicans"]):
        c.drawString(x, ty - 20, h)
    c.line(60, ty - 26, W - 60, ty - 26)
    c.setFont("Helvetica", 9)
    rows = [["Quercetina (1)", "15,6", "62,5", ">250"], ["Canferol (2)", "31,2", "125", ">250"],
            ["Ciprofloxacino*", "0,5", "0,25", "-"]]
    for i, r in enumerate(rows):
        for x, v in zip(cols, r):
            c.drawString(x, ty - 40 - 14 * i, v)
    c.line(60, ty - 40 - 14 * len(rows) + 6, W - 60, ty - 40 - 14 * len(rows) + 6)
    c.setFont("Helvetica", 7.5)
    c.drawString(60, ty - 40 - 14 * len(rows) - 8, "* Controle positivo. -: não testado.")
    c.setFont("Helvetica-Bold", 9)
    c.drawString(60, 250, "Referências")
    c.setFont("Helvetica", 8)
    c.drawString(60, 236, "1. Silva, A. et al. J. Nat. Prod. 2020, 83, 100. https://doi.org/10.1021/np0000000")
    c.showPage()
    c.save()


def _four_columns(path: Path) -> None:
    c = canvas.Canvas(str(path), pagesize=landscape(A4))
    W, H = landscape(A4)
    c.setFont("Helvetica-Bold", 14)
    c.drawString(40, H - 40, "Quatro colunas de teste")
    colw = (W - 80 - 3 * 18) / 4
    for col in range(4):
        x = 40 + col * (colw + 18)
        c.setFont("Helvetica", 8.5)
        for i in range(30):
            c.drawString(x, H - 80 - 12 * i, f"Coluna {col + 1} linha {i + 1:02d} texto corrido aqui")
    c.showPage()
    c.save()


def _rotated_table(path: Path) -> None:
    c = canvas.Canvas(str(path), pagesize=A4)
    W, H = A4
    c.saveState()
    c.translate(W / 2, H / 2)
    c.rotate(90)  # tabela "deitada" na página em pé
    c.setFont("Helvetica-Bold", 10)
    c.drawString(-330, 200, "Table 2. Cytotoxicity (IC50, µM) of compounds 1-3 against cancer cell lines.")
    c.setFont("Helvetica-Bold", 9)
    xs = [-330, -150, -40, 70, 180]
    for x, h in zip(xs, ["Compound", "HeLa", "MCF-7", "A549", "HepG2"]):
        c.drawString(x, 170, h)
    c.setFont("Helvetica", 9)
    data = [["1", "12.3 ± 1.1", "8.4 ± 0.9", ">50", "21.0 ± 2.2"], ["2", "5.6 ± 0.4", "3.2 ± 0.3", "40.1 ± 3.5", ">50"],
            ["Doxorubicin", "0.45 ± 0.05", "0.62 ± 0.08", "0.81 ± 0.1", "0.33 ± 0.04"]]
    for i, r in enumerate(data):
        for x, v in zip(xs, r):
            c.drawString(x, 150 - 16 * i, v)
    c.restoreState()
    c.showPage()
    c.save()


def _scanned(path: Path) -> None:
    from PIL import Image, ImageDraw

    img = Image.new("RGB", (1240, 1754), "white")
    d = ImageDraw.Draw(img)
    for i in range(30):
        d.text((100, 100 + 40 * i), f"Linha escaneada {i}", fill="black")
    c = canvas.Canvas(str(path), pagesize=A4)
    tmp = path.with_suffix(".png")
    img.save(tmp)
    c.drawImage(str(tmp), 0, 0, *A4)
    c.showPage()
    c.save()


def test_artigo_portugues(tmp_path):
    p = tmp_path / "artigo_pt.pdf"
    _pt_article(p)
    job = run_job([str(p)], JobOptions(use_ai=False, crossref=False, workers=1), None)
    art = job.articles[0]
    assert art.doi == "10.9999/teste.2026.001"  # o DOI das referências não é escolhido
    iso = {c.name.lower(): c for c in art.compounds}
    assert iso["quercetina"].isolation == "isolado"
    assert iso["canferol"].isolation == "isolado"
    vals = {(r.compound_name.lower(), r.target, r.value) for r in art.results if r.value}
    assert ("quercetina", "S. aureus", "15,6") in vals
    assert ("canferol", "E. coli", "125") in vals
    mic = [r for r in art.results if r.value == "15,6"][0]
    assert mic.measure == "MIC" and mic.unit == "µg/mL" and mic.activity == "antibacteriana"
    assert mic.evidence.page == 1 and mic.evidence.table == "Table 1" and mic.evidence.line_start > 0
    fung = [r for r in art.results if r.target == "C. albicans"]
    assert fung and all(r.activity == "antifúngica" for r in fung)
    cip = [r for r in art.results if "ciprofloxacino" in r.compound_name.lower()]
    assert cip and all(r.isolation == "padrão/controle" for r in cip)


def test_quatro_colunas(tmp_path):
    p = tmp_path / "quatro.pdf"
    _four_columns(p)
    d = read_pdf(p)
    assert d.pages[0].columns == 4
    texts = [ln.text for ln in d.pages[0].lines]
    i1 = texts.index("Coluna 1 linha 30 texto corrido aqui")
    i2 = texts.index("Coluna 2 linha 01 texto corrido aqui")
    assert i2 == i1 + 1  # lê a coluna 1 inteira antes da 2


def test_tabela_girada(tmp_path):
    p = tmp_path / "girada.pdf"
    _rotated_table(p)
    job = run_job([str(p)], JobOptions(use_ai=False, crossref=False, workers=1), None)
    vals = {(r.compound_id or r.compound_name, r.target, r.value) for a in job.articles for r in a.results}
    assert ("1", "HeLa", "12.3") in vals and ("2", "MCF-7", "3.2") in vals
    r = next(r for a in job.articles for r in a.results if r.value == "12.3")
    assert r.measure == "IC50" and r.unit == "µM" and r.activity == "citotoxicidade"


def test_pagina_escaneada(tmp_path):
    p = tmp_path / "escaneado.pdf"
    _scanned(p)
    d = read_pdf(p)
    assert not d.pages[0].has_text and "sem_texto" in d.pages[0].flags
    job = run_job([str(p)], JobOptions(use_ai=False, crossref=False, workers=1), None)
    assert any("escaneada" in w for w in job.articles[0].warnings)
