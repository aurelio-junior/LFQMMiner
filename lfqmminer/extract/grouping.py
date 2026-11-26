"""Junta cada artigo com seus suplementos.

O usuário pode subir tudo misturado (artigos, suplementos, em qualquer
ordem e com qualquer nome). Regras, em ordem de força:
1. o suplemento cita o DOI do artigo;
2. o título na 1ª página do suplemento é parecido com o do artigo;
3. os nomes dos arquivos são parecidos;
Suplemento sem par vira um "artigo" à parte, com aviso.
"""

from __future__ import annotations

import difflib
import re
from dataclasses import dataclass, field

from ..models import PdfDoc
from .doi import find_candidates, guess_title, title_similarity

_SUPP_NAME_RE = re.compile(
    r"(supp|suppl|supplement|supporting|[_\-\s]si[_\-\s.]|^si[_\-\s]|esi|mmc\d|_s\d+\.|appendix|apendice|apêndice|"
    r"anexo|suplementar|suplemento|complementar|material[_\-\s]?suplementar)",
    re.I,
)
_SUPP_TEXT_RE = re.compile(
    r"(supporting information|supplementary (information|material|materials|data|file)|electronic supplementary|"
    r"supplemental (information|material)|material suplementar|informa[çc][ãa]o suplementar|"
    r"informaci[óo]n (suplementaria|complementaria)|material complementario|informations? suppl[ée]mentaires?|"
    r"zusatzinformation|appendix a|ap[êe]ndice)",
    re.I,
)


@dataclass
class ArticleGroup:
    key: str
    main: PdfDoc | None
    supplements: list[PdfDoc] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)

    @property
    def docs(self) -> list[PdfDoc]:
        return ([self.main] if self.main else []) + self.supplements


def detect_role(doc: PdfDoc) -> str:
    first_text = " ".join(ln.text for p in doc.pages[:1] for ln in p.lines[:25])
    name_hit = bool(_SUPP_NAME_RE.search(doc.name))
    text_hit = bool(_SUPP_TEXT_RE.search(first_text[:1500]))
    has_abstract = any(ln.section == "resumo" for p in doc.pages[:2] for ln in p.lines)
    has_refs = any(ln.section == "referencias" for p in doc.pages for ln in p.lines)
    # "Supporting information for this article is available..." aparece em
    # artigos normais: só conta se o resto não parecer artigo
    if (name_hit and not (has_abstract and has_refs)) or (text_hit and not has_abstract):
        return "suplemento"
    return "artigo"


def group_documents(docs: list[PdfDoc]) -> list[ArticleGroup]:
    for d in docs:
        d.role = detect_role(d)
    mains = [d for d in docs if d.role == "artigo"]
    supps = [d for d in docs if d.role == "suplemento"]
    groups = [ArticleGroup(key=_key(d), main=d) for d in mains]
    main_dois = {}
    for g in groups:
        c = find_candidates(g.main)
        main_dois[id(g)] = {x.doi.lower() for x in c[:2] if x.score > 0}
    titles = {id(g): guess_title(g.main) for g in groups}
    for s in supps:
        s_dois = {x.doi.lower() for x in find_candidates(s)}
        s_text = " ".join(ln.text for p in s.pages[:2] for ln in p.lines[:40])
        best, why = None, ""
        for g in groups:
            if main_dois[id(g)] & s_dois:
                best, why = g, "DOI"
                break
        if best is None:
            scored = [(title_similarity(titles[id(g)], s_text[:600]), g) for g in groups if titles[id(g)]]
            scored = [x for x in scored if x[0] >= 0.55]
            if scored:
                best, why = max(scored, key=lambda x: x[0])[1], "título"
        if best is None:
            scored = [(difflib.SequenceMatcher(None, _stem(g.main.name), _stem(s.name)).ratio(), g) for g in groups]
            scored = [x for x in scored if x[0] >= 0.6]
            if scored:
                best, why = max(scored, key=lambda x: x[0])[1], "nome do arquivo"
        if best is None:
            g = ArticleGroup(key=_key(s), main=None, supplements=[s])
            g.warnings.append(f"suplemento '{s.name}' sem artigo correspondente: processado sozinho")
            groups.append(g)
        else:
            best.supplements.append(s)
            if why != "DOI":
                best.warnings.append(f"suplemento '{s.name}' associado pelo {why} (confira)")
    return groups


def _stem(name: str) -> str:
    n = re.sub(r"\.pdf$", "", name, flags=re.I).lower()
    n = _SUPP_NAME_RE.sub("", n)
    return re.sub(r"[^a-z0-9]+", "", n)


def _key(d: PdfDoc) -> str:
    return re.sub(r"\.pdf$", "", d.name, flags=re.I)
