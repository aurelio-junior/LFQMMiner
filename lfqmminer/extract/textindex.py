"""Índice de texto: junta as linhas do documento num texto contínuo, sem
perder de qual página/linha veio cada pedaço. É o que permite dizer
"página 4, linhas 12–14" para qualquer frase ou trecho."""

from __future__ import annotations

import bisect
import re
from dataclasses import dataclass, field

from ..models import Evidence, Line, PdfDoc
from ..text_norm import for_match

_ABBREV = {
    "al", "fig", "figs", "tab", "ca", "approx", "e.g", "i.e", "vs", "dr", "prof", "st", "spp", "sp", "var",
    "subsp", "no", "nos", "ref", "refs", "eq", "eqs", "cf", "etc", "resp", "ed", "eds", "vol", "pp", "p",
    "min", "max", "conc", "temp", "aprox", "ex", "obs", "nº", "n", "co", "inc", "ltd", "mol", "calcd", "found",
}


@dataclass
class Sentence:
    text: str
    start: int
    end: int
    section: str
    doc: "TextIndex"

    def evidence(self, method: str = "regra") -> Evidence:
        return self.doc.evidence(self.start, self.end, method)


@dataclass
class TextIndex:
    doc: PdfDoc
    text: str = ""
    starts: list[int] = field(default_factory=list)
    lines: list[Line] = field(default_factory=list)
    sentences: list[Sentence] = field(default_factory=list)

    @classmethod
    def build(cls, doc: PdfDoc, include_margin: bool = False) -> "TextIndex":
        ti = cls(doc=doc)
        parts: list[str] = []
        pos = 0
        for p in doc.pages:
            for ln in p.lines:
                if ln.is_margin and not include_margin:
                    continue
                ti.starts.append(pos)
                ti.lines.append(ln)
                parts.append(ln.text)
                pos += len(ln.text) + 1
        ti.text = "\n".join(parts)
        ti._split_sentences()
        return ti

    # ------------------------------------------------------------------
    def line_at(self, offset: int) -> Line:
        i = bisect.bisect_right(self.starts, offset) - 1
        return self.lines[max(0, min(i, len(self.lines) - 1))]

    def evidence(self, start: int, end: int, method: str = "regra") -> Evidence:
        a = self.line_at(start)
        b = self.line_at(max(start, end - 1))
        snippet = self.text[start:end].replace("\n", " ")
        return Evidence(
            file=self.doc.name, role=self.doc.role, page=a.page,
            page_label=self.doc.pages[a.page - 1].label if a.page - 1 < len(self.doc.pages) else "",
            line_start=a.number, line_end=b.number if b.page == a.page else a.number,
            snippet=snippet.strip()[:600], method=method,
        )

    def _split_sentences(self) -> None:
        t = self.text
        out: list[Sentence] = []
        start = 0
        n = len(t)
        i = 0
        while i < n:
            ch = t[i]
            boundary = False
            if ch in ".!?;" and i + 1 < n and t[i + 1] in " \n":
                j = i + 1
                while j < n and t[j] in " \n":
                    j += 1
                nxt = t[j] if j < n else ""
                if ch == ";":
                    boundary = False
                elif nxt and (nxt.isupper() or nxt in "([" or nxt.isdigit()):
                    word = re.search(r"([\wºª.]+)$", t[start:i])
                    w = word.group(1).lower().rstrip(".") if word else ""
                    if w in _ABBREV or (len(w) == 1 and w.isalpha()) or re.fullmatch(r"\d+", w or "x") and \
                            t[max(0, i - 6):i].lower().endswith(("fig", "table", "ref")):
                        boundary = False
                    else:
                        boundary = True
            # mudança de seção (título) também fecha a frase
            if ch == "\n":
                ln_next = self.line_at(i + 1)
                if ln_next.is_heading:
                    boundary = True
            if boundary:
                self._add(out, start, i + 1)
                start = i + 1
            i += 1
        self._add(out, start, n)
        self.sentences = out

    def _add(self, out: list[Sentence], a: int, b: int) -> None:
        while a < b and self.text[a] in " \n":
            a += 1
        while b > a and self.text[b - 1] in " \n":
            b -= 1
        if b - a < 3:
            return
        sec = self.line_at(a).section
        out.append(Sentence(text=self.text[a:b].replace("\n", " "), start=a, end=b, section=sec, doc=self))

    # ------------------------------------------------------------------
    def find(self, snippet: str) -> tuple[int, int, str] | None:
        """Procura um trecho no documento (tolerante a tipografia, espaços e
        hifenização). Devolve (início, fim, 'exato'|'aproximado')."""
        if not snippet or len(snippet.strip()) < 3:
            return None
        hay, mapping = _norm_with_map(self.text)
        needle, _ = _norm_with_map(snippet)
        if not needle:
            return None
        k = hay.find(needle)
        if k >= 0:
            return mapping[k], mapping[min(k + len(needle) - 1, len(mapping) - 1)] + 1, "exato"
        # sem espaços (PDFs que perdem/ganham espaços)
        hay2, map2 = _strip_spaces(hay, mapping)
        nd2 = needle.replace(" ", "")
        k = hay2.find(nd2)
        if k >= 0 and len(nd2) >= 6:
            return map2[k], map2[min(k + len(nd2) - 1, len(map2) - 1)] + 1, "exato"
        # aproximado: maior pedaço comum longo
        if len(nd2) >= 25:
            import difflib

            sm = difflib.SequenceMatcher(None, hay2, nd2, autojunk=False)
            m = sm.find_longest_match(0, len(hay2), 0, len(nd2))
            if m.size >= 0.8 * len(nd2):
                return map2[m.a], map2[min(m.a + m.size - 1, len(map2) - 1)] + 1, "aproximado"
        return None


def _norm_with_map(text: str) -> tuple[str, list[int]]:
    """Normaliza para comparação mantendo o mapa de posições originais.
    Junta hifenização de fim de linha ("-\\n")."""
    out: list[str] = []
    mp: list[int] = []
    i = 0
    n = len(text)
    prev_space = True
    while i < n:
        ch = text[i]
        if ch in "-­‐" and i + 1 < n and text[i + 1] == "\n":
            i += 2  # hífen de quebra de linha
            continue
        if ch.isspace():
            if not prev_space:
                out.append(" ")
                mp.append(i)
                prev_space = True
            i += 1
            continue
        f = for_match(ch)
        for c in f:
            out.append(c)
            mp.append(i)
        prev_space = False
        i += 1
    return "".join(out), mp


def _strip_spaces(s: str, mp: list[int]) -> tuple[str, list[int]]:
    out, m2 = [], []
    for c, p in zip(s, mp):
        if c != " ":
            out.append(c)
            m2.append(p)
    return "".join(out), m2
