"""Salvar/abrir o resultado de uma extração (JSON) e aplicar as decisões da
revisão humana."""

from __future__ import annotations

import json
import time
from dataclasses import asdict, fields
from pathlib import Path
from typing import Any

from .models import ArticleResult, Compound, Evidence, Result, Table


def _ev(d: dict | None) -> Evidence:
    d = d or {}
    return Evidence(**{f.name: d.get(f.name, getattr(Evidence(), f.name)) for f in fields(Evidence)})


def _result(d: dict) -> Result:
    r = Result()
    for f in fields(Result):
        if f.name == "evidence":
            r.evidence = _ev(d.get("evidence"))
        elif f.name in d:
            setattr(r, f.name, d[f.name])
    return r


def _compound(d: dict) -> Compound:
    c = Compound(cid=d.get("cid", ""))
    for f in fields(Compound):
        if f.name in ("isolation_evidence", "name_evidence"):
            setattr(c, f.name, _ev(d.get(f.name)))
        elif f.name in d:
            setattr(c, f.name, d[f.name])
    return c


def _table(d: dict) -> Table:
    t = Table(table_id=d.get("table_id", ""), file=d.get("file", ""), page=d.get("page", 0),
              caption=d.get("caption", ""), header=d.get("header", []), rows=d.get("rows", []))
    for f in fields(Table):
        if f.name in d:
            setattr(t, f.name, d[f.name])
    return t


def article_from_dict(d: dict) -> ArticleResult:
    a = ArticleResult(key=d.get("key", ""))
    for f in fields(ArticleResult):
        if f.name == "results":
            a.results = [_result(x) for x in d.get("results", [])]
        elif f.name == "compounds":
            a.compounds = [_compound(x) for x in d.get("compounds", [])]
        elif f.name == "tables":
            a.tables = [_table(x) for x in d.get("tables", [])]
        elif f.name == "doi_evidence":
            a.doi_evidence = _ev(d.get("doi_evidence"))
        elif f.name in d:
            setattr(a, f.name, d[f.name])
    return a


def save_state(out_dir: Path, articles: list[ArticleResult], info: dict[str, Any]) -> Path:
    p = Path(out_dir) / "extracao.json"
    data = {"info": info, "artigos": [asdict(a) for a in articles]}
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, default=str), encoding="utf-8")
    tmp.replace(p)
    return p


def load_state(out_dir: Path) -> tuple[list[ArticleResult], dict[str, Any]]:
    p = Path(out_dir) / "extracao.json"
    data = json.loads(p.read_text(encoding="utf-8"))
    return [article_from_dict(a) for a in data.get("artigos", [])], data.get("info", {})


EDITABLE = ["compound_id", "compound_name", "isolation", "sample", "activity", "target", "measure", "operator",
            "value", "error", "unit", "categorical", "concentration", "conditions"]


def apply_decision(articles: list[ArticleResult], key: str, decision: str, new_fields: dict | None,
                   out_dir: Path) -> Result | None:
    """decision: confirmar | corrigir | descartar | desfazer"""
    target = None
    for a in articles:
        for r in a.results:
            if r.key == key:
                target = r
                break
        if target:
            break
    if target is None:
        return None
    log_path = Path(out_dir) / "decisoes_revisao.json"
    try:
        log = json.loads(log_path.read_text(encoding="utf-8"))
    except Exception:
        log = {}
    if decision == "confirmar":
        target.human = "confirmado"
        target.status = "OK"
    elif decision == "corrigir":
        for k, v in (new_fields or {}).items():
            if k in EDITABLE:
                setattr(target, k, str(v).strip())
        target.human = "corrigido"
        target.status = "OK"
    elif decision == "descartar":
        target.human = "descartado"
    elif decision == "desfazer":
        target.human = ""
        target.status = "REVISAR"
    log[key] = {"decisao": decision, "campos": new_fields or {}, "quando": time.strftime("%Y-%m-%d %H:%M:%S")}
    log_path.write_text(json.dumps(log, ensure_ascii=False, indent=1), encoding="utf-8")
    return target
