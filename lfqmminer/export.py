"""Exportação: Excel organizado + CSV por artigo + JSON de auditoria.

Excel (uma pasta por extração):
  Resumo            uma linha por artigo
  <uma aba por artigo>  só compostos ISOLADOS com dado confirmado (OK)
  Revisão           tudo o que precisa de olho humano: trecho, página, linha, motivo
  Outros compostos  padrões, derivados sintéticos, anotados por MS, citados
  Como ler          explicação das colunas

CSV: separador ';' e UTF-8 com BOM (abre direto no Excel em português e no
KNIME/pandas).
"""

from __future__ import annotations

import csv
import json
import re
from dataclasses import asdict
from pathlib import Path

from .models import ArticleResult, Result

COLUMNS = [
    ("DOI", lambda r, a: r.doi),
    ("ID do composto no artigo", lambda r, a: r.compound_id),
    ("Nome do composto", lambda r, a: r.compound_name),
    ("Evidência de isolamento", lambda r, a: r.isolation),
    ("Trecho que comprova o isolamento", lambda r, a: r.isolation_snippet),
    ("Material de origem (amostra)", lambda r, a: r.sample),
    ("Atividade", lambda r, a: r.activity),
    ("Alvo / modelo experimental", lambda r, a: r.target),
    ("Tipo de medida", lambda r, a: r.measure),
    ("Operador", lambda r, a: r.operator),
    ("Valor", lambda r, a: r.value),
    ("Erro (±)", lambda r, a: r.error),
    ("Unidade", lambda r, a: r.unit),
    ("Resultado categórico original", lambda r, a: r.categorical),
    ("Concentração", lambda r, a: r.concentration),
    ("Condições relevantes", lambda r, a: r.conditions),
    ("Arquivo", lambda r, a: r.evidence.file),
    ("Página (PDF)", lambda r, a: r.evidence.page or ""),
    ("Página impressa", lambda r, a: r.evidence.page_label),
    ("Linha", lambda r, a: _lines(r)),
    ("Tabela", lambda r, a: r.evidence.table),
    ("Trecho de evidência", lambda r, a: r.evidence.snippet),
    ("Extraído por", lambda r, a: _method(r)),
    ("Status", lambda r, a: r.status),
    ("Motivo da revisão", lambda r, a: "; ".join(r.reasons)),
    ("Revisão humana", lambda r, a: r.human),
]

HELP = [
    ("DOI", "Identificador da publicação (conferido no Crossref quando possível)."),
    ("ID do composto no artigo", "Número/código usado pelo artigo nas tabelas e no texto (ex.: 1, 2a, D)."),
    ("Nome do composto", "Como escrito no artigo."),
    ("Evidência de isolamento", "isolado | padrão/controle | derivado sintético | identificado sem isolamento | "
                                "apenas citado | incerto. A aba do artigo traz só os isolados."),
    ("Trecho que comprova o isolamento", "Cópia literal da frase usada para decidir."),
    ("Material de origem (amostra)", "Extrato, fração ou parte do organismo de onde saiu o composto (quando dito)."),
    ("Atividade / Alvo", "O que foi avaliado e em quê (linhagem, organismo, enzima)."),
    ("Tipo de medida, Operador, Valor, Erro, Unidade", "Ex.: IC50 | = | 4.2 | 0.3 | µM  ou  IC50 | > | 100 | | µM. "
                                                       "O valor é copiado como está no PDF."),
    ("Resultado categórico original", "Ex.: inactive, n.d., NA, ativo — como o artigo escreveu."),
    ("Concentração / Condições", "Concentração testada (para % de inibição), tempo, notas de rodapé da tabela."),
    ("Arquivo, Página, Linha, Tabela", "Onde conferir no PDF. Página (PDF) = posição no arquivo; Página impressa = "
                                      "número impresso na revista; Linha = ordem de leitura na página."),
    ("Trecho de evidência", "Linha da tabela ou frase de onde o dado saiu (literal)."),
    ("Extraído por", "regra = código do programa; ia:<serviço>/<modelo> = agente de IA (sempre conferido pelo código)."),
    ("Status", "OK = conferido (regras + revisor de IA ou revisão humana). REVISAR = precisa de olho humano."),
    ("Motivo da revisão", "Por que a linha foi para a revisão."),
]


def _lines(r: Result) -> str:
    e = r.evidence
    if not e.line_start:
        return ""
    return str(e.line_start) if e.line_end in (0, e.line_start) else f"{e.line_start}-{e.line_end}"


def _method(r: Result) -> str:
    m = r.evidence.method or "regra"
    if r.human:
        m += f" + humano ({r.human})"
    return m


def sheet_name(text: str, used: set[str]) -> str:
    n = re.sub(r"[\[\]\*\?/\\:]", " ", text).strip()[:28] or "Artigo"
    base, k = n, 2
    while n.lower() in used:
        n = f"{base[:25]}_{k}"
        k += 1
    used.add(n.lower())
    return n


def split_rows(art: ArticleResult) -> tuple[list[Result], list[Result], list[Result]]:
    """(principal: isolados OK, revisão, outros compostos)."""
    main, review, others = [], [], []
    for r in art.results:
        if r.human == "descartado":
            continue
        if r.status != "OK":
            review.append(r)
        elif r.isolation == "isolado":
            main.append(r)
        else:
            others.append(r)
    return main, review, others


def export_job(articles: list[ArticleResult], out_dir: Path, job_info: dict | None = None) -> dict:
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    xlsx = out_dir / "LFQMMiner_resultados.xlsx"
    csv_dir = out_dir / "csv"
    csv_dir.mkdir(exist_ok=True)
    _write_excel(articles, xlsx, job_info or {})
    paths = {"excel": str(xlsx), "csv": []}
    used: set[str] = set()
    all_rows = []
    for art in articles:
        main, review, others = split_rows(art)
        name = sheet_name(art.key, used)
        p = csv_dir / f"{name}.csv"
        _write_csv(p, main, art)
        paths["csv"].append(str(p))
        all_rows += [(art, r) for r in art.results if r.human != "descartado"]
    p_all = csv_dir / "_todos_os_resultados_com_status.csv"
    with open(p_all, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f, delimiter=";")
        w.writerow(["Artigo"] + [c for c, _ in COLUMNS])
        for art, r in all_rows:
            w.writerow([art.key] + [_cell(fn(r, art)) for _, fn in COLUMNS])
    paths["csv_todos"] = str(p_all)
    audit = out_dir / "auditoria.json"
    audit.write_text(json.dumps({"job": job_info or {}, "artigos": [a.to_dict() for a in articles]},
                                ensure_ascii=False, indent=1, default=str), encoding="utf-8")
    paths["auditoria"] = str(audit)
    return paths


def _cell(v) -> str:
    """Texto para CSV. Operadores (=, <, >) ficam como estão; texto que
    pareça fórmula de planilha (=SOMA(...), @...) ganha um apóstrofo."""
    if v is None:
        return ""
    s = str(v)
    if len(s) > 1 and s[:1] in ("=", "+", "@") and re.match(r"^[=+@]\s*[A-Za-z(]", s):
        s = "'" + s
    return s


def _write_csv(path: Path, rows: list[Result], art: ArticleResult) -> None:
    with open(path, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f, delimiter=";")
        w.writerow([c for c, _ in COLUMNS])
        for r in rows:
            w.writerow([_cell(fn(r, art)) for _, fn in COLUMNS])


def _write_excel(articles: list[ArticleResult], path: Path, job_info: dict) -> None:
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
    from openpyxl.utils import get_column_letter

    navy = "1F3A5F"
    green = "2E7D5B"
    head_font = Font(bold=True, color="FFFFFF")
    head_fill = PatternFill("solid", fgColor=navy)
    ok_fill = PatternFill("solid", fgColor="E8F5EE")
    rev_fill = PatternFill("solid", fgColor="FFF4E5")
    thin = Side(style="thin", color="D0D7DE")
    border = Border(bottom=thin)
    wrap = Alignment(wrap_text=True, vertical="top")

    wb = Workbook()
    ws = wb.active
    ws.title = "Resumo"
    head = ["Artigo (arquivo)", "Título", "DOI", "Situação do DOI", "Revista", "Ano", "Tipo de estudo",
            "Compostos isolados", "Linhas OK", "Para revisar", "Outros compostos", "Arquivos", "Avisos"]
    ws.append(head)
    for art in articles:
        main, review, others = split_rows(art)
        n_iso = sum(1 for c in art.compounds if c.isolation == "isolado")
        ws.append([art.key, art.title, art.doi, art.doi_status, art.journal, art.year, art.study_type, n_iso,
                   len(main), len(review), len(others), ", ".join(art.files), " | ".join(art.warnings)[:3000]])
    _style(ws, head_font, head_fill, wrap, border, widths=[28, 50, 28, 30, 25, 6, 28, 10, 10, 10, 10, 40, 60])

    used = {"resumo", "revisão", "outros compostos", "como ler"}
    for art in articles:
        main, review, others = split_rows(art)
        w = wb.create_sheet(sheet_name(art.key, used))
        w.append([c for c, _ in COLUMNS])
        for r in main:
            w.append([_cell(fn(r, art)) for _, fn in COLUMNS])
        if not main:
            w.append([art.doi, "", "(nenhum composto isolado com dado confirmado — veja as abas Revisão e "
                                   "Outros compostos)"])
        _style(w, head_font, head_fill, wrap, border, widths=_widths())
        for row in w.iter_rows(min_row=2):
            for c in row:
                c.fill = ok_fill if row[COL_STATUS].value == "OK" else PatternFill()

    w = wb.create_sheet("Revisão")
    w.append(["Artigo"] + [c for c, _ in COLUMNS])
    for art in articles:
        _, review, _ = split_rows(art)
        for r in review:
            w.append([art.key] + [_cell(fn(r, art)) for _, fn in COLUMNS])
    _style(w, head_font, head_fill, wrap, border, widths=[24] + _widths())
    for row in w.iter_rows(min_row=2):
        for c in row:
            c.fill = rev_fill

    w = wb.create_sheet("Outros compostos")
    w.append(["Artigo"] + [c for c, _ in COLUMNS])
    for art in articles:
        _, _, others = split_rows(art)
        for r in others:
            w.append([art.key] + [_cell(fn(r, art)) for _, fn in COLUMNS])
        listed = {(r.compound_id, r.compound_name) for r in art.results}
        for c in art.compounds:
            if c.isolation != "isolado" and (c.cid, c.name) not in listed:
                ev = c.isolation_evidence
                w.append([art.key, art.doi, c.cid, c.name, c.isolation, ev.snippet[:300], c.sample, "", "", "", "",
                          "", "", "", "", "", "", ev.file, ev.page or "", ev.page_label,
                          ev.line_start or "", "", ev.snippet[:300], ev.method, "—", "", ""])
    _style(w, head_font, head_fill, wrap, border, widths=[24] + _widths())

    w = wb.create_sheet("Como ler")
    w.append(["Coluna", "O que significa"])
    for k, v in HELP:
        w.append([k, v])
    w.append([])
    w.append(["Programa", f"LFQMMiner {job_info.get('versao', '')} — LFQMM/Unifal"])
    w.append(["Data da extração", job_info.get("data", "")])
    w.append(["IA usada", job_info.get("ia", "")])
    _style(w, head_font, head_fill, wrap, border, widths=[38, 110])
    wb.save(path)


COL_STATUS = [c for c, _ in COLUMNS].index("Status")


def _widths() -> list[int]:
    w = {"DOI": 24, "Nome do composto": 30, "Trecho que comprova o isolamento": 45, "Trecho de evidência": 50,
         "Condições relevantes": 30, "Motivo da revisão": 40, "Alvo / modelo experimental": 26, "Atividade": 20,
         "Material de origem (amostra)": 22, "Arquivo": 24, "Extraído por": 22}
    return [w.get(c, 12) for c, _ in COLUMNS]


def _style(ws, font, fill, wrap, border, widths: list[int]) -> None:
    from openpyxl.utils import get_column_letter

    # tudo como texto: o Excel não executa nada que comece com "="
    for row in ws.iter_rows():
        for c in row:
            if isinstance(c.value, str) and c.value.startswith("="):
                c.data_type = "s"

    for c in ws[1]:
        c.font = font
        c.fill = fill
        c.alignment = wrap
    ws.freeze_panes = "A2"
    for i, wdt in enumerate(widths, start=1):
        ws.column_dimensions[get_column_letter(i)].width = wdt
    for row in ws.iter_rows(min_row=2):
        for c in row:
            c.alignment = wrap
            c.border = border
    if ws.max_row >= 2:
        ws.auto_filter.ref = ws.dimensions
