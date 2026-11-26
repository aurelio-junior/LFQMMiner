"""Estrutura do documento: seções, legendas, tabelas e notas de rodapé.

Tudo aqui é regra geométrica + vocabulário multilíngue; nada depende de
editora. O que não fica claro é marcado para a IA/revisão.
"""

from __future__ import annotations

import re
import statistics
from dataclasses import dataclass, field

from ..models import Line, PdfDoc, Table
from ..text_norm import dehyphenate_join
from . import vocab

_NUM_RE = re.compile(r"[-+]?\d+(?:[.,]\d+)?")
_ID_CELL_RE = re.compile(
    r"^\s*(?:\*+\s*)?(?:(?i:compound|cpd\.?|compd\.?|comp\.?|composto|compuesto|substance|subst\.?)\s*)?"
    r"(\d{1,3}[a-z]?['′]?|[A-Z]{1,2}\d{0,2}[a-z]?|S\d{1,3})\s*[*†‡§]?\s*$"
)
_FOOTNOTE_START_RE = re.compile(
    r"^\s*([a-z*†‡§¶#]\s|[a-z]\)|[*†‡§¶#]+|\(\w\)|note[s]?\b|nota[s]?\b|data (are|were|represent)|values (are|were|represent)|"
    r"results (are|were)|abbreviations?|abrevia|n\.?d\.?\s*[:=]|n\.?a\.?\s*[:=]|nt\s*[:=]|-\s*[:=]|"
    r"os (valores|dados)|los (valores|datos)|les valeurs|positive control|controle positivo|"
    r"compounds? \d|[a-z]\s*[A-Z][a-z])",
    re.I,
)


@dataclass
class Caption:
    kind: str  # "table" ou "figure"
    label: str  # "Table 2", "Figure S3"
    number: str
    text: str
    line: Line
    is_continuation: bool = False


@dataclass
class Structure:
    body_size: float
    sections: dict[str, list[Line]] = field(default_factory=dict)
    captions: list[Caption] = field(default_factory=list)
    tables: list[Table] = field(default_factory=list)


# --------------------------------------------------------------------------
# Seções
# --------------------------------------------------------------------------

def _body_size(lines: list[Line]) -> float:
    sizes = [round(ln.size, 1) for ln in lines if len(ln.text) > 30 and not ln.is_margin]
    if not sizes:
        return 10.0
    return statistics.mode(sizes)


def heading_kind(ln: Line, body: float) -> str | None:
    text = ln.text.strip()
    if not text or len(text) > 110:
        return None
    looks_heading = (
        any(w.bold for w in ln.words[:3]) or ln.size >= body * 1.08 or
        bool(re.match(r"^\s*[0-9IVX]+(\.[0-9]+)*\.?\s+[A-ZÁÉÍÓÚÂÊÔÃÕÇ]", text)) or text.isupper()
    )
    for key, rx in vocab.SECTION_RES.items():
        if rx.match(text) and (looks_heading or len(text) < 40):
            return key
    for key, rx in vocab.SECTION_PREFIX_RES.items():
        if key in ("resumo",) and rx.match(text):  # "Abstract: texto..." na mesma linha
            return key
    return None


def _subheading(ln: Line, body: float) -> bool:
    t = ln.text.strip()
    if len(t) > 100 or len(t) < 3 or t.endswith((".", ",", ";")) and not re.match(r"^\d+(\.\d+)+\.?\s", t):
        return False
    numbered = bool(re.match(r"^\s*\d+(\.\d+)+\.?\s+[A-ZÁÉÍÓÚ(]", t))
    all_bold = bool(ln.words) and all(w.bold for w in ln.words)
    return (numbered and (all_bold or ln.size >= body * 0.98) and len(t) < 100) or (all_bold and len(t.split()) <= 12)


def assign_sections(doc: PdfDoc) -> float:
    lines = [ln for p in doc.pages for ln in p.lines]
    body = _body_size(lines)
    current = "cabecalho"
    for ln in lines:
        if ln.is_margin:
            ln.section = "margem"
            continue
        k = heading_kind(ln, body)
        if k:
            current = k
            ln.is_heading = True
        elif _subheading(ln, body):
            ln.is_heading = True  # subtítulo: fecha frases, mas não muda a seção
            ln.flags.append("subtitulo")
        ln.section = current
    return body


# --------------------------------------------------------------------------
# Legendas
# --------------------------------------------------------------------------

def find_captions(doc: PdfDoc) -> list[Caption]:
    caps: list[Caption] = []
    for p in doc.pages:
        for ln in p.lines:
            if ln.is_margin:
                continue
            m = vocab.TABLE_CAPTION_RE.match(ln.text)
            kind = "table"
            if not m:
                m = vocab.FIGURE_CAPTION_RE.match(ln.text)
                kind = "figure"
            if not m:
                continue
            word, num, rest = m.group(1), m.group(2).replace(" ", ""), m.group(3) or ""
            # "Table 1 shows..." no meio do texto não é legenda: legenda começa a
            # linha, geralmente com ponto/dois-pontos ou em negrito
            first_bold = bool(ln.words) and ln.words[0].bold
            sep = re.match(r"^\s*\S+\s*\S+\s*[.:|\-–—]", ln.text) is not None
            if not (first_bold or sep or vocab.TABLE_CONT_RE.search(rest[:20])):
                continue
            label = ("Table " if kind == "table" else "Figure ") + num
            cont = bool(vocab.TABLE_CONT_RE.search(rest[:25]))
            caps.append(Caption(kind, label, num, ln.text.strip(), ln, cont))
    return caps


# --------------------------------------------------------------------------
# Tabelas
# --------------------------------------------------------------------------

_VALUE_START_RE = re.compile(r"^\(?\s*[<>≤≥~≈±]?\s*[-+−]?\s*\d")


def _is_numericish(s: str) -> bool:
    """Célula com cara de valor: começa com número (ou sinal + número) ou é
    um marcador de "sem dado" (–, n.d., NA...)."""
    s = s.strip()
    if not s:
        return False
    if s.lower().strip("()") in vocab.NO_DATA_TOKENS:
        return True
    return bool(_VALUE_START_RE.match(s))


def _is_prose(ln: Line, text_width: float) -> bool:
    words = ln.text.split()
    if len(words) < 7 or len(ln.cells) > 3:
        return False
    width = ln.x1 - ln.x0
    num = sum(1 for w in words if _NUM_RE.fullmatch(w.strip(",;()")))
    return width >= 0.6 * text_width and num <= len(words) * 0.3


_NOTE_WORDS_RE = re.compile(
    r"^\s*(notes?|nota[s]?|data (are|were|represent|is)|values (are|were|represent)|results (are|were)|"
    r"abbreviations?|abrevia[çc][õo]es|os (valores|dados|resultados)|los (valores|datos)|les valeurs|"
    r"each value|mean|m[ée]dia|source|fonte)\b", re.I)


def _starts_notes(ln: Line, body: list[Line]) -> bool:
    """Notas de rodapé da tabela: fonte menor que o corpo, ou começam com
    marcador (*, †, ‡, letra sobrescrita) seguido de frase, ou com palavras
    típicas ('Data are...', 'Values...')."""
    words = ln.text.split()
    if len(words) < 4:
        return False
    sizes = sorted(b.size for b in body)
    med = sizes[len(sizes) // 2]
    smaller = ln.size <= med * 0.93
    first = words[0]
    marker = first[:1] in "*†‡§¶#" or bool(re.match(r"^[a-h]$|^[a-h][A-Z]", first)) or \
        bool(re.match(r"^\([a-h]\)$|^\[[a-h]\]$", first))
    explicit = bool(_NOTE_WORDS_RE.match(ln.text))
    prose_like = len(ln.cells) <= 2 and len(words) >= 6
    return (smaller and (marker or explicit or prose_like)) or ((marker or explicit) and prose_like)


_NUMBERED_HEADING_RE = re.compile(r"^\s*\d+(\.\d+)+\.?\s+[A-ZÁÉÍÓÚ(]")


def _heading_like(ln: Line) -> bool:
    return bool(_NUMBERED_HEADING_RE.match(ln.text)) and len(ln.text) < 120 and len(ln.cells) <= 2


def _same_region(a: Line, b: Line) -> bool:
    if (a.column == "girado") != (b.column == "girado"):
        return False
    return a.column == b.column or "full" in (a.column, b.column)


def _texty(ln: Line) -> bool:
    """Linha com cara de frase (nota de rodapé, texto corrido): não serve
    para definir colunas."""
    words = ln.text.split()
    if len(words) < 8:
        return False
    num = sum(1 for w in words if _VALUE_START_RE.match(w))
    return num <= 0.35 * len(words)


def collect_table_lines(doc: PdfDoc, cap: Caption, all_caps: list[Caption],
                        doc_body: float = 10.0) -> tuple[list[Line], list[Line], list[Line]]:
    """A partir da legenda, junta (legenda_extra, corpo, notas)."""
    page = doc.pages[cap.line.page - 1]
    lines = [ln for ln in page.lines if not ln.is_margin]
    try:
        start = lines.index(cap.line)
    except ValueError:
        return [], [], []
    cap_lines_ids = {id(c.line) for c in all_caps}
    text_width = max((ln.x1 - ln.x0) for ln in lines) if lines else 500
    extra: list[Line] = []
    body: list[Line] = []
    notes: list[Line] = []
    i = start + 1
    # continuação da legenda: linhas de uma célula só, logo abaixo, sem números
    while i < len(lines) and len(extra) < 4:
        ln = lines[i]
        if id(ln) in cap_lines_ids or (ln.is_heading and "subtitulo" not in ln.flags):
            break
        if len(ln.cells) == 1 and not _is_numericish(ln.text) and abs(ln.x0 - cap.line.x0) < 30 \
                and ln.top - (extra[-1].bottom if extra else cap.line.bottom) < 1.2 * ln.size \
                and not cap.line.text.rstrip().endswith("."):
            extra.append(ln)
            i += 1
            if ln.text.rstrip().endswith("."):
                break
            continue
        break
    prose_run = 0
    in_notes = False
    while i < len(lines) and len(body) + len(notes) < 160:
        ln = lines[i]
        real_heading = ln.is_heading and "subtitulo" not in ln.flags
        if id(ln) in cap_lines_ids or (real_heading and body) or (body and _heading_like(ln)):
            break
        if body and not _same_region(body[-1], ln) and not in_notes:
            break
        has_data = any(_row_kind(b) == "data" for b in body)
        if has_data and not in_notes and (_starts_notes(ln, body) or
                                          (ln.size < 0.95 * doc_body and _texty(ln) and len(ln.cells) <= 2)):
            in_notes = True
        if in_notes:
            if _is_prose(ln, text_width) and ln.size >= max(b.size for b in body) * 0.99 and notes:
                break
            notes.append(ln)
            i += 1
            continue
        if _is_prose(ln, text_width):
            prose_run += 1
            if prose_run >= 2 or (body and ln.size >= max(b.size for b in body) * 1.02):
                if prose_run >= 2 and body and body[-1] is lines[i - 1] and _is_prose(lines[i - 1], text_width):
                    body.pop()
                break
        else:
            prose_run = 0
        body.append(ln)
        i += 1
    if not body:
        # legenda abaixo da tabela: tenta as linhas acima
        j = start - 1
        up: list[Line] = []
        while j >= 0 and len(up) < 80:
            ln = lines[j]
            if id(ln) in cap_lines_ids or ln.is_heading or _is_prose(ln, text_width):
                break
            up.append(ln)
            j -= 1
        body = list(reversed(up))
    return extra, body, notes


def _row_kind(ln: Line) -> str:
    cells = [c[0] for c in ln.cells]
    if not cells:
        return "empty"
    numeric = sum(1 for c in cells if _is_numericish(c))
    if numeric >= 1 and len(cells) >= 2:
        return "data"
    if _ID_CELL_RE.match(cells[0]) and len(cells) >= 2:
        return "data"
    return "text"


def _columns_from_words(rows: list[Line]) -> list[tuple[float, float]]:
    """Colunas pelo "rio" de espaço em branco: intervalos de x que nenhuma
    PALAVRA de nenhuma linha de dados atravessa. Pega colunas estreitas
    mesmo quando o vão em cada linha é pequeno."""
    ivs = sorted((w.x0, w.x1, w.size) for ln in rows for w in ln.words)
    if not ivs:
        return []
    sizes = sorted(v[2] for v in ivs)
    size = sizes[len(sizes) // 2]
    cols: list[list[float]] = [[ivs[0][0], ivs[0][1]]]
    for a, b, _ in ivs[1:]:
        if a <= cols[-1][1] + max(0.3 * size, 1.8):
            cols[-1][1] = max(cols[-1][1], b)
        else:
            cols.append([a, b])
    return [(a, b) for a, b in cols]


def _columns_from(rows: list[Line]) -> list[tuple[float, float]]:
    """Colunas = intervalos de x que se sobrepõem entre as linhas de dados."""
    ivs = sorted((x0, x1) for ln in rows for _, x0, x1 in ln.cells)
    if not ivs:
        return []
    cols: list[list[float]] = [[ivs[0][0], ivs[0][1]]]
    for a, b in ivs[1:]:
        if a <= cols[-1][1] - 1.0:
            cols[-1][1] = max(cols[-1][1], b)
        else:
            cols.append([a, b])
    return [(a, b) for a, b in cols]


def _cells_by_columns(ln: Line, cols: list[tuple[float, float]]) -> list[tuple[str, float, float]]:
    """Recalcula as células de uma linha (ou bloco de linhas): palavras na
    mesma coluna formam uma célula (de cima para baixo); palavra larga que
    cobre várias colunas (cabeçalho) fica inteira."""
    if not cols:
        return ln.cells
    groups: dict[tuple[int, int], list] = {}
    for w in ln.words:
        hits = [k for k, (a, b) in enumerate(cols) if min(w.x1, b) - max(w.x0, a) > 0]
        if hits:
            key = (hits[0], hits[-1])
        else:
            cx = (w.x0 + w.x1) / 2
            k = min(range(len(cols)), key=lambda i: abs((cols[i][0] + cols[i][1]) / 2 - cx))
            key = (k, k)
        # junta com grupo existente que se sobreponha
        merged = None
        for g in list(groups):
            if g[1] >= key[0] and g[0] <= key[1]:
                merged = g
                break
        if merged is None:
            groups[key] = [w]
        else:
            ws = groups.pop(merged)
            ws.append(w)
            groups[(min(merged[0], key[0]), max(merged[1], key[1]))] = ws
    out = []
    for key in sorted(groups):
        ws = groups[key]  # ordem original: linha a linha, da esquerda para a direita
        out.append((" ".join(x.text for x in ws), min(x.x0 for x in ws), max(x.x1 for x in ws)))
    return out


def _assign(cells: list[tuple[str, float, float]], cols: list[tuple[float, float]]) -> list[list[str]]:
    out: list[list[str]] = [[] for _ in cols]
    for text, x0, x1 in cells:
        best, best_ov = None, 0.0
        hits = []
        for k, (a, b) in enumerate(cols):
            ov = min(x1, b) - max(x0, a)
            if ov > 0:
                hits.append(k)
            if ov > best_ov:
                best, best_ov = k, ov
        if best is None:
            # sem sobreposição: coluna de centro mais próximo
            cx = (x0 + x1) / 2
            best = min(range(len(cols)), key=lambda k: abs((cols[k][0] + cols[k][1]) / 2 - cx))
        out[best].append(text)
    return out


def _assign_header(cells: list[tuple[str, float, float]], cols: list[tuple[float, float]]) -> list[list[str]]:
    """No cabeçalho, uma célula larga (ex.: 'IC50 (µM)' sobre 3 colunas) vale
    para todas as colunas que cobre."""
    out: list[list[str]] = [[] for _ in cols]
    for text, x0, x1 in cells:
        hits = [k for k, (a, b) in enumerate(cols) if min(x1, b) - max(x0, a) > 0.25 * min(b - a, x1 - x0)]
        if not hits:
            cx = (x0 + x1) / 2
            hits = [min(range(len(cols)), key=lambda k: abs((cols[k][0] + cols[k][1]) / 2 - cx))]
        for k in hits:
            out[k].append(text)
    return out


def _leaf_kind(text: str) -> str:
    from .measures import find_measure, find_unit

    if not text.strip():
        return "vazio"
    if find_measure(text) or find_unit(text):
        return "medida"
    return "outro"


def _assign_group_header(cells: list[tuple[str, float, float]], cols: list[tuple[float, float]],
                         leaf: list[str], taken: list[bool]) -> list[list[str]]:
    """Linhas de cabeçalho de cima (grupos, ex.: 'T. cruzi' sobre EC50 e
    EC90; 'SI' sobre duas colunas). A célula vale para a coluna sob ela e se
    estende para a direita só sobre colunas sem rótulo de grupo cujo
    cabeçalho de baixo é do mesmo tipo (medida com medida, alvo com alvo),
    até a próxima célula do mesmo nível."""
    out: list[list[str]] = [[] for _ in cols]
    if not cells:
        return out
    cells = sorted(cells, key=lambda c: c[1])
    for i, (text, x0, x1) in enumerate(cells):
        nxt = cells[i + 1][1] if i + 1 < len(cells) else float("inf")
        w = max(x1 - x0, 10.0)
        start_kind = None
        for k, (a, b) in enumerate(cols):
            cx = (a + b) / 2
            under = min(b, x1) - max(a, x0) > 0 or x0 - 0.3 * w <= cx <= x1 + 0.3 * w
            if start_kind is None:
                if under:
                    out[k].append(text)
                    start_kind = _leaf_kind(leaf[k])
                continue
            if under and not out[k]:
                out[k].append(text)
                continue
            if (cx < nxt and a - x1 < 2.5 * w and not out[k] and not taken[k] and start_kind != "vazio"
                    and _leaf_kind(leaf[k]) == start_kind):
                out[k].append(text)
            else:
                break
    return out


def _merge_row_blocks(lines: list[Line]) -> tuple[list[Line], bool]:
    """Tabelas com desenho/imagem em cada linha: o nome fica numa linha de
    texto e os valores em outras logo acima/abaixo. Se o espaçamento vertical
    for 'bimodal' (vãos pequenos dentro do bloco e grandes entre blocos),
    junta as linhas de cada bloco numa só."""
    if len(lines) < 5:
        return lines, False
    gaps = [b.top - a.bottom for a, b in zip(lines, lines[1:])]
    hs = sorted(ln.bottom - ln.top for ln in lines)
    h = hs[len(hs) // 2] or 8.0
    small = [g for g in gaps if g < 0.9 * h]
    big = [g for g in gaps if g > 2.2 * h]
    if len(big) < 2 or len(small) < 2 or len(big) + len(small) < 0.85 * len(gaps):
        return lines, False
    blocks: list[list[Line]] = [[lines[0]]]
    for g, ln in zip(gaps, lines[1:]):
        if g > 2.2 * h:
            blocks.append([ln])
        else:
            blocks[-1].append(ln)
    if max(len(b) for b in blocks) > 8:
        return lines, False
    out = []
    for b in blocks:
        if len(b) == 1:
            out.append(b[0])
            continue
        words = [w for ln in b for w in ln.words]
        m = Line(page=b[0].page, number=b[0].number, text=" ".join(ln.text for ln in b),
                 x0=min(ln.x0 for ln in b), x1=max(ln.x1 for ln in b), top=min(ln.top for ln in b),
                 bottom=max(ln.bottom for ln in b), size=max(ln.size for ln in b), column=b[0].column,
                 words=words, cells=[c for ln in b for c in ln.cells], section=b[0].section,
                 flags=["bloco_de_linhas:" + ",".join(str(ln.number) for ln in b)])
        out.append(m)
    return out, True


_LAST_ROW_INFO: dict = {"texts": [], "ends": []}


def build_grid(cap: Caption, body: list[Line]) -> tuple[list[str], list[list[str]], list[int], list[str]]:
    """Devolve (cabeçalhos por coluna, linhas, nº da linha no PDF de cada
    linha da tabela, avisos)."""
    flags: list[str] = []
    body, merged = _merge_row_blocks(body)
    if merged:
        flags.append("linhas_em_blocos")
        # células provisórias por bloco: recalculadas pelas colunas abaixo
        for ln in body:
            if ln.flags and ln.flags[0].startswith("bloco_de_linhas"):
                ln.cells = _cells_by_columns(ln, _columns_from_words([ln])) if ln.words else ln.cells
    data_idx = [i for i, ln in enumerate(body) if _row_kind(ln) == "data"]
    if not data_idx:
        return [], [], [], ["tabela_sem_linhas_de_dados"]
    first = data_idx[0]
    header_lines = body[:first][-5:]
    data_lines = body[first:]
    data_rows = [ln for ln in data_lines if _row_kind(ln) == "data" and not _texty(ln)] or \
        [ln for ln in data_lines if _row_kind(ln) == "data"]
    cols_cells = _columns_from(data_rows)
    cols_words = _columns_from_words(data_rows)
    # o "rio" de espaço é mais fino; só não vale se picotar demais
    cols = cols_words if len(cols_cells) <= len(cols_words) <= max(2.5 * len(cols_cells), len(cols_cells) + 4) \
        else cols_cells
    # reparte as células de cada linha pelas colunas finais usando palavras
    for ln in body:
        ln.cells = _cells_by_columns(ln, cols)
    if len(cols) > 25:
        flags.append("colunas_demais")
    if len(cols) < 2:
        return [], [], [], ["tabela_com_uma_coluna"]
    # cabeçalho
    head_parts: list[list[str]] = [[] for _ in cols]
    leaf = [" ".join(p) for p in _assign_header(header_lines[-1].cells, cols)] if header_lines else [""] * len(cols)
    upper_taken = [False] * len(cols)
    for n_h, hl in enumerate(header_lines):
        last = n_h == len(header_lines) - 1
        if last:
            assigned = [[x] if x else [] for x in leaf]
        else:
            assigned = _assign_group_header(hl.cells, cols, leaf, upper_taken)
            for k, parts in enumerate(assigned):
                if parts:
                    upper_taken[k] = True
        for k, parts in enumerate(assigned):
            head_parts[k].extend(parts)
    headers = [" ".join(p).strip() for p in head_parts]
    # corpo, juntando linhas quebradas
    rows: list[list[str]] = []
    row_lines: list[int] = []
    row_texts: list[str] = []
    row_ends: list[int] = []
    for ln in data_lines:
        last_no = ln.number
        if ln.flags and ln.flags[0].startswith("bloco_de_linhas:"):
            last_no = int(ln.flags[0].split(":")[1].split(",")[-1])
        parts = _assign(ln.cells, cols)
        cells = [" ".join(p).strip() for p in parts]
        kind = _row_kind(ln)
        if rows:
            prev = rows[-1]
            first_empty = not cells[0]
            only_first = cells[0] and not any(cells[1:])
            prev_values_empty = prev[0] and not any(prev[1:])
            if kind == "data" and first_empty and prev_values_empty:
                # valores da linha cujo nome veio na linha de cima
                for k in range(1, len(cells)):
                    if cells[k]:
                        prev[k] = cells[k]
                row_texts[-1] += " " + ln.text
                row_ends[-1] = last_no
                continue
            if kind != "data":
                cont = only_first and (prev[0].rstrip().endswith(("-", "‐", ",", "(")) or cells[0][:1].islower()
                                       or (not re.search(r"\(\s*\w{1,4}\s*\)\s*$", prev[0]) and
                                           re.search(r"\(\s*\w{1,4}\s*\)\s*$", cells[0])))
                if cont or (first_empty and any(cells)):
                    for k in range(len(cells)):
                        if cells[k]:
                            prev[k] = dehyphenate_join([prev[k], cells[k]]) if prev[k] else cells[k]
                    row_texts[-1] += " " + ln.text
                    row_ends[-1] = last_no
                    continue
        rows.append(cells)
        row_lines.append(ln.number)
        row_texts.append(ln.text)
        row_ends.append(last_no)
    if len(rows) < 1:
        flags.append("tabela_vazia")
    _LAST_ROW_INFO["texts"], _LAST_ROW_INFO["ends"] = row_texts, row_ends
    return headers, rows, row_lines, flags


def find_tables(doc: PdfDoc, caps: list[Caption], body_size: float = 10.0) -> list[Table]:
    tables: list[Table] = []
    by_label: dict[str, Table] = {}
    for cap in caps:
        if cap.kind != "table":
            continue
        extra, body, notes = collect_table_lines(doc, cap, caps, body_size)
        caption = dehyphenate_join([cap.text] + [e.text for e in extra])
        _LAST_ROW_INFO["texts"], _LAST_ROW_INFO["ends"] = [], []
        headers, rows, row_lines, flags = build_grid(cap, body)
        r_texts = list(_LAST_ROW_INFO["texts"]) or [" ".join(r) for r in rows]
        r_ends = list(_LAST_ROW_INFO["ends"]) or list(row_lines)
        # linha que na verdade é nota de rodapé ("a Mean values ± SD ...")
        keep_r, keep_l, keep_t, keep_e, moved = [], [], [], [], []
        for r, ln_no, rt, re_ in zip(rows, row_lines, r_texts, r_ends):
            joined = " ".join(c for c in r if c).strip()
            toks = joined.split()
            if len(toks) >= 6 and re.match(r"^([a-h]|\*+|†|‡|\[[a-h]\])$", toks[0]) and \
                    sum(1 for x in toks if _VALUE_START_RE.match(x)) <= 0.3 * len(toks):
                moved.append(joined)
            else:
                keep_r.append(r)
                keep_l.append(ln_no)
                keep_t.append(rt)
                keep_e.append(re_)
        rows, row_lines = keep_r, keep_l
        page = cap.line.page
        t = Table(
            table_id=cap.label, file=doc.name, page=page, caption=caption,
            header=[headers] if headers else [], rows=rows,
            footnotes=moved + [n.text for n in notes], line_numbers=[ln.number for ln in body],
            flags=flags, row_line_numbers=row_lines, raw_lines=[ln.text for ln in body],
            row_texts=keep_t, row_line_ends=keep_e,
        )
        t.flags.append(f"paginas:{page}")
        if cap.is_continuation and cap.label in by_label:
            base = by_label[cap.label]
            base.rows.extend(rows)
            base.row_line_numbers.extend([-(page * 10000 + n) for n in row_lines])
            base.row_texts.extend(t.row_texts)
            base.row_line_ends.extend(t.row_line_ends)
            if not (headers and base.header and len(headers) == len(base.header[0])):
                base.flags.append("continuacao_com_colunas_diferentes")
            base.footnotes.extend(t.footnotes)
            base.raw_lines.extend(t.raw_lines)
            base.flags.append(f"paginas:{page}")
            continue
        if cap.label in by_label and not cap.is_continuation:
            # mesma tabela citada de novo (ex.: legenda repetida) -> trata como continuação
            base = by_label[cap.label]
            if not base.rows and rows:
                by_label[cap.label] = t
                tables[tables.index(base)] = t
            continue
        by_label[cap.label] = t
        tables.append(t)
    return tables


def row_location(table: Table, idx: int) -> tuple[int, int]:
    """(página, linha) de uma linha da tabela (lida com continuação)."""
    n = table.row_line_numbers[idx] if idx < len(table.row_line_numbers) else 0
    if n < 0:
        n = -n
        return n // 10000, n % 10000
    return table.page, n


def analyze(doc: PdfDoc) -> Structure:
    body = assign_sections(doc)
    caps = find_captions(doc)
    tables = find_tables(doc, caps, body)
    st = Structure(body_size=body, captions=caps, tables=tables)
    for p in doc.pages:
        for ln in p.lines:
            st.sections.setdefault(ln.section, []).append(ln)
    return st


def analyze_cached(doc: PdfDoc) -> Structure:
    """Analisa uma vez só por documento."""
    st = getattr(doc, "_structure", None)
    if st is None:
        st = analyze(doc)
        try:
            object.__setattr__(doc, "_structure", st)
        except Exception:
            pass
    return st
