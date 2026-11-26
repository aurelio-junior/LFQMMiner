"""Compara a extração com o gabarito (tests/gabarito/*.json).

Uso:  python scripts/avaliar_gabarito.py PASTA_DOS_PDFS [--ia]

Mede:
  * DOI correto
  * compostos isolados: acertos, faltas, sobras
  * resultados (composto + medida + operador + valor + unidade): acertos e faltas
"""
from __future__ import annotations

import glob
import json
import re
import sys
import unicodedata
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from lfqmminer.pipeline import JobOptions, run_job  # noqa: E402


def norm(s: str) -> str:
    s = unicodedata.normalize("NFKC", s or "").lower().replace("µ", "μ")
    s = re.sub(r"[‐-―−]", "-", s)
    return re.sub(r"[\s\-]+", "", s)


def main() -> int:
    pdf_dir = Path(sys.argv[1] if len(sys.argv) > 1 else ".")
    use_ai = "--ia" in sys.argv
    router = None
    if use_ai:
        from lfqmminer.controller import Controller
        router = Controller().router()
    pdfs = sorted(glob.glob(str(pdf_dir / "*.pdf")))
    job = run_job(pdfs, JobOptions(use_ai=use_ai and router is not None, crossref=False, workers=2), router)
    gold = [json.loads(p.read_text(encoding="utf-8"))
            for p in sorted((Path(__file__).resolve().parents[1] / "tests" / "gabarito").glob("*.json"))]
    tot = {"doi_ok": 0, "doi_n": 0, "iso_tp": 0, "iso_fn": 0, "iso_fp": 0, "res_tp": 0, "res_fn": 0, "res_ext": 0}
    for g in gold:
        art = next((a for a in job.articles if g["arquivo"] in a.key), None)
        print("=" * 70)
        print(g["arquivo"], "| tipo esperado:", g["tipo"])
        if art is None:
            print("  ARTIGO NÃO PROCESSADO")
            continue
        if g["doi"]:
            tot["doi_n"] += 1
            ok = art.doi.lower() == g["doi"].lower()
            tot["doi_ok"] += ok
            print(f"  DOI: {'OK' if ok else 'ERRADO'} ({art.doi})")
        iso_ext = {norm(c.name): c for c in art.compounds if c.isolation == "isolado" and "isolamento_previo" not in c.flags}
        ids_ext = {c.cid: c for c in art.compounds if c.isolation == "isolado" and c.cid}
        for cid, name in g.get("isolados", []):
            hit = (cid and cid in ids_ext) or norm(name) in iso_ext
            tot["iso_tp" if hit else "iso_fn"] += 1
            if not hit:
                print(f"  FALTOU isolado: {cid} {name}")
        gold_names = {norm(n) for _, n in g.get("isolados", [])} | {norm(n) for _, n in g.get("isolados_previos", [])}
        gold_ids = {c for c, _ in g.get("isolados", []) if c}
        for c in art.compounds:
            if c.isolation == "isolado" and "isolamento_previo" not in c.flags and \
                    norm(c.name) not in gold_names and (not c.cid or c.cid not in gold_ids):
                tot["iso_fp"] += 1
                print(f"  SOBROU isolado: {c.cid} {c.name}")
        for _, name in g.get("isolados_previos", []):
            c = next((x for x in art.compounds if norm(x.name) == norm(name)), None)
            flag = c is not None and ("isolamento_previo" in c.flags or c.isolation != "isolado")
            print(f"  isolamento prévio sinalizado para {name}: {'sim' if flag else 'NÃO'}")
        got = [(norm(r.compound_id), norm(r.compound_name), r.measure, r.operator, (r.value or "").replace(",", "."), norm(r.unit))
               for r in art.results if r.value]
        tot["res_ext"] += len([x for x in got])
        for row in g.get("resultados", []):
            cid, meas, op, val, unit = row[:5]
            name = row[6] if len(row) > 6 else ""
            hit = any((cid and x[0] == norm(cid) or name and x[1] == norm(name)) and x[2] == meas and x[3] == op
                      and x[4] == val and x[5] == norm(unit) for x in got)
            tot["res_tp" if hit else "res_fn"] += 1
            if not hit:
                print(f"  FALTOU resultado: {cid or name} {meas} {op} {val} {unit}")
    print("=" * 70)
    iso_p = tot["iso_tp"] / max(1, tot["iso_tp"] + tot["iso_fp"])
    iso_r = tot["iso_tp"] / max(1, tot["iso_tp"] + tot["iso_fn"])
    res_r = tot["res_tp"] / max(1, tot["res_tp"] + tot["res_fn"])
    print(f"DOI: {tot['doi_ok']}/{tot['doi_n']}")
    print(f"Compostos isolados: precisão {iso_p:.0%} | revocação {iso_r:.0%} "
          f"(acertos {tot['iso_tp']}, faltas {tot['iso_fn']}, sobras {tot['iso_fp']})")
    print(f"Resultados do gabarito encontrados: {res_r:.0%} ({tot['res_tp']}/{tot['res_tp'] + tot['res_fn']})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
