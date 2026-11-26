"""Leitor de PDF do LFQMMiner.

Reconstrói linhas e ordem de leitura a partir dos CARACTERES do PDF, sem IA:

* palavras separadas pela distância real entre letras (PDFs de LaTeX não têm
  espaços gravados);
* subscritos e sobrescritos ficam na mesma linha (IC50 não vira "IC 50");
* corte recursivo XY: separa 1, 2, 3, 4... colunas e blocos de largura total
  (título, resumo, legendas) na ordem em que se lê;
* texto girado 90° (tabelas verticais) é desvirado e lido à parte;
* numeração de linha na margem (versões de revisão) é removida;
* cabeçalho e rodapé da página são marcados;
* glifos sem Unicode viram U+FFFD e a linha recebe aviso (nunca se adivinha).

Cada linha guarda página física, número da linha na página e coordenadas,
que é o que permite dizer ao usuário "página 4, linha 23".
"""

from __future__ import annotations

import hashlib
import re
import statistics
import time
from dataclasses import dataclass, field
from pathlib import Path

from ..models import Line, Page, PdfDoc, Word
from ..text_norm import UNMAPPED, clean_char_text, display

_BOLD_RE = re.compile(r"(bold|black|heavy|semibold|demi|\bbd\b|-bd|,b\b|-b$|medium|cmbx)", re.I)
_ITALIC_RE = re.compile(r"(italic|oblique|-it\b|ital|cmti|cmmi)", re.I)
_DIGITS_RE = re.compile(r"^\d{1,3}$")


@dataclass
class _Ch:
    text: str
    x0: float
    x1: float
    top: float
    bottom: float
    size: float
    font: str
    unmapped: bool = False
    is_space: bool = False

    @property
    def h(self) -> float:
        return max(self.bottom - self.top, 0.1)


@dataclass
class _Row:
    chars: list[_Ch] = field(default_factory=list)
    top: float = 0.0
    bottom: float = 0.0
    size: float = 0.0

    def add(self, c: _Ch) -> None:
        self.chars.append(c)
        if c.is_space:
            return
        if not self.size or c.size >= 0.85 * self.size:
            if not self.size or c.size > 1.15 * self.size:
                # primeiro caractere "grande" redefine a faixa da linha
                self.top, self.bottom, self.size = c.top, c.bottom, c.size
            else:
                self.top = min(self.top, c.top)
                self.bottom = max(self.bottom, c.bottom)
                self.size = max(self.size, c.size)

    @property
    def h(self) -> float:
        return max(self.bottom - self.top, 0.1)


@dataclass
class _Seg:
    chars: list[_Ch]
    x0: float
    x1: float
    top: float
    bottom: float
    size: float
    nwords: int = 1


# --------------------------------------------------------------------------
# Etapa 1: caracteres -> linhas (por sobreposição vertical)
# --------------------------------------------------------------------------

def _cluster_rows(chars: list[_Ch]) -> list[_Row]:
    rows: list[_Row] = []
    for c in sorted(chars, key=lambda c: (c.top, c.x0)):
        best, best_ratio = None, 0.0
        # só as linhas recentes podem receber o caractere
        for r in rows[-8:]:
            ov = min(c.bottom, r.bottom) - max(c.top, r.top)
            if ov <= 0:
                continue
            ratio = ov / min(c.h, r.h)
            # caractere pequeno (sub/sobrescrito) precisa de menos sobreposição
            need = 0.35 if c.size < 0.85 * r.size else 0.5
            if ratio >= need and ratio > best_ratio:
                best, best_ratio = r, ratio
        if best is None:
            best = _Row()
            rows.append(best)
        best.add(c)
    rows = [r for r in rows if any(not c.is_space for c in r.chars)]
    for r in rows:
        if not r.size:
            sizes = [c.size for c in r.chars if not c.is_space]
            r.size = max(sizes) if sizes else 1.0
            r.top = min(c.top for c in r.chars)
            r.bottom = max(c.bottom for c in r.chars)
        r.chars.sort(key=lambda c: c.x0)
    rows.sort(key=lambda r: r.top)
    return rows


def _split_segments(row: _Row, gap_em: float = 0.8) -> list[_Seg]:
    """Divide uma linha em pedaços separados por espaços largos
    (colunas do texto ou células de tabela)."""
    segs: list[_Seg] = []
    cur: list[_Ch] = []
    prev: _Ch | None = None
    for c in row.chars:
        if c.is_space:
            continue
        if prev is not None:
            gap = c.x0 - prev.x1
            ref = max(min(prev.size, c.size), 4.0)
            if gap > max(gap_em * ref, 4.0):
                segs.append(_make_seg(cur))
                cur = []
        cur.append(c)
        prev = c
    if cur:
        segs.append(_make_seg(cur))
    return segs


def _make_seg(chs: list[_Ch]) -> _Seg:
    nw = 1
    for a, b in zip(chs, chs[1:]):
        if b.x0 - a.x1 > 0.16 * max(min(a.size, b.size), 3.0):
            nw += 1
    return _Seg(
        chars=chs,
        x0=min(c.x0 for c in chs),
        x1=max(c.x1 for c in chs),
        top=min(c.top for c in chs),
        bottom=max(c.bottom for c in chs),
        size=max(c.size for c in chs),
        nwords=nw,
    )


# --------------------------------------------------------------------------
# Etapa 2: corte recursivo XY -> blocos em ordem de leitura
# --------------------------------------------------------------------------

@dataclass
class _Block:
    segs: list[_Seg]
    col: int = 0
    ncols: int = 1


def _bands(segs: list[_Seg]) -> list[list[_Seg]]:
    ys = sorted(segs, key=lambda s: s.top)
    med_h = statistics.median([s.bottom - s.top for s in segs]) or 1.0
    bands: list[list[_Seg]] = [[ys[0]]]
    bottom = ys[0].bottom
    for s in ys[1:]:
        if s.top > bottom + 0.1 * med_h:
            bands.append([s])
            bottom = s.bottom
        else:
            bands[-1].append(s)
            bottom = max(bottom, s.bottom)
    return bands


def _prose_like(side: list[_Seg], page_w: float, min_words: float = 3.5,
                min_w: float = 0.12) -> bool:
    """Colunas de texto corrido: pedaços largos e com várias palavras.
    Colunas de tabela (números, nomes curtos) não passam."""
    if len(side) < 3:
        return False
    w = statistics.median([s.x1 - s.x0 for s in side])
    nw = statistics.median([s.nwords for s in side])
    return w >= min_w * page_w and nw >= min_words


def _sides_ok(left: list[_Seg], right: list[_Seg], page_w: float,
              x: float | None = None) -> bool:
    """Um lado com texto corrido e o outro pelo menos com frases curtas
    (cobre colunas normais e a barra lateral de editoras como a MDPI).
    Só conta os pedaços encostados na calha: lixo na borda da página
    (marca d'água vertical, carimbos) não atrapalha."""
    if x is not None:
        left = [s for s in left if s.x1 >= x - 0.12 * page_w]
        right = [s for s in right if s.x0 <= x + 0.06 * page_w]
    strong_l = _prose_like(left, page_w)
    strong_r = _prose_like(right, page_w)
    weak_l = _prose_like(left, page_w, 2.5, 0.10)
    weak_r = _prose_like(right, page_w, 2.5, 0.10)
    return (strong_l and weak_r) or (strong_r and weak_l)


def _vertical_gaps(segs: list[_Seg], page_w: float) -> list[float]:
    """Calhas verticais que NENHUM pedaço atravessa, com texto dos dois
    lados (assim tabelas não são picotadas em colunas)."""
    x0 = min(s.x0 for s in segs)
    x1 = max(s.x1 for s in segs)
    if x1 - x0 < 60:
        return []
    ivs = sorted((s.x0, s.x1) for s in segs)
    gaps: list[tuple[float, float]] = []
    reach = ivs[0][1]
    for a, b in ivs[1:]:
        if a > reach:
            gaps.append((reach, a))
        reach = max(reach, b)
    cuts: list[float] = []
    bounds = [g for g in gaps if g[1] - g[0] >= 6]
    for i, (g0, g1) in enumerate(bounds):
        lo = bounds[i - 1][1] if i > 0 else x0 - 1
        hi = bounds[i + 1][0] if i + 1 < len(bounds) else x1 + 1
        left = [s for s in segs if s.x1 <= g0 + 0.5 and s.x0 >= lo - 0.5]
        right = [s for s in segs if s.x0 >= g1 - 0.5 and s.x1 <= hi + 0.5]
        if _sides_ok(left, right, page_w, (g0 + g1) / 2):
            cuts.append((g0 + g1) / 2)
    return cuts


def _candidate_gutters(segs: list[_Seg], page_w: float) -> list[float]:
    """Calhas prováveis mesmo quando algumas faixas (título, afiliações,
    legenda larga) as atravessam: procura, para cada posição x, a maior
    sequência de faixas consecutivas que NÃO cruzam x e têm texto dos dois
    lados."""
    x0 = min(s.x0 for s in segs)
    x1 = max(s.x1 for s in segs)
    width = x1 - x0
    if width < 120:
        return []
    bands = _bands(segs)
    if len(bands) < 3:
        return []
    scored: list[tuple[float, int]] = []
    step = 2.0
    x = x0 + 0.1 * width
    while x < x1 - 0.1 * width:
        best_left: list[_Seg] = []
        best_right: list[_Seg] = []
        best_both = 0
        run_l: list[_Seg] = []
        run_r: list[_Seg] = []
        both = 0
        for b in bands:
            if any(s.x0 < x - 3 and s.x1 > x + 3 for s in b):
                if both > best_both:
                    best_both, best_left, best_right = both, run_l, run_r
                run_l, run_r, both = [], [], 0
                continue
            lf = [s for s in b if s.x1 <= x]
            rt = [s for s in b if s.x0 >= x]
            run_l = run_l + lf
            run_r = run_r + rt
            if lf and rt:
                both += 1
        if both > best_both:
            best_both, best_left, best_right = both, run_l, run_r
        if best_both >= 3 and _sides_ok(best_left, best_right, page_w, x):
            scored.append((x, best_both))
        x += step
    if not scored:
        return []
    # intervalos contíguos -> melhor posição de cada um
    groups: list[list[tuple[float, int]]] = []
    for item in scored:
        if groups and item[0] - groups[-1][-1][0] <= step * 1.5:
            groups[-1].append(item)
        else:
            groups.append([item])
    cands = []
    for g in groups:
        top = max(v for _, v in g)
        xs = [x for x, v in g if v == top]
        cands.append(((xs[0] + xs[-1]) / 2, top))
    gmax = max(v for _, v in cands)
    cands = [c for c in cands if c[1] >= max(3, 0.3 * gmax)]
    # calhas muito próximas: fica a mais forte
    cands.sort(key=lambda c: -c[1])
    out: list[float] = []
    for x, _v in cands:
        if all(abs(x - o) > 0.12 * page_w for o in out):
            out.append(x)
    return sorted(out)


def _split_at_gutters(segs: list[_Seg], gutters: list[float]) -> list[_Seg]:
    """Um pedaço que atravessa a calha só porque o espaço entre as colunas
    é estreito naquela linha é cortado no vão que contém a calha."""
    out: list[_Seg] = []
    for s in segs:
        pieces = [s]
        for g in gutters:
            nxt: list[_Seg] = []
            for p in pieces:
                if not (p.x0 < g < p.x1):
                    nxt.append(p)
                    continue
                cut = None
                for i in range(1, len(p.chars)):
                    a, b = p.chars[i - 1], p.chars[i]
                    if a.x1 <= g + 2 and b.x0 >= g - 2 and b.x0 - a.x1 >= 2.5:
                        cut = i
                        break
                if cut is None:
                    nxt.append(p)
                else:
                    nxt.append(_make_seg(p.chars[:cut]))
                    nxt.append(_make_seg(p.chars[cut:]))
            pieces = nxt
        out.extend(pieces)
    return out


def _xy_cut(segs: list[_Seg], page_w: float, depth: int = 0,
            col: int = 0, ncols: int = 1) -> list[_Block]:
    if not segs:
        return []
    if depth > 30 or len(segs) == 1:
        return [_Block(segs, col, ncols)]

    cuts = _vertical_gaps(segs, page_w)
    if cuts:
        parts: list[list[_Seg]] = [[] for _ in range(len(cuts) + 1)]
        for s in segs:
            cx = (s.x0 + s.x1) / 2
            parts[sum(1 for g in cuts if cx > g)].append(s)
        out: list[_Block] = []
        k = len(parts)
        for i, p in enumerate(parts):
            out.extend(_xy_cut(p, page_w, depth + 1, i, k))
        return out

    gutters = _candidate_gutters(segs, page_w)
    if not gutters:
        return [_Block(segs, col, ncols)]
    segs = _split_at_gutters(segs, gutters)
    bands = _bands(segs)
    if len(bands) == 1:
        return [_Block(segs, col, ncols)]
    regions: list[list[_Seg]] = []
    cur: list[_Seg] = []
    for b in bands:
        sep = any(s.x0 < g < s.x1 for s in b for g in gutters)
        if sep:
            if cur:
                regions.append(cur)
                cur = []
            regions.append(b)
        else:
            cur.extend(b)
    if cur:
        regions.append(cur)
    if len(regions) == 1:
        # calha confiável, mas algo pequeno dentro dela (número da página,
        # chamada de nota) impede o corte "limpo": corta pelo centro.
        parts: list[list[_Seg]] = [[] for _ in range(len(gutters) + 1)]
        for s in segs:
            cx = (s.x0 + s.x1) / 2
            parts[sum(1 for g in gutters if cx > g)].append(s)
        parts = [p for p in parts if p]
        if len(parts) == 1:
            return [_Block(segs, col, ncols)]
        out: list[_Block] = []
        for i, p in enumerate(parts):
            out.extend(_xy_cut(p, page_w, depth + 1, i, len(parts)))
        return out
    out = []
    for reg in regions:
        out.extend(_xy_cut(reg, page_w, depth + 1, col, ncols))
    return out


# --------------------------------------------------------------------------
# Etapa 3: bloco -> linhas com palavras
# --------------------------------------------------------------------------

def _line_gap_factor(chs: list[_Ch]) -> float:
    """Limiar de separação de palavras, em frações do tamanho da fonte.

    Padrão 0,16 em. Linhas muito comprimidas (justificação apertada, comum
    em PDFs do InDesign sem caractere de espaço) têm espaço entre palavras
    menor que isso; nelas o limiar é recalculado a partir da distribuição
    dos vãos da própria linha (vão de letra ≈ mediana; vão de palavra bem
    acima dela)."""
    real = [c for c in chs if not c.is_space]
    if len(real) < 15 or any(c.is_space for c in chs):
        return 0.16
    gaps = []
    for a, b in zip(real, real[1:]):
        ref = max(min(a.size, b.size), 3.0)
        gaps.append((b.x0 - a.x1) / ref)
    if not gaps:
        return 0.16
    words = 1 + sum(1 for g in gaps if g > 0.16)
    if len(real) / words <= 11:
        return 0.16
    srt = sorted(gaps)
    med = srt[len(srt) // 2]
    mad = sorted(abs(g - med) for g in gaps)[len(gaps) // 2]
    thr = max(med + 0.07, med + 4 * mad)
    return min(0.16, thr)


def _words_from_chars(chs: list[_Ch]) -> list[Word]:
    words: list[Word] = []
    cur: list[_Ch] = []
    prev: _Ch | None = None

    def flush() -> None:
        if not cur:
            return
        txt = "".join(c.text for c in cur)
        real = [c for c in cur if not c.is_space]
        n = len(real) or 1
        bold = sum(1 for c in real if _BOLD_RE.search(c.font)) / n >= 0.6
        italic = sum(1 for c in real if _ITALIC_RE.search(c.font)) / n >= 0.6
        words.append(Word(
            text=display(txt), x0=min(c.x0 for c in real), x1=max(c.x1 for c in real),
            top=min(c.top for c in real), bottom=max(c.bottom for c in real),
            size=max(c.size for c in real), bold=bold, italic=italic,
            unmapped=any(c.unmapped for c in real),
        ))

    thr_factor = _line_gap_factor(chs)
    for c in chs:
        if c.is_space:
            flush()
            cur = []
            prev = None
            continue
        if prev is not None:
            gap = c.x0 - prev.x1
            ref = max(min(prev.size, c.size), 3.0)
            if gap > thr_factor * ref:
                flush()
                cur = []
        cur.append(c)
        prev = c
    flush()
    return [w for w in words if w.text.strip()]


def _cells(ws: list[Word], size: float) -> list[tuple[str, float, float]]:
    """Agrupa palavras em 'células': vão maior que ~0,6 em separa células
    (é o que distingue colunas de uma tabela de palavras de uma frase)."""
    cells: list[tuple[str, float, float]] = []
    cur: list[Word] = []
    for w in ws:
        if cur and w.x0 - cur[-1].x1 > max(0.6 * size, 3.5):
            cells.append((" ".join(x.text for x in cur), cur[0].x0, cur[-1].x1))
            cur = []
        cur.append(w)
    if cur:
        cells.append((" ".join(x.text for x in cur), cur[0].x0, cur[-1].x1))
    return cells


def _block_lines(block: _Block, page_no: int) -> list[Line]:
    chars = [c for s in block.segs for c in s.chars]
    rows = _cluster_rows(chars)
    lines: list[Line] = []
    col = "full" if block.ncols == 1 else f"{block.col + 1}/{block.ncols}"
    for r in rows:
        ws = _words_from_chars(r.chars)
        if not ws:
            continue
        text = " ".join(w.text for w in ws)
        ln = Line(
            page=page_no, number=0, text=text,
            x0=min(w.x0 for w in ws), x1=max(w.x1 for w in ws),
            top=min(w.top for w in ws), bottom=max(w.bottom for w in ws),
            size=r.size, column=col, words=ws, cells=_cells(ws, r.size),
        )
        if UNMAPPED in text:
            ln.flags.append("caractere_nao_mapeado")
        lines.append(ln)
    return lines


# --------------------------------------------------------------------------
# Leitura de uma página
# --------------------------------------------------------------------------

def _orientation(ch: dict) -> int:
    """0 = normal, 90 = girado anti-horário (lê de baixo p/ cima),
    270 = girado horário (lê de cima p/ baixo), 180 = de cabeça para baixo."""
    if ch.get("upright", True):
        m = ch.get("matrix")
        if m and m[0] < 0:
            return 180
        return 0
    m = ch.get("matrix") or (0, 1, -1, 0, 0, 0)
    b = m[1]
    return 90 if b > 0 else 270


def _to_ch(ch: dict, rot: int, W: float, H: float) -> _Ch | None:
    raw = ch.get("text", "")
    txt, unm = clean_char_text(raw)
    if txt == "":
        return None
    x0, x1, top, bottom = ch["x0"], ch["x1"], ch["top"], ch["bottom"]
    size = float(ch.get("size") or (bottom - top) or 1.0)
    if rot == 90:  # gira a folha 90° no sentido horário para ler
        x0, x1, top, bottom = H - bottom, H - top, x0, x1
    elif rot == 270:
        x0, x1, top, bottom = top, bottom, W - x1, W - x0
    elif rot == 180:
        x0, x1, top, bottom = W - x1, W - x0, H - bottom, H - top
    return _Ch(text=txt, x0=x0, x1=x1, top=top, bottom=bottom, size=abs(size),
               font=str(ch.get("fontname", "")), unmapped=unm, is_space=txt.isspace())


def _strip_margin_digit_chars(chars: list[_Ch], W: float) -> tuple[list[_Ch], int]:
    """Remove numeração de linha nas margens (manuscritos/provas): na faixa
    externa, grupos de caracteres na mesma altura formados só por dígitos."""
    out: list[_Ch] = []
    for side in ("l", "r"):
        zone = [c for c in chars if not c.is_space and
                (c.x1 < 0.085 * W if side == "l" else c.x0 > 0.915 * W)]
        by_row: dict[int, list[_Ch]] = {}
        for c in zone:
            by_row.setdefault(int(round((c.top + c.bottom) / 2)), []).append(c)
        rows = [v for v in by_row.values() if all(c.text.isdigit() for c in v)]
        if len(rows) >= 10:
            for v in rows:
                out.extend(v)
    if not out:
        return chars, 0
    ids = {id(c) for c in out}
    return [c for c in chars if id(c) not in ids], len(out)


def _layer_ids(page, n_chars: int) -> list[int]:
    """Para cada caractere (na ordem de page.chars), o número da 'camada':
    0 = conteúdo direto da página; k = k-ésimo objeto de formulário
    (Form XObject) onde o caractere está desenhado."""
    try:
        from pdfminer.layout import LTChar, LTFigure
    except Exception:  # pragma: no cover
        return [0] * n_chars
    ids: list[int] = []
    counter = [0]

    def walk(obj, layer: int) -> None:
        for c in obj:
            if isinstance(c, LTChar):
                ids.append(layer)
            elif isinstance(c, LTFigure):
                counter[0] += 1
                walk(c, counter[0])
            elif hasattr(c, "__iter__") and not isinstance(c, str):
                walk(c, layer)

    try:
        walk(page.layout, 0)
    except Exception:
        return [0] * n_chars
    if len(ids) != n_chars:
        return [0] * n_chars
    return ids


def _overlap_ratio(c: dict, d: dict) -> float:
    ix = min(c["x1"], d["x1"]) - max(c["x0"], d["x0"])
    iy = min(c["bottom"], d["bottom"]) - max(c["top"], d["top"])
    if ix <= 0 or iy <= 0:
        return 0.0
    ac = max(c["x1"] - c["x0"], 0.1) * max(c["bottom"] - c["top"], 0.1)
    ad = max(d["x1"] - d["x0"], 0.1) * max(d["bottom"] - d["top"], 0.1)
    return ix * iy / min(ac, ad)


def _grid(chars: list[dict], cell: float = 12.0) -> dict[tuple[int, int], list[int]]:
    g: dict[tuple[int, int], list[int]] = {}
    for i, c in enumerate(chars):
        g.setdefault((int(c["x0"] // cell), int(c["top"] // cell)), []).append(i)
    return g


def _neighbors(g, c: dict, cell: float = 12.0):
    gx, gy = int(c["x0"] // cell), int(c["top"] // cell)
    for dx in (-1, 0, 1):
        for dy in (-1, 0, 1):
            yield from g.get((gx + dx, gy + dy), ())


def _remove_hidden_layers(page, chars: list[dict], render=None) -> tuple[list[dict], int, int]:
    """Trata dois defeitos comuns de PDF:

    1. camada de texto escondida (ex.: página antiga embutida como 'figura'
       e recortada, como em alguns PDFs da MDPI): se uma camada se sobrepõe
       ao texto de outra, a página é renderizada e confere-se se as letras
       dessa camada têm tinta de verdade; sem tinta = invisível = descartada;
    2. negrito "falso" (mesmo caractere desenhado 2x no mesmo lugar): fica
       uma cópia só.

    Devolve (caracteres, n_duplicados, n_escondidos)."""
    n = len(chars)
    if n < 30:
        return chars, 0, 0
    layers = _layer_ids(page, n)
    g = _grid(chars)
    hidden: set[int] = set()
    layer_set = sorted(set(layers))
    if len(layer_set) > 1:
        # quantos caracteres de cada camada colidem com OUTRA camada
        collide: dict[int, set[int]] = {}
        for i, c in enumerate(chars):
            if not c.get("text", "").strip():
                continue
            for j in _neighbors(g, c):
                if layers[j] == layers[i] or not chars[j].get("text", "").strip():
                    continue
                if _overlap_ratio(c, chars[j]) > 0.3:
                    collide.setdefault(layers[i], set()).add(i)
                    break
        suspects = [L for L, v in collide.items() if L != 0 and len(v) >= 20]
        if suspects and render is not None:
            img = render()
            if img is not None:
                for L in suspects:
                    masked = _mask_other_layers(img, page, chars, layers, L)
                    idx = [i for i in range(n) if layers[i] == L]
                    txt = [i for i in idx if chars[i].get("text", "").strip()]
                    free = [i for i in txt if i not in collide.get(L, set())]
                    sample = free if len(free) >= 10 else txt
                    ink = {i: _has_ink(masked, page, chars[i]) for i in sample}
                    ratio = (sum(ink.values()) / len(ink)) if ink else 0.0
                    if ratio >= 0.6:
                        continue  # camada visível (ex.: rótulos de figura)
                    # camada escondida: só sobrevivem letras com tinta e longe
                    # do texto das outras camadas (rótulos de figuras reais)
                    rescued: list[int] = []
                    for i in idx:
                        c = chars[i]
                        if not c.get("text", "").strip():
                            hidden.add(i)
                            continue
                        if i in collide.get(L, set()) or _near_other_layer(g, chars, layers, i) \
                                or not _has_ink(masked, page, c, strong=True):
                            hidden.add(i)
                        else:
                            rescued.append(i)
                    # letra solta não é rótulo de figura: precisa de vizinhas
                    for i in rescued:
                        c = chars[i]
                        size = max(c["bottom"] - c["top"], 4.0)
                        mates = sum(1 for j in rescued if j != i
                                    and abs(chars[j]["top"] - c["top"]) < 0.5 * size
                                    and abs(chars[j]["x0"] - c["x0"]) < 4 * size)
                        if mates < 2:
                            hidden.add(i)
    dup: set[int] = set()
    for i, c in enumerate(chars):
        if i in hidden or i in dup:
            continue
        t = c.get("text", "")
        if not t.strip():
            continue
        for j in _neighbors(g, c):
            if j <= i or j in hidden or layers[j] != layers[i]:
                continue
            if chars[j].get("text", "") == t and _overlap_ratio(c, chars[j]) > 0.6:
                dup.add(j)
    drop = dup | hidden
    if not drop:
        return chars, 0, 0
    return [c for i, c in enumerate(chars) if i not in drop], len(dup), len(hidden)


def _near_other_layer(g, chars: list[dict], layers: list[int], i: int) -> bool:
    c = chars[i]
    size = max(c["bottom"] - c["top"], 4.0)
    gx, gy = int(c["x0"] // 12.0), int(c["top"] // 12.0)
    for dx in (-2, -1, 0, 1, 2):
        for dy in (-2, -1, 0, 1, 2):
            for j in g.get((gx + dx, gy + dy), ()):
                if layers[j] == layers[i] or not chars[j].get("text", "").strip():
                    continue
                d = chars[j]
                vdist = max(d["top"] - c["bottom"], c["top"] - d["bottom"], 0)
                hdist = max(d["x0"] - c["x1"], c["x0"] - d["x1"], 0)
                if vdist < 1.6 * size and hdist < 3.0 * size:
                    return True
    return False


def _mask_other_layers(img, page, chars: list[dict], layers: list[int], keep: int):
    from PIL import ImageDraw

    out = img.copy()
    dr = ImageDraw.Draw(out)
    W, H = out.size
    sx, sy = W / float(page.width), H / float(page.height)
    for c, L in zip(chars, layers):
        if L == keep:
            continue
        dr.rectangle([(c["x0"] - 0.6) * sx, (c["top"] - 0.6) * sy,
                      (c["x1"] + 0.6) * sx, (c["bottom"] + 0.6) * sy], fill=255)
    return out


def _has_ink(img, page, c: dict, strong: bool = False) -> bool:
    """O retângulo do caractere tem pixels escuros na página renderizada?"""
    W, H = img.size
    sx, sy = W / float(page.width), H / float(page.height)
    x0, x1 = int(max(c["x0"], 0) * sx), int(min(c["x1"], float(page.width)) * sx)
    y0, y1 = int(max(c["top"], 0) * sy), int(min(c["bottom"], float(page.height)) * sy)
    if x1 <= x0 or y1 <= y0:
        return False  # fora da página: invisível
    box = img.crop((x0, y0, x1 + 1, y1 + 1))
    hist = box.histogram()
    total = sum(hist) or 1
    dark = sum(hist[:170])
    return dark / total >= (0.12 if strong else 0.04)


def read_page(page, page_no: int, render=None) -> Page:
    """Lê uma página. `render` é uma função opcional que devolve a página
    renderizada em tons de cinza (PIL), usada só para checar visibilidade."""
    W, H = float(page.width), float(page.height)
    pg = Page(number=page_no, width=W, height=H)
    groups: dict[int, list[_Ch]] = {}
    raw_chars, n_dup, n_hidden = _remove_hidden_layers(page, list(page.chars), render)
    if n_dup:
        pg.flags.append(f"caracteres_duplicados_removidos:{n_dup}")
    if n_hidden:
        pg.flags.append(f"camada_de_texto_escondida_removida:{n_hidden}")
    for ch in raw_chars:
        rot = _orientation(ch)
        c = _to_ch(ch, rot, W, H)
        if c is not None:
            groups.setdefault(rot, []).append(c)
    if 0 in groups:
        groups[0], removed = _strip_margin_digit_chars(groups[0], W)
        if removed:
            pg.flags.append(f"numeracao_de_margem_removida:{removed}")
    total = sum(len(v) for v in groups.values())
    if total < 20:
        pg.has_text = False
        pg.flags.append("sem_texto")
        return pg

    all_lines: list[Line] = []
    for rot in sorted(groups, key=lambda r: (r != 0, r)):
        chars = groups[rot]
        if len(chars) < 5:
            continue
        w_frame = H if rot in (90, 270) else W
        rows = _cluster_rows(chars)
        segs = [s for r in rows for s in _split_segments(r)]
        blocks = _xy_cut(segs, w_frame)
        for b in blocks:
            for ln in _block_lines(b, page_no):
                if rot:
                    ln.flags.append(f"texto_girado_{rot}")
                    ln.column = "girado"
                all_lines.append(ln)
        if rot:
            pg.rotated = True
        ncols = max((b.ncols for b in blocks), default=1)
        if rot == 0:
            pg.columns = ncols

    # cabeçalho/rodapé e numeração
    for i, ln in enumerate(all_lines, start=1):
        ln.number = i
        if "texto_girado" not in " ".join(ln.flags):
            if ln.bottom < 0.075 * H or ln.top > 0.93 * H:
                ln.is_margin = True
    pg.lines = all_lines
    pg.label = _page_label(all_lines)
    return pg


def _page_label(lines: list[Line]) -> str:
    """Número impresso da página (ex.: '502'), se houver no topo/rodapé."""
    for ln in [x for x in lines if x.is_margin]:
        m = re.fullmatch(r"\s*(\d{1,5})\s*", ln.text)
        if m:
            return m.group(1)
        m = re.search(r"(?:^|\s)(\d{1,5})\s*(?:of|de)\s*\d{1,5}\s*$", ln.text)
        if m:
            return m.group(1)
    return ""


def _mark_running_lines(doc: PdfDoc) -> None:
    """Cabeçalhos e rodapés repetidos (nome da revista, 'Downloaded from',
    número da página...) em várias páginas viram margem."""
    if len(doc.pages) < 3:
        return
    from collections import Counter

    def key(t: str) -> str:
        return re.sub(r"\d+", "#", t.lower()).strip()[:60]

    cnt: Counter = Counter()
    for p in doc.pages:
        seen = set()
        for ln in p.lines:
            if ln.top < 0.12 * p.height or ln.bottom > 0.88 * p.height or ln.column == "girado":
                k = key(ln.text)
                if len(k) >= 3 and k not in seen:
                    cnt[k] += 1
                    seen.add(k)
    need = max(3, int(0.4 * len(doc.pages)))
    common = {k for k, v in cnt.items() if v >= need}
    for p in doc.pages:
        for ln in p.lines:
            if (ln.top < 0.12 * p.height or ln.bottom > 0.88 * p.height or ln.column == "girado") \
                    and key(ln.text) in common:
                ln.is_margin = True


def _open_pdfium(path: Path):
    try:
        import pypdfium2 as pdfium
        return pdfium.PdfDocument(str(path))
    except Exception:
        return None


def _renderer(pdfium_doc, index: int):
    if pdfium_doc is None:
        return None

    def render():
        try:
            pg = pdfium_doc[index]
            img = pg.render(scale=1.5, grayscale=True).to_pil().convert("L")
            return img
        except Exception:
            return None

    return render


def sha256_file(path: str | Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def read_pdf(path: str | Path, max_pages: int | None = None) -> PdfDoc:
    """Lê um PDF inteiro. Nunca levanta exceção por PDF ruim: os erros
    ficam em doc.errors e as páginas problemáticas recebem aviso."""
    import pdfplumber

    t0 = time.time()
    path = Path(path)
    doc = PdfDoc(path=str(path), name=path.name, sha256="", n_pages=0)
    try:
        doc.sha256 = sha256_file(path)
    except OSError as e:
        doc.errors.append(f"arquivo_inacessivel: {e}")
        return doc
    try:
        pdfium_doc = _open_pdfium(path)
        with pdfplumber.open(str(path)) as pdf:
            doc.n_pages = len(pdf.pages)
            doc.metadata = {k: str(v) for k, v in (pdf.metadata or {}).items()
                            if isinstance(v, (str, int, float))}
            for i, page in enumerate(pdf.pages, start=1):
                if max_pages and i > max_pages:
                    break
                try:
                    doc.pages.append(read_page(page, i, _renderer(pdfium_doc, i - 1)))
                except Exception as e:  # página quebrada não derruba o resto
                    p = Page(number=i, width=float(page.width), height=float(page.height),
                             has_text=False)
                    p.flags.append(f"erro_leitura: {type(e).__name__}: {e}")
                    doc.pages.append(p)
                finally:
                    try:
                        page.flush_cache()
                    except Exception:
                        pass
    except Exception as e:
        doc.errors.append(f"pdf_invalido: {type(e).__name__}: {e}")
    _mark_running_lines(doc)
    doc.read_seconds = round(time.time() - t0, 2)
    return doc
