"""Resultados: liga composto × ensaio × valor, a partir de tabelas e de
frases do texto, sempre com a evidência (arquivo, página, linha, tabela)."""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from ..models import Evidence, PdfDoc, Table
from . import vocab
from .compounds import ID_PAT, CompoundPool, compound_column, is_activity_table, name_like, norm_name
from .measures import Value, find_concentration, find_measure, find_unit, parse_cell, parse_text_values
from .structure import row_location
from .textindex import TextIndex

_STRUCT_HEADER_RE = re.compile(
    r"^\s*(R\s?\d|R['′]|X|Y|Z|V|W|position|posi[çc][ãa]o|pos\.|δ|delta|m/z|formula|f[óo]rmula|tR|RT|"
    r"retention|error|erro|level|n[íi]vel|ref(erence|er[êe]ncia)?s?\.?|peak|pico|yield|rendimento|mass|massa|"
    r"MW|M\.?W\.?|CAS|SMILES|structure|estrutura|chemical structure|UV|λ|fragment|fragmenta|MS|ion|íon|"
    r"adduct|aduto|calc|observed|observado|matrix|matriz|source|fonte|class|classe|family|fam[íi]lia|"
    r"genotype|gen[óo]tipo|season|esta[çc][ãa]o|sample code|code|c[óo]digo|month|m[êe]s|p-?value|VIP|FC|"
    r"fold|logp|impact|FDR|hits|expected|total|raw p|holm)\b",
    re.I,
)
_MARK_RE = re.compile(r"(\*+|†+|‡+|§+|\[[a-z](?:,[a-z])*\]|(?<=[\w\]\)])[a-h](?=\s|$))")


@dataclass
class RawResult:
    compound_key: str
    entity: str
    entity_kind: str  # composto, padrao, extrato, desconhecido
    activity: str = ""
    target: str = ""
    measure: str = ""
    value: Value | None = None
    concentration: str = ""
    conditions: str = ""
    evidence: Evidence = field(default_factory=Evidence)
    source: str = "tabela"
    flags: list[str] = field(default_factory=list)


def detect_activity(text: str) -> str:
    hits = [name for name, rx in vocab.ASSAY_RES if rx.search(text)]
    if not hits:
        return ""
    # "antimicrobiana" genérica perde para a específica
    if "antimicrobiana" in hits and any(h in hits for h in ("antibacteriana", "antifúngica")):
        hits.remove("antimicrobiana")
    if "inibição enzimática" in hits and len(hits) > 1 and "citotoxicidade" in hits:
        pass
    return hits[0]


def activity_for(header: str, target: str, measure: str, table_activity: str) -> str:
    """Atividade de UMA coluna: o alvo manda (parasita, fungo, bactéria,
    célula normal, linhagem tumoral, enzima); depois a medida; depois a
    atividade geral da tabela."""
    h = f"{header} {target}"
    direct = detect_activity(header)
    if direct and direct not in ("citotoxicidade",):
        return direct
    if vocab.PARASITE_RE.search(h):
        return "antiparasitária"
    if vocab.FUNGUS_RE.search(h):
        return "antifúngica"
    if vocab.BACTERIA_RE.search(h):
        return "antibacteriana"
    if measure in ("CC50", "TC50") or vocab.NORMAL_CELL_RE.search(h):
        return "citotoxicidade"
    if vocab.CELL_LINE_RE.search(h):
        return "citotoxicidade"
    if vocab.ENZYME_RE.search(h):
        return "inibição enzimática"
    return direct or table_activity


def measure_for(header: str, caption: str, footnotes: str) -> str:
    """Medida de UMA coluna. Se a legenda cita várias medidas (ex.: IC50
    contra o parasita e CC50 contra macrófagos), escolhe a do trecho da
    legenda que fala do alvo desta coluna."""
    m = find_measure(header)
    if m:
        return m
    text = caption + " " + footnotes
    spots = []
    for name, rx in vocab.MEASURE_RES:
        for mm in rx.finditer(text):
            spots.append((mm.start(), name))
    spots.sort()
    names = []
    for _, nm in spots:
        if nm not in names:
            names.append(nm)
    if len(names) <= 1:
        return names[0] if names else ""
    words = [w.lower() for w in re.findall(r"[A-Za-z]{4,}", header)]
    best, best_hits = spots[0][1], -1
    for i, (pos, nm) in enumerate(spots):
        end = spots[i + 1][0] if i + 1 < len(spots) else len(text)
        seg = text[pos:end].lower()
        hits = sum(1 for w in words if w in seg)
        if hits > best_hits:
            best, best_hits = nm, hits
    return best


def caption_target(caption: str) -> str:
    """Alvo citado na legenda (enzima, organismo ou linhagem), se houver um só."""
    generic = {"kinase", "protease", "lipase", "no production", "nitric oxide", "topoisomerase"}
    for rx in (vocab.ENZYME_RE, vocab.ORGANISM_RE, vocab.CELL_LINE_RE):
        hits = list(dict.fromkeys(m.group(0) for m in rx.finditer(caption)))
        specific = [h for h in hits if h.lower() not in generic]
        if len(specific) == 1:
            return specific[0]
        if not specific and len(hits) == 1:
            return hits[0]
    return ""


def clean_target(header: str) -> str:
    h = header
    for _, rx in vocab.MEASURE_RES:
        h = rx.sub(" ", h)
    h = re.sub(rf"[\(\[]\s*{vocab.UNIT_PATTERN}\s*[\)\]]", " ", h)
    h = re.sub(r"\[[a-z](,[a-z])*\]|\*+|†|‡|§", " ", h)
    h = re.sub(r"\b(values?|valores?|activity|atividade|inhibition|inibi[çc][ãa]o|at|a|em|de|of|±\s*SD|SD|SEM)\b", " ", h, flags=re.I)
    h = re.sub(rf"\b\d+(?:[.,]\d+)?\s*{vocab.UNIT_PATTERN}", " ", h)
    h = re.sub(r"[\(\)\[\],;:%]+", " ", h)
    h = re.sub(r"(?i)\b(chemical structure|structure|estrutura|compound name|nome)\b", " ", h)
    h = re.sub(r"(?<!\w)[a-h](?!\w)", " ", h)  # marcadores de nota soltos
    return re.sub(r"\s+", " ", h).strip(" -/")


def footnote_for(header: str, footnotes: list[str]) -> list[str]:
    marks = set(m.group(0) for m in _MARK_RE.finditer(header))
    out = []
    for fn in footnotes:
        f = fn.strip()
        for mk in marks:
            mk_clean = mk.strip("[]")
            if f.startswith(mk) or f.startswith(f"[{mk_clean}]") or re.match(rf"^{re.escape(mk_clean)}\s", f):
                out.append(f)
                break
    return out


def resolve_entity(text: str, pool: CompoundPool) -> tuple[str, str]:
    """(chave do composto, tipo)."""
    t = text.strip()
    m = re.search(rf"\(\s*({ID_PAT})\s*\)\s*[*†‡a-e]?\s*$", t)
    if m and m.group(1) in pool.compounds:
        return m.group(1), "composto"
    m = re.fullmatch(rf"\**\s*({ID_PAT}|[A-Z])\s*[*†‡]*", t)
    if m:
        key = m.group(1)
        if key not in pool.compounds:
            pool.get(key)  # composto citado só na tabela (ex.: "D"): passa a existir
        return key, "composto"
    nn = norm_name(re.sub(r"[*†‡]", "", t))
    for key, c in pool.compounds.items():
        if c.name and (norm_name(c.name) == nn or nn in [norm_name(a) for a in c.aliases]):
            return key, "composto"
    if vocab.REFERENCE_DRUG_RE.search(t):
        return norm_name(re.sub(r"[*†‡]", "", t)), "padrao"
    if vocab.EXTRACT_WORDS.search(t):
        return "", "extrato"
    for key, c in pool.compounds.items():
        if c.name and len(c.name) > 5 and norm_name(c.name) in nn:
            return key, "composto"
    if name_like(t):
        c = pool.get("", re.sub(r"\s*[*†‡]+$", "", t))
        return pool.key_of(c), "composto"
    return "", "desconhecido"


def from_table(t: Table, pool: CompoundPool, doc: PdfDoc, line_text, context: str = "") -> list[RawResult]:
    if not t.rows or not is_activity_table(t):
        return []
    headers = t.header[0] if t.header else [""] * len(t.rows[0])
    ncol = max(len(r) for r in t.rows)
    headers = (headers + [""] * ncol)[:ncol]
    col = compound_column(t)
    col = 0 if col is None else col
    blob = " ".join([t.caption] + headers + t.footnotes)
    activity = detect_activity(t.caption) or detect_activity(blob) or detect_activity(context)
    t_measure = find_measure(t.caption) or find_measure(" ".join(t.footnotes))
    t_unit = find_unit(t.caption) or find_unit(" ".join(t.footnotes))
    t_conc = find_concentration(t.caption)
    time_m = re.search(r"\b(\d+\s?(?:h|hours?|horas|min|days?|dias))\b", t.caption)
    out: list[RawResult] = []
    for k in range(ncol):
        if k == col:
            continue
        header = headers[k]
        vals = [parse_cell(r[k]) if k < len(r) else None for r in t.rows]
        # cabeçalho com duas medidas: "% Inhibition at 10 µM (IC50 µM)" e célula "95 (0.32 ± 0.20)"
        dual = None
        vals2: list = []
        mh = re.search(r"\(([^()]*)\)\s*[a-z*†‡]?\s*$", header or "")
        if mh and find_measure(mh.group(1)) and find_measure(header[:mh.start()]):
            dual = (find_measure(header[:mh.start()]), find_measure(mh.group(1)), find_unit(mh.group(1)))
            vals = [parse_cell(re.sub(r"\s*\(.*$", "", r[k])) if k < len(r) else None for r in t.rows]
            vals2 = [parse_cell(m.group(1)) if k < len(r) and (m := re.search(r"\(([^()]+)\)", r[k])) else None
                     for r in t.rows]
        nonempty = [r[k] for r in t.rows if k < len(r) and r[k].strip()]
        parsed = [v for v in vals if v is not None]
        if not nonempty or len(parsed) < 0.5 * len(nonempty):
            continue
        h_measure = find_measure(header)
        if _STRUCT_HEADER_RE.match(header or "") and not h_measure:
            continue
        measure = measure_for(header, t.caption, " ".join(t.footnotes)) or t_measure
        unit = find_unit(header) or t_unit
        conc = find_concentration(header) or t_conc
        if dual:
            measure = dual[0]
            unit = ""
        if measure.startswith("%"):
            unit = "%"
            conc = conc or find_concentration(header + " " + t.caption)
        target = clean_target(header)
        if not target or re.fullmatch(r"(?i)(chemical\s*)?structures?|estrutura|name|nome|compounds?|"
                                      r"compostos?|values?|valores?|results?|resultados?|a|b", target):
            target = caption_target(t.caption)
        col_activity = activity_for(header, target, measure, activity)
        notes = footnote_for(header, t.footnotes)
        cond_parts = []
        if time_m:
            cond_parts.append(time_m.group(1))
        cond_parts += notes
        for i, r in enumerate(t.rows):
            v = vals[i]
            if dual and i < len(vals2) and vals2[i] is not None:
                v2 = vals2[i]
                if not (v2.no_data and v2.categorical.strip("()") in ("-", "–", "—", "")):
                    extra_pairs = [(v2, dual[1], dual[2])]
                else:
                    extra_pairs = []
            else:
                extra_pairs = []
            if v is None and not extra_pairs:
                continue
            entity = r[col] if col < len(r) else ""
            if not entity.strip():
                continue
            skip_main = v is None or (v.no_data and v.categorical.strip("()").strip() in ("-", "–", "—", "−", ""))
            if skip_main and not extra_pairs:
                continue  # traço = sem dado (não é resultado)
            key, kind = resolve_entity(entity, pool)
            page, ln = row_location(t, i)
            ev = Evidence(
                file=doc.name, role=doc.role, page=page,
                page_label=doc.pages[page - 1].label if 0 < page <= len(doc.pages) else "",
                line_start=ln, line_end=(t.row_line_ends[i] if i < len(t.row_line_ends) else ln) or ln,
                table=t.table_id, table_row=entity.strip(), table_col=header,
                snippet=(t.row_texts[i] if i < len(t.row_texts) else "") or line_text(page, ln) or " | ".join(r),
                method="regra",
            )
            rr = RawResult(
                compound_key=key, entity=entity.strip(), entity_kind=kind, activity=col_activity, target=target,
                measure=measure, value=v, concentration=conc, conditions="; ".join(cond_parts)[:400],
                evidence=ev, source="tabela", flags=[f for f in t.flags if not f.startswith("paginas:")],
            )
            if not measure:
                rr.flags.append("tipo_de_medida_nao_identificado")
            if not col_activity:
                rr.flags.append("atividade_nao_identificada")
            if not target:
                rr.flags.append("alvo_nao_identificado")
            if not skip_main:
                vv = v
                if not vv.unit and unit and vv.is_numeric:
                    vv.unit = unit
                if vv.is_numeric and not vv.unit and measure not in ("SI", "% inibição", "% viabilidade"):
                    rr.flags.append("unidade_nao_encontrada")
                rr.flags += vv.flags
                out.append(rr)
            for v2, m2, u2 in extra_pairs:
                if not v2.unit and v2.is_numeric:
                    v2.unit = u2
                r2 = RawResult(compound_key=key, entity=entity.strip(), entity_kind=kind, activity=col_activity,
                               target=target, measure=m2, value=v2, concentration="",
                               conditions=rr.conditions, evidence=ev, source="tabela",
                               flags=[f for f in rr.flags if f not in ("unidade_nao_encontrada",)] + v2.flags)
                if v2.is_numeric and not v2.unit:
                    r2.flags.append("unidade_nao_encontrada")
                out.append(r2)
    return out


def from_text(ti: TextIndex, pool: CompoundPool) -> list[RawResult]:
    """Resultados escritos em frases (sem tabela)."""
    out: list[RawResult] = []
    names = [(c.name, key) for key, c in pool.compounds.items() if c.name and len(c.name) >= 4]
    for s in ti.sentences:
        if s.section not in ("resultados", "discussao", "resumo", "conclusao", "cabecalho"):
            continue
        text = s.text
        if not find_measure(text):
            continue
        vals = parse_text_values(text)
        if not vals:
            continue
        # menções de composto na frase, com posição (nomes longos primeiro,
        # para "stachybotrydial" não casar dentro de "stachybotrydial acetate")
        ments: list[tuple[int, str]] = []
        for m in re.finditer(rf"\(\s*({ID_PAT})\s*\)", text):
            if m.group(1) in pool.compounds:
                ments.append((m.start(), m.group(1)))
        low = text.lower()
        taken = [False] * len(low)
        for nm, key in sorted(names, key=lambda x: -len(x[0])):
            k = low.find(nm.lower())
            while k >= 0:
                e = k + len(nm)
                okb = (k == 0 or not low[k - 1].isalnum()) and (e >= len(low) or not low[e].isalnum())
                if okb and not any(taken[k:e]):
                    ments.append((k, key))
                    for j in range(k, e):
                        taken[j] = True
                k = low.find(nm.lower(), k + 1)
        if not ments:
            continue
        ments.sort()
        activity = detect_activity(text)
        resp = re.search(r"\brespectivel?y|respectivamente|respectivement|beziehungsweise\b", text, re.I)
        pair: dict[int, str] = {}
        if resp:
            first_val = vals[0][1]
            order: list[str] = []
            for pos, key in ments:
                if pos < first_val and key not in order:
                    order.append(key)
            vlist = [x for x in vals if x[0].unit not in ("h", "min")]
            if len(order) == len(vlist) and len(order) > 1:
                pair = {x[1]: order[i] for i, x in enumerate(vlist)}
        for v, a, b in vals:
            if v.unit in ("h", "min", "mm", "cm") and not re.search(r"zone|halo|diameter", text, re.I):
                continue
            before = [mm for mm in ments if mm[0] < a]
            if not before:
                continue
            key = pair.get(a) or before[-1][1]
            if resp and a not in pair:
                ambiguous = True
            else:
                ambiguous = False
            # medida mais próxima antes do valor
            measure = ""
            best = -1
            for name, rx in vocab.MEASURE_RES:
                for mm in rx.finditer(text[:a]):
                    if mm.start() > best:
                        best, measure = mm.start(), name
            if not measure or a - best > 120:
                continue
            tgt = ""
            for rx in (vocab.CELL_LINE_RE, vocab.ORGANISM_RE, vocab.ENZYME_RE):
                for mm in rx.finditer(text):
                    if abs(mm.start() - b) < 90 or abs(mm.end() - a) < 90:
                        tgt = mm.group(0)
                        break
                if tgt:
                    break
            ev = s.evidence("regra")
            rr = RawResult(compound_key=key, entity=pool.compounds[key].name or key, entity_kind="composto",
                           activity=activity, target=tgt, measure=measure, value=v, evidence=ev, source="texto")
            rr.flags.append("resultado_tirado_do_texto")
            if ambiguous:
                rr.flags.append("lista_respectively_ambigua")
            if not tgt:
                rr.flags.append("alvo_nao_identificado")
            if not activity:
                rr.flags.append("atividade_nao_identificada")
            out.append(rr)
    return out


def dedupe(results: list[RawResult]) -> list[RawResult]:
    """Mesmo composto + medida + valor + alvo: fica a versão da tabela."""
    seen: dict[tuple, RawResult] = {}
    out: list[RawResult] = []
    for r in sorted(results, key=lambda x: 0 if x.source == "tabela" else 1):
        v = r.value
        key = (r.compound_key, r.measure, (v.value if v else ""), norm_name(r.target)[:12])
        loose = (r.compound_key, r.measure, (v.value if v else ""))
        if key in seen:
            continue
        if r.source == "texto" and any(k[:3] == loose for k in seen):
            continue
        seen[key] = r
        out.append(r)
    return out
