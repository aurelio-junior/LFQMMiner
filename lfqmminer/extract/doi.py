"""DOI do artigo.

1. Procura DOIs no texto (inclusive quebrados entre linhas) e nos metadados.
2. Dá pontos para cada candidato: aparece na 1ª página, vem com "doi:"/
   "doi.org", repete no cabeçalho/rodapé, está nos metadados; perde pontos
   se só aparece nas referências.
3. Confere no Crossref (API pública e gratuita, sem chave): o DOI existe e o
   título bate com o do PDF? Se não houver DOI impresso, procura pelo título.
"""

from __future__ import annotations

import difflib
import re
import unicodedata
from dataclasses import dataclass, field

from ..models import Evidence, PdfDoc

DOI_RE = re.compile(r"\b(10\.\d{4,9}/[^\s\"<>{}|\\^`]+)", re.I)
_TRAIL = ".,;:'\"]}>"


def clean_doi(d: str) -> str:
    d = d.strip()
    d = re.sub(r"^(https?://)?(dx\.)?doi\.org/", "", d, flags=re.I)
    d = re.sub(r"^doi:\s*", "", d, flags=re.I)
    while d and d[-1] in _TRAIL:
        d = d[:-1]
    # parêntese final só sai se estiver desbalanceado
    while d.endswith(")") and d.count("(") < d.count(")"):
        d = d[:-1]
    while d and d[-1] in _TRAIL:
        d = d[:-1]
    return d


@dataclass
class DoiCandidate:
    doi: str
    score: float = 0.0
    pages: set[int] = field(default_factory=set)
    evidence: Evidence = field(default_factory=Evidence)
    only_refs: bool = True


def find_candidates(doc: PdfDoc) -> list[DoiCandidate]:
    cands: dict[str, DoiCandidate] = {}

    def add(raw: str, page: int, ln, bonus: float, ctx: str) -> None:
        d = clean_doi(raw)
        if not re.match(r"^10\.\d{4,9}/\S{2,}$", d):
            return
        key = d.lower()
        c = cands.setdefault(key, DoiCandidate(doi=d))
        if not c.evidence.page or (page and page < c.evidence.page):
            c.evidence = Evidence(file=doc.name, role=doc.role, page=page,
                                  line_start=getattr(ln, "number", 0), snippet=ctx[:200], method="regra")
        c.pages.add(page)
        c.score += bonus
        if ln is not None and getattr(ln, "section", "") != "referencias":
            c.only_refs = False

    md = " ".join(str(v) for v in doc.metadata.values())
    for m in DOI_RE.finditer(md):
        add(m.group(1), 0, None, 4.0, "metadados do PDF")
        cands[clean_doi(m.group(1)).lower()].only_refs = False
    for p in doc.pages:
        lines = p.lines
        for i, ln in enumerate(lines):
            text = ln.text
            # DOI quebrado no fim da linha
            nxt = lines[i + 1].text if i + 1 < len(lines) else ""
            joined = text
            if re.search(r"10\.\d{4,9}/\S*[.\-/_]$", text) and nxt:
                joined = text + nxt.split()[0]
            for m in DOI_RE.finditer(joined):
                start = max(0, m.start() - 12)
                prefix = joined[start:m.start()].lower()
                bonus = 1.0
                if p.number == 1:
                    bonus += 3.0
                if "doi" in prefix:
                    bonus += 2.0
                if ln.is_margin:
                    bonus += 1.5
                if ln.section == "referencias":
                    bonus -= 3.0
                add(m.group(1), p.number, ln, bonus, joined)
    out = sorted(cands.values(), key=lambda c: (-c.score, min(c.pages) if c.pages else 0))
    for c in out:
        if len(c.pages) >= 3:
            c.score += 2.0
        if c.only_refs:
            c.score -= 5.0
    out.sort(key=lambda c: -c.score)
    return out


def guess_title(doc: PdfDoc) -> str:
    md = (doc.metadata.get("Title") or "").strip()
    if len(md) > 15 and not re.search(r"\.(docx?|pdf|indd|tex)$|^untitled|^microsoft", md, re.I):
        return md
    if not doc.pages or not doc.pages[0].lines:
        return ""
    lines = [ln for ln in doc.pages[0].lines[:45] if not ln.is_margin and _title_like(ln.text)]
    if not lines:
        return ""
    big = max(ln.size for ln in lines)
    title_lines = []
    started = False
    for ln in lines:
        if ln.size >= big * 0.97:
            title_lines.append(ln.text)
            started = True
        elif started:
            break
    return " ".join(title_lines)[:400]


def _title_like(t: str) -> bool:
    """Descarta cabeçalhos de revista, linhas embaralhadas e lixo."""
    t = t.strip()
    if len(t) < 12 or re.search(r"©|printed in|vol\.|issn|copyright|http|www\.|doi", t, re.I):
        return False
    letters = sum(c.isalpha() for c in t)
    if letters < 0.6 * len(t.replace(" ", "")):
        return False
    toks = t.split()
    camel = sum(1 for w in toks if re.search(r"[a-z][A-Z]", w.strip("().,;:-")) and len(w) > 3)
    return camel <= 0.25 * len(toks)


def _norm(t: str) -> str:
    t = unicodedata.normalize("NFKD", t).encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9]+", " ", t.lower()).strip()


def title_similarity(a: str, b: str) -> float:
    a, b = _norm(a), _norm(b)
    if not a or not b:
        return 0.0
    if a in b or b in a:
        return 1.0
    return difflib.SequenceMatcher(None, a, b).ratio()


def crossref_lookup(doi: str, http_get, mailto: str = "") -> dict | None:
    """Consulta https://api.crossref.org/works/{doi}. `http_get(url)` deve
    devolver (status, json|None). Nunca levanta exceção."""
    url = f"https://api.crossref.org/works/{doi}"
    if mailto:
        url += f"?mailto={mailto}"
    try:
        status, data = http_get(url)
    except Exception:
        return None
    if status == 404:
        return {"_status": 404}
    if status != 200 or not data:
        return None
    return data.get("message", {}) | {"_status": 200}


def crossref_by_title(title: str, http_get, mailto: str = "") -> dict | None:
    from urllib.parse import quote

    url = f"https://api.crossref.org/works?query.bibliographic={quote(title[:300])}&rows=3"
    if mailto:
        url += f"&mailto={mailto}"
    try:
        status, data = http_get(url)
    except Exception:
        return None
    if status != 200 or not data:
        return None
    items = data.get("message", {}).get("items", [])
    best, best_sim = None, 0.0
    for it in items:
        t = " ".join(it.get("title") or [])
        sim = title_similarity(t, title)
        if sim > best_sim:
            best, best_sim = it, sim
    if best is None:
        return None
    return best | {"_sim": best_sim}


@dataclass
class DoiResult:
    doi: str = ""
    status: str = ""  # texto curto para a planilha
    ok: bool = False
    evidence: Evidence = field(default_factory=Evidence)
    title: str = ""
    journal: str = ""
    year: str = ""
    alternatives: list[str] = field(default_factory=list)


def resolve(docs: list[PdfDoc], http_get=None, mailto: str = "") -> DoiResult:
    """DOI de um artigo (com seus suplementos). O artigo principal manda."""
    main = [d for d in docs if d.role == "artigo"] or docs
    title = guess_title(main[0]) if main else ""
    cands: list[DoiCandidate] = []
    for d in main:
        cands.extend(find_candidates(d))
    if not cands:
        for d in docs:
            cands.extend(find_candidates(d))
    cands = [c for c in cands if c.score > 0] or cands
    res = DoiResult(title=title)
    if cands:
        best = cands[0]
        res.doi = best.doi
        res.evidence = best.evidence
        res.alternatives = [c.doi for c in cands[1:4] if c.score > 0]
    if http_get is None:
        if res.doi:
            res.status = "encontrado no PDF (não conferido no Crossref)"
            res.ok = cands[0].score >= 5
        else:
            res.status = "DOI não encontrado no PDF"
        return res
    if res.doi:
        info = crossref_lookup(res.doi, http_get, mailto)
        if info is None:
            res.status = "encontrado no PDF; Crossref indisponível"
            res.ok = cands[0].score >= 5
            return res
        if info.get("_status") == 404:
            res.status = "DOI do PDF não existe no Crossref"
            res.ok = False
            return res
        ctitle = " ".join(info.get("title") or [])
        sim = title_similarity(ctitle, title) if title else 0.0
        res.journal = " ".join(info.get("container-title") or [])[:200]
        try:
            res.year = str((info.get("issued", {}).get("date-parts") or [[""]])[0][0])
        except Exception:
            res.year = ""
        if sim >= 0.6 or not title:
            res.status = "confirmado no Crossref"
            res.ok = True
            res.title = ctitle or title
        else:
            res.status = f"DOI existe, mas o título no Crossref difere ({sim:.0%})"
            res.ok = False
        return res
    # sem DOI impresso: procura pelo título
    if title:
        hit = crossref_by_title(title, http_get, mailto)
        if hit and hit.get("_sim", 0) >= 0.9:
            res.doi = hit.get("DOI", "")
            res.status = f"não impresso no PDF; encontrado no Crossref pelo título ({hit['_sim']:.0%})"
            res.ok = False  # sempre revisar
            res.journal = " ".join(hit.get("container-title") or [])[:200]
            res.evidence = Evidence(file=main[0].name, page=1, snippet=title[:200], method="crossref:titulo")
            return res
    res.status = "DOI não encontrado"
    return res
