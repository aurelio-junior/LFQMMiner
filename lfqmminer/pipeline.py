"""Orquestra a extração completa de uma lista de PDFs.

  ler PDFs  ->  (OCR por IA das páginas escaneadas)  ->  estrutura  ->
  agrupar artigo+suplementos  ->  DOI (+Crossref)  ->  compostos (regras)  ->
  agente de compostos  ->  resultados (tabelas + texto)  ->  agentes de
  tabela/texto  ->  verificação literal  ->  agente revisor  ->  status
  (OK vai direto para a planilha; o resto vai para a aba Revisão)
"""

from __future__ import annotations

import hashlib
import os
import re
import time
import traceback
from concurrent.futures import ProcessPoolExecutor, ThreadPoolExecutor
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

from .extract import compounds as C
from .extract import doi as D
from .extract import grouping as G
from .extract import results as R
from .extract import structure as S
from .extract import vocab
from .extract.measures import Value, parse_cell, to_float
from .extract.measures import find_measure as find_measure_any
from .extract.textindex import TextIndex
from .llm import agents as A
from .llm.client import LLMRouter
from .models import ArticleResult, Compound, Evidence, Line, Page, PdfDoc, Result, Word
from .pdf.reader import read_pdf
from .text_norm import UNMAPPED, for_match

Progress = Callable[[dict], None]

HARD = {
    "evidencia_nao_encontrada": "trecho não encontrado no PDF",
    "evidencia_aproximada": "trecho só aproximado no PDF",
    "ocr_ia": "página escaneada lida por IA (OCR)",
    "simbolo_nao_mapeado_lido_como_±": "símbolo ilegível no PDF interpretado como ±",
    "caractere_nao_mapeado": "caractere ilegível no PDF (ex.: letra grega)",
    "expoente_ausente": "notação científica sem expoente legível",
    "composto_nao_identificado": "composto da linha não identificado",
    "isolamento_incerto": "não foi possível confirmar se o composto foi isolado",
    "conflito_de_valores": "valores diferentes para o mesmo composto/ensaio",
    "lista_respectively_ambigua": "lista com 'respectively' ambígua",
    "revisor_incorreto": "o revisor (IA) apontou erro",
    "revisor_incerto": "o revisor (IA) não conseguiu confirmar",
    "ia_trecho_invalido": "a IA citou um trecho que não existe no PDF",
    "divergencia_ia_regras": "IA e regras discordam sobre o isolamento",
    "faixa": "valor em faixa (confira)",
    "isolamento_previo": "o artigo diz que o isolamento foi feito em trabalho anterior (confira se conta como isolado neste estudo)",
}
SOFT = {
    "unidade_nao_encontrada": "unidade não encontrada",
    "atividade_nao_identificada": "atividade não identificada",
    "alvo_nao_identificado": "alvo/modelo não identificado",
    "tipo_de_medida_nao_identificado": "tipo de medida não identificado",
    "resultado_tirado_do_texto": "resultado lido do texto (sem tabela)",
    "notacao_cientifica": "notação científica",
    "tabela_reconstruida_por_ia": "tabela reconstruída pela IA",
    "sem_revisor": "revisão por IA indisponível",
}


@dataclass
class JobOptions:
    use_ai: bool = True
    crossref: bool = True
    crossref_email: str = ""
    ocr: bool = True
    workers: int = 2
    ok_without_ai: bool = True  # sem IA: linha sem nenhuma pendência vai direto para a planilha


@dataclass
class JobResult:
    articles: list[ArticleResult] = field(default_factory=list)
    seconds: float = 0.0
    log: list[str] = field(default_factory=list)
    ai_calls: list[dict] = field(default_factory=list)


def _read_one(path: str) -> PdfDoc:
    return read_pdf(path)


def read_all(paths: list[str], workers: int, progress: Progress) -> list[PdfDoc]:
    docs: list[PdfDoc] = [None] * len(paths)  # type: ignore
    if len(paths) > 1 and workers > 1:
        try:
            with ProcessPoolExecutor(max_workers=min(workers, len(paths), max(1, (os.cpu_count() or 2) - 1))) as ex:
                futs = {ex.submit(_read_one, p): i for i, p in enumerate(paths)}
                done = 0
                for f in futs:
                    i = futs[f]
                    docs[i] = f.result()
                    done += 1
                    progress({"stage": "leitura", "msg": f"Lido: {Path(paths[i]).name}",
                              "pct": 5 + 20 * done / len(paths)})
            return docs
        except Exception:
            pass  # cai para leitura sequencial
    for i, p in enumerate(paths):
        docs[i] = read_pdf(p)
        progress({"stage": "leitura", "msg": f"Lido: {Path(p).name}", "pct": 5 + 20 * (i + 1) / len(paths)})
    return docs


# ---------------------------------------------------------------------------
# OCR de páginas escaneadas
# ---------------------------------------------------------------------------

def ocr_missing_pages(doc: PdfDoc, router: LLMRouter | None, log) -> None:
    pages = [p for p in doc.pages if not p.has_text]
    if not pages:
        return
    if router is None or not router.any_available():
        doc.errors.append(f"{len(pages)} página(s) sem texto (escaneadas) e IA indisponível para OCR")
        return
    try:
        import pypdfium2 as pdfium

        pdf = pdfium.PdfDocument(doc.path)
    except Exception as e:
        doc.errors.append(f"não foi possível renderizar páginas escaneadas: {e}")
        return
    for p in pages:
        try:
            img = pdf[p.number - 1].render(scale=2.0).to_pil()
            res = A.agent_ocr(router, img, p.number)
        except Exception as e:
            res = A.AgentResult(None, None, str(e))
        if not res.data:
            p.flags.append("ocr_falhou")
            doc.errors.append(f"OCR da página {p.number} falhou: {res.error}")
            continue
        lines = []
        y = 50.0
        for i, t in enumerate(str(res.data).splitlines(), start=1):
            t = t.strip()
            if not t:
                continue
            cells = [(c.strip(), 0.0, 0.0) for c in t.split(" | ")] if " | " in t else [(t, 0.0, 0.0)]
            # posições sintéticas (só para a ordem); células espaçadas para as regras de tabela
            ws = []
            x = 40.0
            for ctext, _, _ in cells:
                for wt in ctext.split():
                    ws.append(Word(wt, x, x + 6 * len(wt), y, y + 10, 10.0))
                    x += 6 * len(wt) + 3
                x += 20
            ln = Line(page=p.number, number=len(lines) + 1, text=t.replace(" | ", "  "), x0=40, x1=x, top=y,
                      bottom=y + 10, size=10.0, words=ws,
                      cells=[(c[0], 40 + 100 * k, 40 + 100 * k + 90) for k, c in enumerate(cells)],
                      flags=["ocr_ia", res.method])
            lines.append(ln)
            y += 12
        p.lines = lines
        p.has_text = bool(lines)
        p.flags.append(f"ocr_ia:{res.method}")
        log(f"OCR por IA na página {p.number} de {doc.name} ({len(lines)} linhas)")


# ---------------------------------------------------------------------------
# Processamento de um artigo (artigo principal + suplementos)
# ---------------------------------------------------------------------------

class ArticleJob:
    _prev_iso: list = []

    def __init__(self, group: G.ArticleGroup, router: LLMRouter | None, opts: JobOptions, log, http_get):
        self.g = group
        self.router = router if (router and router.any_available() and opts.use_ai) else None
        self.opts = opts
        self.log = log
        self.http_get = http_get
        self.docs = group.docs
        self.tis: list[TextIndex] = [TextIndex.build(d) for d in self.docs]
        self.structs = {d.name: S.analyze_cached(d) for d in self.docs}
        self.line_text = {(d.name, ln.page, ln.number): ln.text for d in self.docs for p in d.pages for ln in p.lines}
        self.line_flags = {(d.name, ln.page, ln.number): ln.flags for d in self.docs for p in d.pages for ln in p.lines}
        self.art = ArticleResult(key=group.key, files=[d.name for d in self.docs])
        self.art.warnings.extend(group.warnings)
        for d in self.docs:
            self.art.warnings.extend(f"{d.name}: {e}" for e in d.errors)
            for cap in self.structs[d.name].captions:
                if cap.kind == "figure" and (find_measure_any(cap.text) or
                                             any(rx.search(cap.text) for _, rx in vocab.ASSAY_RES)):
                    self.art.warnings.append(
                        f"{d.name} p. {cap.line.page}: a {cap.label} parece mostrar resultados em gráfico "
                        f"(valores dentro de imagens não são extraídos) — confira a figura")
            for p in d.pages:
                if any(f.startswith("camada_de_texto_escondida_removida") for f in p.flags):
                    self.art.warnings.append(f"{d.name} p. {p.number}: texto escondido do PDF foi ignorado")

    # ----------------------------------------------------------------- DOI
    def do_doi(self) -> None:
        res = D.resolve(self.docs, self.http_get if self.opts.crossref else None, self.opts.crossref_email)
        self.art.doi, self.art.doi_status, self.art.doi_evidence = res.doi, res.status, res.evidence
        self.art.title = res.title or D.guess_title(self.docs[0])
        self.art.journal, self.art.year = res.journal, res.year
        if not res.ok:
            self.art.warnings.append(f"DOI: {res.status}" + (f" (alternativas: {', '.join(res.alternatives)})"
                                                              if res.alternatives else ""))

    # ----------------------------------------------------------- compostos
    def do_compounds(self) -> None:
        tables = [t for d in self.docs for t in self.structs[d.name].tables]
        self.pool = C.collect(self.tis, tables)
        self.profile = C.study_profile(self.tis)
        st = self.profile
        if st["desreplicacao"] > 2 * max(st["isolamento"], 1):
            self.art.study_type = "desreplicação/metabolômica (compostos anotados, não isolados)"
        elif st["sintese"] > 1.5 * max(st.get("fonte_natural", 0), 1):
            self.art.study_type = "síntese química"
        else:
            self.art.study_type = "isolamento de produtos naturais" if st["isolamento"] > 0 else "indefinido"
        table_roles = self._table_roles(tables)
        prev_iso = [s for ti in self.tis for s in ti.sentences
                    if s.section in ("metodos", "isolamento", "material_biologico", "resultados", "introducao")
                    and vocab.PREVIOUS_ISOLATION_RE.search(s.text)]
        self._prev_iso = prev_iso
        for key, c in self.pool.compounds.items():
            ms = self.pool.mentions.get(key, [])
            cls, ev, cues = C.rule_classify(c, ms, self.profile, table_roles)
            c.isolation, c.isolation_evidence, c.rule_cues = cls, ev, cues
            c.name = self._best_name(c, ms)
            if ms:
                c.name_evidence = ms[0].sentence.evidence("regra")
            # "isolados como descrito anteriormente [refs]" sem procedimento de isolamento neste artigo
            if prev_iso and cls == "isolado" and not any(x.startswith("isolado_forte") for x in cues) \
                    and self.profile.get("fonte_natural", 0) < 25:
                c.flags.append("isolamento_previo")
                if not c.isolation_evidence.snippet or "isolat" not in c.isolation_evidence.snippet.lower():
                    c.isolation_evidence = prev_iso[0].evidence("regra")
        self._caption_isolation(tables)
        if self.router:
            self._ai_compounds()

    def _caption_isolation(self, tables) -> None:
        """Legenda 'compostos isolados de X' vale para os compostos da tabela
        que as regras deixaram como 'incerto'."""
        for t in tables:
            if not vocab.ISOLATION_CUE_RE.search(t.caption or ""):
                continue
            col = C.compound_column(t)
            if col is None:
                continue
            doc = next((d for d in self.docs if d.name == t.file), self.docs[0])
            ev = Evidence(file=t.file, role=doc.role, page=t.page, table=t.table_id, snippet=t.caption[:300],
                          method="regra", line_start=t.line_numbers[0] - 1 if t.line_numbers else 0)
            for r in t.rows:
                if len(r) <= col:
                    continue
                key, kind = R.resolve_entity(r[col], self.pool)
                c = self.pool.compounds.get(key)
                if c and kind == "composto" and c.isolation == "incerto":
                    c.isolation = "isolado"
                    c.isolation_evidence = ev
                    c.rule_cues.append("legenda:isolado")
                    if self._prev_iso and self.profile.get("fonte_natural", 0) < 25:
                        c.flags.append("isolamento_previo")

    def _classify_new(self) -> None:
        """Compostos que só apareceram ao ler as tabelas (ex.: 'D')."""
        tables = [t for d in self.docs for t in self.structs[d.name].tables]
        roles = self._table_roles(tables)
        for key, c in self.pool.compounds.items():
            if c.rule_cues or c.ai_class:
                continue
            cls, ev, cues = C.rule_classify(c, self.pool.mentions.get(key, []), self.profile, roles)
            c.isolation, c.rule_cues = cls, cues or ["sem_pistas"]
            if ev.snippet:
                c.isolation_evidence = ev

    def _table_roles(self, tables) -> dict[str, str]:
        roles = {}
        for t in tables:
            notes = " ".join(t.footnotes)
            for r in t.rows:
                if not r:
                    continue
                ent = r[0]
                if re.search(r"\*|†|‡", ent) and re.search(r"reference|control|refer[êe]ncia|controle|standard|padr", notes, re.I):
                    key, kind = R.resolve_entity(ent, self.pool)
                    if key:
                        roles[key] = "padrao"
                elif vocab.REFERENCE_DRUG_RE.search(ent):
                    key, _ = R.resolve_entity(ent, self.pool)
                    if key:
                        roles[key] = "padrao"
        return roles

    @staticmethod
    def _best_name(c: Compound, ms) -> str:
        from collections import Counter

        names = Counter()
        for m in ms:
            if m.name:
                names[m.name.strip()] += 1
        for a in [c.name] + c.aliases:
            if a:
                names[a.strip()] += 0.5
        if not names:
            return c.name
        # nome contido em outro mais completo do mesmo composto: conta para o mais completo
        keys = list(names)
        for a in keys:
            na = C.norm_name(a)
            longer = [b for b in keys if b != a and na and na in C.norm_name(b) and len(C.norm_name(b)) > len(na)]
            if longer:
                tgt = max(longer, key=len)
                names[tgt] += names[a]
                names[a] = 0
        best = max(names.items(), key=lambda x: (x[1], len(x[0])))[0]
        alts = [n for n in names if C.norm_name(n) != C.norm_name(best)]
        c.aliases = alts[:5]
        # nomes com estereodescritor diferente para o mesmo número: avisa
        if any(re.sub(r"^\([+\-−–±]\)-", "", C.norm_name(a)) == re.sub(r"^\([+\-−–±]\)-", "", C.norm_name(best))
               and C.norm_name(a) != C.norm_name(best) for a in alts):
            c.flags.append("nome_com_estereoquimica_divergente")
        return best

    def _context_for_compounds(self) -> tuple[str, str]:
        abstract = " ".join(s.text for ti in self.tis[:1] for s in ti.sentences if s.section in ("resumo",))[:2500]
        if not abstract:
            abstract = " ".join(s.text for s in self.tis[0].sentences[:15])[:2500]
        parts = []
        for ti in self.tis:
            for s in ti.sentences:
                if s.section in ("isolamento", "metodos", "material_biologico", "resultados") and (
                        vocab.ISOLATION_CUE_RE.search(s.text) or vocab.ISOLATION_STRONG_RE.search(s.text) or
                        vocab.SYNTHETIC_CUE_RE.search(s.text) or vocab.DEREPLICATION_CUE_RE.search(s.text) or
                        vocab.STANDARD_CUE_RE.search(s.text)):
                    parts.append(s.text)
        return abstract, "\n".join(dict.fromkeys(parts))

    def _ai_compounds(self) -> None:
        abstract, methods = self._context_for_compounds()
        cands = []
        for key, c in self.pool.compounds.items():
            cands.append({"id": c.cid, "nome": c.name, "classe_regra": c.isolation,
                          "trecho_regra": c.isolation_evidence.snippet[:220]})
        res = A.agent_compounds(self.router, self.art.title, abstract, methods, cands)
        self.art.llm_calls.append({"agente": "compostos", "metodo": res.method, "erro": res.error})
        if not res.data or not isinstance(res.data, dict):
            self.art.warnings.append(f"Agente de compostos: {res.error or 'sem resposta'}")
            return
        by_id = {c.cid: k for k, c in self.pool.compounds.items() if c.cid}
        by_name = {C.norm_name(c.name): k for k, c in self.pool.compounds.items() if c.name}
        for item in (res.data.get("compostos") or []) + [dict(x, _novo=True) for x in (res.data.get("faltantes") or [])]:
            if not isinstance(item, dict):
                continue
            cid = str(item.get("id") or "").strip()
            name = str(item.get("nome") or "").strip()
            cls = str(item.get("classe") or "incerto").strip()
            if cls not in A.CLASSES:
                cls = "incerto"
            key = by_id.get(cid) or by_name.get(C.norm_name(name))
            ev = self._verify_snippet(str(item.get("trecho") or ""), res.method)
            if key is None:
                if not item.get("_novo") or ev is None or not name:
                    continue
                c = self.pool.get(cid if re.fullmatch(C.ID_PAT, cid or "x") else "", name)
                key = self.pool.key_of(c)
                c.isolation = cls
                c.isolation_evidence = ev
                c.flags.append("encontrado_pela_ia")
            c = self.pool.compounds[key]
            c.ai_class, c.ai_method = cls, res.method
            if item.get("fonte_amostra"):
                c.sample = str(item["fonte_amostra"])[:200]
            if item.get("novo") in (True, False):
                c.is_new = item.get("novo")
            if ev is None and item.get("trecho"):
                c.flags.append("ia_trecho_invalido")
            if cls != c.isolation:
                strong_rule = any(x.startswith("isolado_forte") for x in c.rule_cues)
                if c.isolation == "incerto" or (not strong_rule and ev is not None):
                    c.isolation = cls
                    if ev is not None:
                        c.isolation_evidence = ev
                else:
                    c.flags.append("divergencia_ia_regras")
            elif ev is not None and (not c.isolation_evidence.snippet or
                                     not any(x.startswith("isolado_forte") for x in c.rule_cues)):
                # concordam: fica o trecho que a IA apontou (já conferido no PDF),
                # a não ser que as regras tenham prova forte (ex.: rendimento em mg)
                c.isolation_evidence = ev

    def _verify_snippet(self, snippet: str, method: str) -> Evidence | None:
        snippet = snippet.strip().strip('"“”')
        if len(snippet) < 6:
            return None
        for ti in self.tis:
            hit = ti.find(snippet)
            if hit:
                a, b, how = hit
                ev = ti.evidence(a, b, method)
                ev.verified = how
                return ev
        return None

    # ---------------------------------------------------------- resultados
    def do_results(self) -> None:
        raw: list[R.RawResult] = []
        for d, ti in zip(self.docs, self.tis):
            st = self.structs[d.name]
            for t in st.tables:
                got = R.from_table(t, self.pool, d, lambda p, n, dn=d.name: self.line_text.get((dn, p, n), ""),
                                   context=self.art.title)
                if not got and C.is_activity_table(t) and self.router:
                    got = self._ai_table(d, t)
                elif got and self.router and self._table_suspicious(t, got):
                    alt = self._ai_table(d, t)
                    if len(alt) > len(got):
                        got = alt
                raw.extend(got)
            text_raw = R.from_text(ti, self.pool)
            if self.router:
                ai_text = self._ai_text_results(ti)
                raw.extend(ai_text if ai_text is not None else text_raw)
            else:
                raw.extend(text_raw)
        raw = R.dedupe(raw)
        self._mark_conflicts(raw)
        self.raw = raw
        self._classify_new()

    def _table_suspicious(self, t, got) -> bool:
        unknown = sum(1 for r in got if r.entity_kind == "desconhecido")
        return unknown > 0.3 * len(got) or "continuacao_com_colunas_diferentes" in t.flags

    def _compound_list(self) -> list[dict]:
        return [{"id": c.cid, "nome": c.name} for c in self.pool.compounds.values()][:80]

    def _ai_table(self, d: PdfDoc, t) -> list[R.RawResult]:
        res = A.agent_table(self.router, t.caption, t.raw_lines, t.footnotes, self._compound_list())
        self.art.llm_calls.append({"agente": f"tabela {t.table_id}", "metodo": res.method, "erro": res.error})
        if not isinstance(res.data, dict):
            return []
        cols = {str(c.get("cabecalho", "")).strip(): c for c in res.data.get("colunas") or [] if isinstance(c, dict)}
        raw_norm = [for_match(x) for x in t.raw_lines]
        out = []
        for cell in res.data.get("celulas") or []:
            if not isinstance(cell, dict):
                continue
            val = str(cell.get("valor", "")).strip()
            comp = str(cell.get("composto", "")).strip()
            head = str(cell.get("cabecalho", "")).strip()
            v = parse_cell(val)
            if v is None or not comp:
                continue
            # o valor e o composto precisam estar nas linhas da tabela
            li = cell.get("linha")
            idx = li if isinstance(li, int) and 0 <= li < len(t.raw_lines) else None
            fv = for_match(val)
            if idx is None or fv not in raw_norm[idx]:
                idx = next((i for i, x in enumerate(raw_norm) if fv in x), None)
            if idx is None:
                continue
            key, kind = R.resolve_entity(comp, self.pool)
            meta = cols.get(head, {})
            ln_no = t.line_numbers[idx] if idx < len(t.line_numbers) else 0
            ev = Evidence(file=d.name, role=d.role, page=t.page, line_start=ln_no, line_end=ln_no, table=t.table_id,
                          table_row=comp, table_col=head, snippet=t.raw_lines[idx], method=res.method,
                          verified="exato")
            if v.is_numeric and not v.unit:
                v.unit = str(meta.get("unidade", "")).strip()
            rr = R.RawResult(compound_key=key, entity=comp, entity_kind=kind,
                             activity=str(meta.get("atividade", "")).strip(), target=str(meta.get("alvo", head)).strip(),
                             measure=str(meta.get("medida", "")).strip(), value=v,
                             concentration=str(meta.get("concentracao", "")).strip(), evidence=ev, source="tabela",
                             flags=["tabela_reconstruida_por_ia"] + v.flags)
            out.append(rr)
        return out

    def _ai_text_results(self, ti: TextIndex) -> list[R.RawResult] | None:
        from .extract.measures import find_measure

        sents = [s for s in ti.sentences if s.section in ("resultados", "discussao", "resumo", "conclusao", "cabecalho")
                 and find_measure(s.text) and re.search(r"\d", s.text)]
        if not sents:
            return []
        out: list[R.RawResult] = []
        for i in range(0, len(sents), 40):
            chunk = sents[i:i + 40]
            res = A.agent_text_results(self.router, [s.text for s in chunk], self._compound_list())
            self.art.llm_calls.append({"agente": "resultados do texto", "metodo": res.method, "erro": res.error})
            if not isinstance(res.data, dict):
                return None
            for item in res.data.get("resultados") or []:
                if not isinstance(item, dict):
                    continue
                si = item.get("frase")
                s = chunk[si] if isinstance(si, int) and 0 <= si < len(chunk) else None
                val = str(item.get("valor", "")).strip()
                if not val:
                    if not item.get("categorico"):
                        continue
                trecho = str(item.get("trecho", "")).strip() or (s.text if s else "")
                ev = self._verify_snippet(trecho, res.method)
                flags = ["resultado_tirado_do_texto"]
                if ev is None:
                    if s is None:
                        continue
                    ev = s.evidence(res.method)
                    flags.append("ia_trecho_invalido")
                if val and for_match(val) not in for_match(ev.snippet + " " + (s.text if s else "")):
                    flags.append("ia_trecho_invalido")
                key, kind = R.resolve_entity(str(item.get("composto", "")), self.pool)
                v = Value(raw=val, operator=str(item.get("operador") or "=").strip() or "=", value=val,
                          error=str(item.get("erro", "")).strip(), unit=str(item.get("unidade", "")).strip(),
                          categorical=str(item.get("categorico", "")).strip())
                v.number = to_float(val)
                rr = R.RawResult(compound_key=key, entity=str(item.get("composto", "")), entity_kind=kind,
                                 activity=str(item.get("atividade", "")).strip(), target=str(item.get("alvo", "")).strip(),
                                 measure=str(item.get("medida", "")).strip(), value=v,
                                 concentration=str(item.get("concentracao", "")).strip(),
                                 conditions=str(item.get("condicoes", "")).strip(), evidence=ev, source="texto",
                                 flags=flags)
                out.append(rr)
        return out

    def _mark_conflicts(self, raw: list[R.RawResult]) -> None:
        groups: dict[tuple, list[R.RawResult]] = {}
        for r in raw:
            if not r.value or not r.value.is_numeric:
                continue
            k = (r.compound_key, r.measure, C.norm_name(r.target)[:20])
            groups.setdefault(k, []).append(r)
        for k, rs in groups.items():
            vals = {(x.value.operator, x.value.number) for x in rs if x.value.number is not None}
            if len(vals) > 1 and len({x.evidence.table or x.evidence.page for x in rs}) > 1:
                for x in rs:
                    x.flags.append("conflito_de_valores")

    # ------------------------------------------------------------- linhas
    def build_rows(self) -> None:
        rows: list[Result] = []
        with_results = set()
        for r in self.raw:
            c = self.pool.compounds.get(r.compound_key)
            res = Result(doi=self.art.doi)
            v = r.value or Value(raw="")
            res.compound_id = c.cid if c else (r.entity if re.fullmatch(C.ID_PAT, r.entity or "x") else "")
            res.compound_name = (c.name if c else "") or (r.entity if not res.compound_id else "")
            if r.entity_kind == "padrao":
                res.isolation = "padrão/controle"
            elif r.entity_kind == "extrato":
                res.isolation = "extrato/fração (não é composto)"
            else:
                res.isolation = c.isolation if c else "incerto"
            res.isolation_snippet = (c.isolation_evidence.snippet if c else "")[:300]
            res.sample = c.sample if c else ""
            res.activity, res.target, res.measure = r.activity, r.target, r.measure
            res.operator = v.operator if v.is_numeric else ""
            res.value = v.value if v.is_numeric else ""
            if v.value2:
                res.value = f"{v.value}–{v.value2}"
            res.error, res.unit = v.error, v.unit
            res.categorical = v.categorical
            res.concentration, res.conditions = r.concentration, r.conditions
            res.evidence = r.evidence
            reasons = list(dict.fromkeys(r.flags))
            if c:
                reasons += [f for f in c.flags if f in HARD or f in SOFT]
                if c.isolation == "incerto":
                    reasons.append("isolamento_incerto")
            if r.entity_kind == "desconhecido" or (not c and r.entity_kind == "composto"):
                reasons.append("composto_nao_identificado")
            lf = self.line_flags.get((r.evidence.file, r.evidence.page, r.evidence.line_start), [])
            if any(f == "caractere_nao_mapeado" for f in lf) or (c and UNMAPPED in (c.name or "")):
                reasons.append("caractere_nao_mapeado")
            if any(f == "ocr_ia" for f in lf):
                reasons.append("ocr_ia")
            res.reasons = list(dict.fromkeys(reasons))
            res.key = _key(self.art.key, res)
            rows.append(res)
            if c:
                with_results.add(r.compound_key)
        # compostos isolados sem nenhum ensaio: entram para o laboratório ver
        for key, c in self.pool.compounds.items():
            if key in with_results or c.isolation not in ("isolado", "incerto"):
                continue
            res = Result(doi=self.art.doi, compound_id=c.cid, compound_name=c.name, isolation=c.isolation,
                         isolation_snippet=c.isolation_evidence.snippet[:300], sample=c.sample,
                         activity="(nenhum ensaio biológico relatado para este composto)",
                         evidence=c.isolation_evidence)
            res.reasons = [f for f in c.flags if f in HARD or f in SOFT]
            if c.isolation == "incerto":
                res.reasons.append("isolamento_incerto")
            res.key = _key(self.art.key, res)
            rows.append(res)
        self.art.results = rows
        self.art.compounds = list(self.pool.compounds.values())
        self.art.tables = [t for d in self.docs for t in self.structs[d.name].tables]

    # ------------------------------------------------------------- revisão
    def do_review(self) -> None:
        if not self.router:
            for r in self.art.results:
                r.reasons.append("sem_revisor")
            return
        extractors = {c.get("metodo", "").split("/")[0].replace("ia:", "") for c in self.art.llm_calls if c.get("metodo")}
        groups: dict[str, list[int]] = {}
        for i, r in enumerate(self.art.results):
            if not r.measure and not r.categorical and not r.value:
                continue  # linha "sem ensaio" não precisa de revisor
            g = f"{r.evidence.file}|{r.evidence.table or ('p' + str(r.evidence.page))}"
            groups.setdefault(g, []).append(i)
        tables = {(t.file, t.table_id): t for t in self.art.tables}
        for g, idxs in groups.items():
            file, tid = g.split("|", 1)
            t = tables.get((file, tid))
            if t:
                ctx = f"{t.caption}\nCabeçalhos: {' | '.join(t.header[0]) if t.header else ''}\nNotas: {' '.join(t.footnotes)}"
            else:
                ctx = " ".join(dict.fromkeys(self.art.results[i].evidence.snippet for i in idxs))
            for k in range(0, len(idxs), 35):
                batch = idxs[k:k + 35]
                rows = []
                for j, i in enumerate(batch):
                    r = self.art.results[i]
                    rows.append({"i": j, "composto": f"{r.compound_name} ({r.compound_id})".strip(),
                                 "atividade": r.activity, "alvo": r.target, "medida": r.measure,
                                 "operador": r.operator, "valor": r.value, "erro": r.error, "unidade": r.unit,
                                 "categorico": r.categorical, "concentracao": r.concentration,
                                 "evidencia": r.evidence.snippet[:300]})
                res = A.agent_review(self.router, ctx, rows, avoid=list(extractors))
                self.art.llm_calls.append({"agente": "revisor", "metodo": res.method, "erro": res.error})
                verdicts = {}
                if isinstance(res.data, dict):
                    for it in res.data.get("revisao") or []:
                        if isinstance(it, dict) and isinstance(it.get("i"), int):
                            verdicts[it["i"]] = it
                for j, i in enumerate(batch):
                    r = self.art.results[i]
                    it = verdicts.get(j)
                    if it is None:
                        r.reasons.append("revisor_incerto" if res.data else "sem_revisor")
                        continue
                    ver = str(it.get("veredito", "")).lower()
                    if ver.startswith("corret"):
                        r.reasons.append("_revisor_ok")
                        self._apply_fill(r, it.get("correcao") or {})
                    elif ver.startswith("incorret"):
                        r.reasons.append("revisor_incorreto")
                        r.conditions = (r.conditions + f" | Revisor: {it.get('motivo', '')}").strip(" |")[:500]
                        self._apply_suggestion(r, it.get("correcao") or {})
                    else:
                        r.reasons.append("revisor_incerto")
                        if it.get("motivo"):
                            r.conditions = (r.conditions + f" | Revisor: {it.get('motivo')}").strip(" |")[:500]

    @staticmethod
    def _apply_fill(r: Result, corr: dict) -> None:
        """Revisor confirmou e completou campo vazio (ex.: atividade)."""
        mapping = {"atividade": "activity", "alvo": "target", "unidade": "unit", "medida": "measure"}
        for k, attr in mapping.items():
            v = corr.get(k)
            if v and not getattr(r, attr):
                setattr(r, attr, str(v)[:200])
                if k == "unidade":
                    r.reasons = [x for x in r.reasons if x != "unidade_nao_encontrada"]
                if k == "atividade":
                    r.reasons = [x for x in r.reasons if x != "atividade_nao_identificada"]
                if k == "alvo":
                    r.reasons = [x for x in r.reasons if x != "alvo_nao_identificado"]
                if k == "medida":
                    r.reasons = [x for x in r.reasons if x != "tipo_de_medida_nao_identificado"]

    @staticmethod
    def _apply_suggestion(r: Result, corr: dict) -> None:
        if corr:
            sug = "; ".join(f"{k} → {v}" for k, v in corr.items())[:300]
            r.conditions = (r.conditions + f" | Sugestão do revisor: {sug}").strip(" |")

    # -------------------------------------------------------------- status
    def finalize(self) -> None:
        for r in self.art.results:
            ok_by_reviewer = "_revisor_ok" in r.reasons
            reasons = [x for x in r.reasons if x != "_revisor_ok"]
            hard = [x for x in reasons if x in HARD]
            soft = [x for x in reasons if x in SOFT]
            other = [x for x in reasons if x not in HARD and x not in SOFT and not x.startswith("marcador:")]
            only_no_reviewer = soft == ["sem_revisor"]
            if hard:
                r.status = "REVISAR"
            elif only_no_reviewer and self.opts.ok_without_ai:
                r.status = "OK"  # sem IA, mas nenhuma pendência nas regras
                r.evidence.method = (r.evidence.method or "regra") + " (sem revisor de IA)"
            elif soft and not ok_by_reviewer:
                r.status = "REVISAR"
            else:
                r.status = "OK"
            r.reasons = [HARD.get(x) or SOFT.get(x) or x for x in hard + soft + other
                         if not (r.status == "OK" and x in SOFT)]

    def run(self, progress: Progress) -> ArticleResult:
        t0 = time.time()
        steps = [("DOI", self.do_doi), ("compostos", self.do_compounds), ("resultados", self.do_results),
                 ("montagem", self.build_rows), ("revisão por IA", self.do_review), ("status", self.finalize)]
        for name, fn in steps:
            progress({"stage": name, "article": self.art.key, "msg": f"{self.art.key}: {name}"})
            try:
                fn()
            except Exception as e:
                self.art.warnings.append(f"falha na etapa '{name}': {type(e).__name__}: {e}")
                self.log(traceback.format_exc())
                if name in ("DOI", "revisão por IA"):
                    continue
                if name == "compostos":
                    self.pool = C.CompoundPool()
                    self.profile = {"isolamento": 0, "sintese": 0, "desreplicacao": 0, "fonte_natural": 0}
                if name == "resultados":
                    self.raw = []
                if name == "montagem":
                    break
        self.art.seconds = round(time.time() - t0, 1)
        return self.art


def _key(article: str, r: Result) -> str:
    raw = "|".join([article, r.compound_id, r.compound_name, r.measure, r.target, r.value, r.categorical,
                    r.evidence.file, str(r.evidence.page), str(r.evidence.line_start), r.evidence.table_col])
    return hashlib.sha1(raw.encode("utf-8")).hexdigest()[:16]


def crossref_http():
    import requests

    def get(url: str):
        r = requests.get(url, timeout=20, headers={"User-Agent": "LFQMMiner/1.0 (extrator científico; Unifal)"})
        try:
            return r.status_code, r.json()
        except ValueError:
            return r.status_code, None

    return get


def run_job(paths: list[str], opts: JobOptions, router: LLMRouter | None, progress: Progress | None = None,
            http_get=None) -> JobResult:
    progress = progress or (lambda e: None)
    t0 = time.time()
    job = JobResult()

    def log(msg: str) -> None:
        job.log.append(f"{time.strftime('%H:%M:%S')} {msg}")

    progress({"stage": "leitura", "msg": f"Lendo {len(paths)} PDF(s)...", "pct": 2})
    docs = read_all(paths, opts.workers, progress)
    for d in docs:
        if any(not p.has_text for p in d.pages) and opts.ocr:
            progress({"stage": "ocr", "msg": f"Páginas escaneadas em {d.name}: OCR por IA..."})
            ocr_missing_pages(d, router if opts.use_ai else None, log)
    for d in docs:
        S.analyze_cached(d)
    groups = G.group_documents(docs)
    progress({"stage": "grupos", "msg": f"{len(groups)} artigo(s) encontrados", "pct": 28,
              "groups": [{"key": g.key, "main": g.main.name if g.main else "", "supl": [s.name for s in g.supplements]}
                         for g in groups]})
    http = http_get if http_get is not None else (crossref_http() if opts.crossref else None)
    total = len(groups)

    def one(i_g):
        i, g = i_g
        aj = ArticleJob(g, router, opts, log, http)

        def prog(ev):
            ev = dict(ev)
            ev["pct"] = 30 + 68 * (i + 0.5) / max(total, 1)
            progress(ev)

        art = aj.run(prog)
        progress({"stage": "artigo_pronto", "article": art.key, "pct": 30 + 68 * (i + 1) / max(total, 1),
                  "msg": f"{art.key}: pronto ({len(art.results)} linhas)"})
        return art

    with ThreadPoolExecutor(max_workers=max(1, min(opts.workers, total or 1))) as ex:
        job.articles = list(ex.map(one, enumerate(groups)))
    job.seconds = round(time.time() - t0, 1)
    if router:
        job.ai_calls = router.calls
    progress({"stage": "fim", "msg": "Extração concluída", "pct": 100})
    return job
