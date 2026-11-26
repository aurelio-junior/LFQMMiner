"""Compostos: candidatos, nomes, identificadores e pistas de isolamento.

Regras (sem IA) que funcionam em qualquer idioma/editora:

* "nome (id)"            -> "(+)-elatol (1)", "luteolina (3)", "betulinic acid (5)"
* "id, nome" em tabela   -> linha de tabela começando pelo identificador
* números em negrito      -> menções de compostos (convenção de química)
* listas "1–10", "2a–2f"  -> expandidas
* nomes químicos em células de tabela sem número ("Stachybotrychromene C")

Para cada composto guarda as frases onde aparece (com página/linha) e as
pistas: rendimento em mg, "isolated", "positive control", "synthesized",
"annotated by MS"... A classificação final (isolado, padrão, derivado,
identificado sem isolamento, citado) é proposta aqui e conferida pela IA.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from ..models import Compound, Evidence, Table
from . import vocab
from .textindex import Sentence, TextIndex

ID_PAT = r"\d{1,3}[a-z]?['′]?"
NAME_ID_RE = re.compile(rf"\(\s*(?P<id>{ID_PAT})\s*\)")
RANGE_RE = re.compile(rf"\b(?P<a>\d{{1,3}})(?P<la>[a-z]?)\s*[–—-]\s*(?P<b>\d{{1,3}})(?P<lb>[a-z]?)\b")

_STOP = {
    "the", "a", "an", "of", "and", "or", "as", "with", "from", "by", "to", "in", "on", "at", "for", "was", "were",
    "is", "are", "be", "been", "named", "called", "namely", "compound", "compounds", "known", "new", "novel",
    "isolated", "identified", "obtained", "yielded", "afforded", "gave", "give", "furnished", "provided", "providing",
    "including", "such", "these", "this", "that", "which", "its", "their", "both", "two", "three", "four", "five",
    "six", "seven", "eight", "nine", "ten", "together", "along", "also", "than", "but", "into", "via", "using",
    "showed", "exhibited", "displayed", "presented", "enantiomers", "enantiomer", "derivative", "derivatives",
    "analog", "analogs", "analogue", "analogues", "mixture", "metabolite", "metabolites", "substance", "substances",
    "alkaloid", "alkaloids", "flavonoid", "flavonoids", "terpene", "terpenes", "sesquiterpene", "sesquiterpenes",
    "triterpene", "steroid", "constituent", "constituents", "product", "products", "isomer", "isomers",
    "o", "os", "as", "um", "uma", "de", "da", "do", "das", "dos", "e", "ou", "com", "em", "no", "na", "pelo", "pela",
    "foi", "foram", "composto", "compostos", "novo", "nova", "conhecido", "conhecidos", "chamado", "denominado",
    "el", "la", "los", "las", "y", "del", "con", "fue", "fueron", "compuesto", "compuestos", "le", "les", "et", "des",
    "der", "die", "das", "und", "von", "mit", "against", "toward", "towards", "than", "while", "whereas", "however",
    "only", "most", "more", "less", "active", "potent", "inactive", "values", "value", "activity", "cells", "cell",
    "figure", "table", "scheme", "fig", "tab", "ref", "see", "vs", "versus", "after", "before", "between", "among",
}
_NOT_CHEM = {
    "line", "lines", "machine", "routine", "protein", "proteins", "medicine", "control", "controls", "protocol",
    "online", "determine", "examine", "baseline", "engine", "vaccine", "discipline", "guideline", "guidelines",
    "pipeline", "decline", "outline", "combine", "define", "refine", "doctrine", "magazine", "patrol", "cancer",
    "medium", "media", "plate", "strain", "strains", "sample", "samples", "fraction", "fractions", "extract",
    "extracts", "solution", "minute", "minutes", "hour", "hours", "figure", "table", "supplementary", "species",
    "phase", "stage", "region", "regions", "position", "positions", "ring", "rings", "group", "groups", "core",
    "scaffold", "series", "set", "total", "compound", "compounds", "isolated", "known", "new", "methanol",
    "ethanol", "hexane", "chloroform", "acetone", "acetonitrile", "dichloromethane", "water", "silica", "alumina",
    "sephadex", "dmso", "meoh", "etoh", "etoac", "tms", "tetramethylsilane", "agar", "broth", "glycerol",
    "dpph", "abts", "mtt", "resazurin", "fluorescein", "propidium", "hoechst", "trypan", "tween", "triton",
    # adjetivos/substantivos comuns com "cara" de sufixo químico
    "natural", "total", "normal", "final", "general", "several", "potential", "original", "additional", "animal",
    "chemical", "biological", "experimental", "critical", "clinical", "medical", "special", "typical", "initial",
    "partial", "terminal", "central", "lateral", "internal", "external", "optimal", "minimal", "maximal", "global",
    "local", "vital", "signal", "journal", "material", "interval", "removal", "survival", "digital", "physical",
    "structural", "functional", "individual", "dual", "equal", "usual", "actual", "visual", "manual", "annual",
    "overall", "crucial", "essential", "residual", "oral", "nasal", "viral", "bacterial", "fungal", "microbial",
    "specific", "organic", "inorganic", "synthetic", "aromatic", "aliphatic", "hydrophobic", "hydrophilic",
    "lipophilic", "cytotoxic", "antibiotic", "scientific", "genetic", "metabolic", "catalytic", "therapeutic",
    "kinetic", "dynamic", "static", "basic", "acidic", "electronic", "magnetic", "phenolic", "systemic", "chronic",
    "ionic", "atomic", "isomeric", "stereogenic", "pathogenic", "endemic", "economic", "public", "generic",
    "intrinsic", "characteristic", "analytic", "parasitic", "toxic", "various", "numerous", "previous",
    "continuous", "aqueous", "obvious", "serious", "vitro", "vivo", "silico", "situ", "trio", "ratio", "radio",
    "portfolio", "scenario", "studio", "previously", "respectively", "therefore", "medicine", "examine",
    "nature", "literature", "temperature", "procedure", "structure", "mixture", "moisture", "culture",
}
_SOLVENT_RE = re.compile(
    r"^(n-)?(hexane|methanol|ethanol|chloroform|acetone|acetonitrile|dichloromethane|ethyl acetate|butanol|water|"
    r"dmso|dimethyl sulfoxide|meoh|etoh|etoac|ch2cl2|chcl3|cdcl3|cd3od|dmso-d6|tms|formic acid|trifluoroacetic acid|"
    r"metanol|etanol|clorofórmio|acetato de etila|água|diclorometano|hexano|butanol)$",
    re.I,
)
_GREEK = "αβγδεκλμωΔ"


def is_chem_token(tok: str) -> bool:
    t = tok.strip(",;:.")
    if not t:
        return False
    low = t.lower()
    if low in _STOP or low in _NOT_CHEM:
        return False
    if re.match(r"^\(?[+\-−–±]\)?-", t) or re.match(r"^\(\d?[RSZErs](,\s?\d?[RSZErs])*\)-", t):
        return True
    if re.search(r"\d+-|-\d+|[,']\d|\d,\d", t) and re.search(r"[A-Za-z]{3,}", t):
        return True
    if any(g in t for g in _GREEK) and re.search(r"[A-Za-z]{3,}", t):
        return True
    if vocab.CHEM_SUFFIX_RE.search(low) and len(low) >= 5:
        return True
    if re.fullmatch(r"[A-Z]|[IVX]{1,4}", t) and not tok.rstrip().endswith("."):  # "Stachybotrysin B"
        return True
    if low in ("acid", "acetate", "ester", "methyl", "ethyl", "glucoside", "glycoside", "oxide", "lactone",
               "ácido", "acido", "acetato", "éster", "aldehyde", "alcohol", "amide", "anhydride", "propionate",
               "butyrate", "benzoate", "cinnamate", "caffeate", "coumarate", "gallate", "sulfate", "derivative"):
        return True
    if re.fullmatch(r"[a-z]+(ic|ous|yl|oyl|o)", low) and len(low) >= 6:  # "betulinic", "cinnamoyl"
        return True
    if "-" in low:
        parts = [x for x in re.split(r"[-‐]", low) if x]
        if parts and (parts[0] in ("trans", "cis", "iso", "neo", "nor", "epi", "seco", "ent", "allo", "dehydro",
                                   "dihydro", "tetrahydro", "deoxy", "o", "n", "c", "l", "d", "dl")
                      or any(is_chem_token(x) for x in parts)):
            return True
    return False


def name_before(text: str) -> str:
    """Pega o nome químico imediatamente antes de '(id)'."""
    chunk = re.split(r"[;:]|\s(?:and|e|y|et|und|or|ou|as|como|named|chamad[oa]|denominad[oa]|of|de)\s", text)[-1]
    chunk = re.split(r",\s", chunk)[-1]
    toks = chunk.strip().split()
    out: list[str] = []
    for tok in reversed(toks):
        if is_chem_token(tok):
            out.append(tok)
            if len(out) >= 7:
                break
        else:
            break
    while out and re.fullmatch(r"[A-Z]|[IVX]{1,4}", out[-1]):  # letra sozinha no começo não é nome
        out.pop()
    name = " ".join(reversed(out)).strip(" ,;:")
    name = re.sub(r",(and|e|y|et|or|ou)$", "", name)
    if len(re.sub(r"[^A-Za-z]", "", name)) < 3 or _SOLVENT_RE.match(name):
        return ""
    return name


@dataclass
class Mention:
    cid: str
    name: str
    sentence: Sentence
    bold: bool = False


@dataclass
class CompoundPool:
    compounds: dict[str, Compound] = field(default_factory=dict)  # chave: id ou nome normalizado
    mentions: dict[str, list[Mention]] = field(default_factory=dict)

    def get(self, cid: str, name: str = "") -> Compound:
        name = clean_name(name)
        key = cid or norm_name(name)
        c = self.compounds.get(key)
        if c is None:
            c = Compound(cid=cid, name=name)
            self.compounds[key] = c
            self.mentions[key] = []
        if name and not c.name:
            c.name = name
        elif name and norm_name(name) != norm_name(c.name) and name not in c.aliases:
            c.aliases.append(name)
        return c

    def key_of(self, c: Compound) -> str:
        return c.cid or norm_name(c.name)


def clean_name(n: str) -> str:
    """Tira lixo de borda do nome: parêntese desbalanceado e número de
    citação grudado ("β-sitosterol19,21" -> "β-sitosterol")."""
    n = (n or "").strip(" ,;:")
    while n.startswith("(") and n.count("(") > n.count(")"):
        n = n[1:]
    while n.endswith(")") and n.count(")") > n.count("("):
        n = n[:-1]
    n = re.sub(r"(?<=[a-zα-ω]{3})\d+(?:\s?[,–-]\s?\d+)*$", "", n)
    n = re.sub(r",(and|e|y|et|or|ou)$", "", n)
    return n.strip(" ,;:")


def norm_name(n: str) -> str:
    n = n.lower()
    n = re.sub(r"[\s‐-―−\-]+", "", n)
    return n.replace("µ", "μ")


_CAPTIONISH = re.compile(r"^\s*(fig(ure|ura)?|table|tabela|tabla|scheme|esquema|chart)\b", re.I)


def _bold_ids(ti: TextIndex) -> set[tuple[int, str]]:
    """(posição no texto, id) de números em negrito (fora de títulos,
    legendas e numeração de seção)."""
    out = set()
    for ln, st in zip(ti.lines, ti.starts):
        if ln.is_heading or _CAPTIONISH.match(ln.text) or ln.section in ("cabecalho", "margem", "referencias"):
            continue
        if re.match(r"^\s*\d+(\.\d+)*\.\s", ln.text) and ln.words and ln.words[0].bold:
            continue
        pos = st
        for w in ln.words:
            k = ti.text.find(w.text, pos)
            if k < 0:
                continue
            pos = k + len(w.text)
            if w.bold:
                for m in re.finditer(rf"(?<![\w.]){ID_PAT}(?![\w])", w.text):
                    out.add((k + m.start(), m.group(0)))
    return out


def collect(ti_list: list[TextIndex], tables: list[Table]) -> CompoundPool:
    pool = CompoundPool()
    for ti in ti_list:
        bold = _bold_ids(ti)
        bold_pos = {p for p, _ in bold}
        for s in ti.sentences:
            if s.section in ("referencias", "margem"):
                continue
            for m in NAME_ID_RE.finditer(s.text):
                cid = m.group("id")
                before = s.text[:m.start()]
                name = name_before(before)
                abs_pos = s.start + m.start("id")
                is_bold = any(abs(abs_pos - p) <= 2 for p in bold_pos)
                # "(1)" sem nome e sem negrito costuma ser citação/equação
                if not name and not is_bold:
                    continue
                if not name and int(re.sub(r"\D", "", cid) or 0) > 300:
                    continue
                name = clean_name(name)
                c = pool.get(cid, name)
                pool.mentions[pool.key_of(c)].append(Mention(cid, name, s, is_bold))
            # nomes sem número em frases de isolamento: "151 mg of X", "X (11 mg)", "(–)-cassine"
            if s.section in ("metodos", "isolamento", "material_biologico", "resultados", "discussao") and \
                    (vocab.ISOLATION_CUE_RE.search(s.text) or
                                                                vocab.ISOLATION_STRONG_RE.search(s.text)):
                for nm in _names_in_isolation_sentence(s.text):
                    if not any(norm_name(nm) == norm_name(c.name) or norm_name(nm) in [norm_name(a) for a in c.aliases]
                               for c in pool.compounds.values()):
                        c = pool.get("", nm)
                        pool.mentions[pool.key_of(c)].append(Mention("", nm, s))
            # números em negrito sem nome
            for p, cid in bold:
                if s.start <= p < s.end:
                    c = pool.get(cid)
                    pool.mentions[pool.key_of(c)].append(Mention(cid, "", s, True))
    # tabelas: coluna de composto (cabeçalho "Compound", "Nº", "Name"...) ou
    # primeira coluna de tabela de atividade
    for t in tables:
        col = compound_column(t)
        if col is None:
            continue
        for r in t.rows:
            if len(r) <= col:
                continue
            cell = r[col].strip(" *†‡")
            m = re.match(rf"^(?P<name>.+?)\s*\(\s*(?P<id>{ID_PAT})\s*\)\s*[*†‡a-e]?$", cell)
            if m and name_like(m.group("name")):
                pool.get(m.group("id"), m.group("name").strip())
            elif re.fullmatch(rf"\**\s*({ID_PAT}|[A-Z])", cell) and is_activity_table(t):
                pool.get(cell.strip("* "))
            elif name_like(cell) and not vocab.EXTRACT_WORDS.search(cell):
                pool.get("", cell)
    _merge_names_into_ids(pool)
    # nomes sem id que também aparecem no texto ganham as menções
    for key, c in list(pool.compounds.items()):
        if c.cid or not c.name:
            continue
        nn = c.name.lower()
        for ti in ti_list:
            for s in ti.sentences:
                if s.section in ("referencias", "margem"):
                    continue
                if nn in s.text.lower():
                    pool.mentions[key].append(Mention("", c.name, s))
    _drop_weak_ids(pool, tables)
    return pool


def _merge_names_into_ids(pool: CompoundPool) -> None:
    """Composto achado só pelo nome e o mesmo nome com número -> um só."""
    by_name: dict[str, str] = {}
    for key, c in pool.compounds.items():
        if c.cid and c.name:
            by_name[norm_name(c.name)] = key
            for a in c.aliases:
                by_name.setdefault(norm_name(a), key)
    for key in list(pool.compounds):
        c = pool.compounds[key]
        if c.cid or not c.name:
            continue
        target = by_name.get(norm_name(c.name))
        if target and target != key:
            pool.mentions[target].extend(pool.mentions.pop(key, []))
            del pool.compounds[key]


def _drop_weak_ids(pool: CompoundPool, tables: list[Table]) -> None:
    """Número sem nome, fora de tabela e quase sem menções: provavelmente não
    é composto (nota, figura, citação)."""
    in_tables = set()
    for t in tables:
        col = compound_column(t)
        if col is None:
            continue
        for r in t.rows:
            if len(r) > col:
                m = re.search(rf"({ID_PAT})\s*\)?\s*[*†‡]?$", r[col].strip())
                if m:
                    in_tables.add(m.group(1))
    named = sum(1 for c in pool.compounds.values() if c.name)
    for key in list(pool.compounds):
        c = pool.compounds[key]
        if not c.cid or c.name or c.cid in in_tables:
            continue
        ms = pool.mentions.get(key, [])
        if len(ms) <= 1 or (named >= 3 and len(ms) < 4):
            del pool.compounds[key]
            pool.mentions.pop(key, None)


_MG_OF_RE = re.compile(
    r"\d+(?:[.,]\d+)?\s*(?:mg|g)\s+(?:of|de|del)\s+(?:a\s+|uma\s+|un\s+)?(?P<name>[^,;.]+?)"
    r"(?=\s*(?:,|;|\.\s|\s(?:and|e|y|et)\s|\s\(|\s(?:was|were|foi|foram|obtained|as)\b|$))", re.I)
_NAME_MG_RE = re.compile(r"(?P<name>[^\s(][^,;]{2,80}?)\s*\(\s*\d+(?:[.,]\d+)?\s*mg\s*[,)]", re.I)
_OPTICAL_RE = re.compile(r"(?<![\w])\(\s*[+\-−–±]\s*\)-[\w\-‐,'′]+(?:\s+[\w\-‐,'′]+){0,3}")


def _names_in_isolation_sentence(text: str) -> list[str]:
    out: list[str] = []
    for rx in (_MG_OF_RE, _NAME_MG_RE):
        for m in rx.finditer(text):
            nm = name_before(m.group("name") + " (0)") or ""
            nm = nm if nm else m.group("name").strip()
            if name_like(nm) and not vocab.EXTRACT_WORDS.search(nm) and "mixture" not in nm.lower():
                out.append(nm.strip())
    for m in _OPTICAL_RE.finditer(text):
        toks = m.group(0).split()
        # "S. spectabilis": letra seguida de ponto é abreviação de gênero, não parte do nome
        if len(toks) > 1 and re.fullmatch(r"[A-Z]", toks[-1]) and text[m.end():m.end() + 1] == ".":
            toks = toks[:-1]
        keep = [toks[0]] + [t for t in toks[1:] if is_chem_token(t)][: len(toks) - 1]
        nm = " ".join(keep[:1] + [t for t in keep[1:] if is_chem_token(t)])
        nm = re.sub(r",(and|e|y|et|or|ou)$", "", nm.strip(" ,;"))
        if name_like(nm):
            out.append(nm)
    seen, res = set(), []
    for n in out:
        k = norm_name(n)
        if k not in seen:
            seen.add(k)
            res.append(n)
    return res


_COMPOUND_HEADER_RE = re.compile(
    r"^\s*(compounds?|compd\.?|cpds?\.?|comp\.?|no\.?|n[º°o]\.?|#|substances?|substâncias?|compostos?|"
    r"compuestos?|names?|nome|nombre|metabolites?|metab[óo]litos?|annotation|anota[çc][ãa]o|identification|"
    r"identifica[çc][ãa]o|peak annotation|tentative identification|constituents?|samples?/compounds?)\b", re.I)


def compound_column(t: Table) -> int | None:
    heads = t.header[0] if t.header else []
    for k, h in enumerate(heads):
        if _COMPOUND_HEADER_RE.match(h or "") and not re.search(r"\b(peak|level|ref)", h or "", re.I):
            return k
    if is_activity_table(t):
        return 0
    return None


def is_activity_table(t: Table) -> bool:
    from .measures import find_measure

    blob = " ".join([t.caption] + (t.header[0] if t.header else []) + t.footnotes[:3])
    if re.search(r"\b(NMR|RMN|δ|chemical shifts?|deslocamentos? qu[íi]micos?|m/z|retention time|tR\b|"
                 r"HMBC|COSY|NOESY|crystal|cristal)", blob, re.I) and not find_measure(blob):
        return False
    if find_measure(blob):
        return True
    return any(rx.search(blob) for _, rx in vocab.ASSAY_RES)


def name_like(text: str) -> bool:
    t = text.strip()
    if len(t) < 3 or len(t) > 120:
        return False
    if re.fullmatch(r"[\d\s.,±<>–\-()]+", t):
        return False
    toks = t.split()
    chem = sum(1 for x in toks if is_chem_token(x))
    if chem == 0:
        return False
    if _SOLVENT_RE.match(t):
        return False
    return chem >= max(1, len(toks) // 2)


def expand_range(text: str) -> list[str]:
    """'1–10' -> ['1',...,'10']; '2a–2f' -> ['2a',...,'2f']."""
    out: list[str] = []
    for m in RANGE_RE.finditer(text):
        a, b = int(m.group("a")), int(m.group("b"))
        la, lb = m.group("la"), m.group("lb")
        if la and lb and a == b:
            out += [f"{a}{chr(c)}" for c in range(ord(la), ord(lb) + 1)]
        elif not la and not lb and 0 < b - a <= 60:
            out += [str(i) for i in range(a, b + 1)]
    return out


# --------------------------------------------------------------------------
# Pistas de isolamento
# --------------------------------------------------------------------------

@dataclass
class Cue:
    kind: str  # isolado_forte, isolado, padrao, sintetico, desreplicacao, citado
    weight: float
    sentence: Sentence


def study_profile(ti_list: list[TextIndex]) -> dict[str, float]:
    """Perfil do estudo inteiro: quantas pistas de cada tipo (título/resumo
    pesam mais)."""
    prof = {"isolamento": 0.0, "sintese": 0.0, "desreplicacao": 0.0, "fonte_natural": 0.0}
    for ti in ti_list:
        for s in ti.sentences:
            w = 3.0 if s.section in ("cabecalho", "resumo") else 1.0
            if s.section in ("referencias", "margem"):
                continue
            prof["fonte_natural"] += w * len(vocab.NATURAL_SOURCE_RE.findall(s.text))
            prof["sintese"] += w * len(vocab.SYNTHESIS_STRONG_RE.findall(s.text))
            if vocab.ISOLATION_CUE_RE.search(s.text):
                prof["isolamento"] += w
            if vocab.ISOLATION_STRONG_RE.search(s.text):
                prof["isolamento"] += w
            if vocab.SYNTHETIC_CUE_RE.search(s.text):
                prof["sintese"] += w
            if vocab.DEREPLICATION_CUE_RE.search(s.text):
                prof["desreplicacao"] += w
    return prof


def _mention_pos(text: str, mt: "Mention") -> int:
    if mt.cid:
        m = re.search(rf"\(\s*{re.escape(mt.cid)}\s*\)|(?<![\w.]){re.escape(mt.cid)}(?![\w])", text)
        if m:
            return m.start()
    if mt.name:
        k = text.lower().find(mt.name.lower())
        if k >= 0:
            return k
    return -1


def _near(text: str, rx: re.Pattern, mt: "Mention", dist: int = 45) -> bool:
    """A pista vale para o composto só se estiver perto da menção dele."""
    pos = _mention_pos(text, mt)
    for m in rx.finditer(text):
        if pos < 0:
            return False
        if min(abs(m.start() - pos), abs(m.end() - pos)) <= dist:
            return True
    return False


def rule_classify(c: Compound, mentions: list[Mention], profile: dict[str, float],
                  table_roles: dict[str, str]) -> tuple[str, Evidence, list[str]]:
    """Classificação proposta pelas regras + melhor evidência + pistas."""
    cues: list[Cue] = []
    for mt in mentions:
        s = mt.sentence
        t = s.text
        if s.section in vocab.CITED_ONLY_SECTIONS:
            cues.append(Cue("citado", 0.5, s))
            continue
        strong = vocab.ISOLATION_STRONG_RE.search(t)
        if strong and s.section in ("metodos", "isolamento", "material_biologico", "resultados", "cabecalho"):
            cues.append(Cue("isolado_forte", 3.0, s))
        if vocab.ISOLATION_CUE_RE.search(t):
            cues.append(Cue("isolado", 1.5 if s.section in ("isolamento", "metodos", "resultados", "resumo") else 0.8, s))
        if _near(t, vocab.STANDARD_CUE_RE, mt):
            cues.append(Cue("padrao", 2.0, s))
        if _near(t, vocab.SYNTHETIC_CUE_RE, mt, 80):
            cues.append(Cue("sintetico", 1.5, s))
        if vocab.DEREPLICATION_CUE_RE.search(t):
            cues.append(Cue("desreplicacao", 1.5, s))
    if c.name and vocab.REFERENCE_DRUG_RE.fullmatch(c.name.strip(" *").lower()):
        cues.append(Cue("padrao", 1.5, mentions[0].sentence)) if mentions else None
    role = table_roles.get(c.cid or norm_name(c.name), "")
    score: dict[str, float] = {}
    best: dict[str, Cue] = {}
    for cu in cues:
        score[cu.kind] = score.get(cu.kind, 0) + cu.weight
        if cu.kind not in best or cu.weight > best[cu.kind].weight:
            best[cu.kind] = cu
    labels = [f"{k}:{v:.1f}" for k, v in sorted(score.items(), key=lambda x: -x[1])]
    if role == "padrao":
        labels.append("tabela:padrao")
    iso = score.get("isolado_forte", 0) + score.get("isolado", 0)
    pad = score.get("padrao", 0) + (3.0 if role == "padrao" else 0)
    synth_study = profile["sintese"] > 1.5 * max(profile.get("fonte_natural", 0), 1)
    sin = score.get("sintetico", 0) + (4.0 if synth_study else 0)
    if synth_study and not score.get("isolado_forte"):
        iso *= 0.3  # "afforded", "yield", "isolated" em síntese = produto de reação
    der = score.get("desreplicacao", 0) + (2.0 if profile["desreplicacao"] > 2 * max(profile["isolamento"], 1) else 0)
    cit = score.get("citado", 0)
    options = {
        "isolado": iso, "padrão/controle": pad, "derivado sintético": sin,
        "identificado sem isolamento": der,
    }
    cls, val = max(options.items(), key=lambda x: x[1])
    if val <= 0:
        cls = "apenas citado" if cit > 0 and not any(m.sentence.section not in vocab.CITED_ONLY_SECTIONS
                                                     for m in mentions) else "incerto"
    # empate próximo -> incerto
    ordered = sorted(options.values(), reverse=True)
    if val > 0 and len(ordered) > 1 and ordered[1] >= 0.8 * val and cls != "padrão/controle":
        labels.append("empate")
        if not score.get("isolado_forte"):
            cls = "incerto"
    key_map = {"isolado": ("isolado_forte", "isolado"), "padrão/controle": ("padrao",),
               "derivado sintético": ("sintetico",), "identificado sem isolamento": ("desreplicacao",),
               "apenas citado": ("citado",), "incerto": ()}
    ev = Evidence()
    for k in key_map.get(cls, ()):
        if k in best:
            ev = best[k].sentence.evidence("regra")
            break
    if not ev.snippet and mentions:
        ev = mentions[0].sentence.evidence("regra")
    return cls, ev, labels
