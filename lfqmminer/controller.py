"""Lógica do programa por trás da janela (sem nada de interface).

A janela (gui.py) só chama estes métodos; assim tudo aqui pode ser testado
sem abrir tela nenhuma.
"""

from __future__ import annotations

import os
import queue
import shutil
import subprocess
import sys
import threading
import time
import traceback
from pathlib import Path

from . import config
from .export import export_job, split_rows
from .llm.client import PROVIDERS, LLMRouter
from .pipeline import JobOptions, run_job
from .state import apply_decision, load_state, save_state


class Controller:
    def __init__(self) -> None:
        self.settings = config.Settings.load()
        self.files: list[Path] = []
        self.articles = []
        self.out_dir: Path | None = None
        self.paths: dict = {}
        self.running = False
        self.events: "queue.Queue[dict]" = queue.Queue()  # progresso para a janela
        self._pdf_cache: dict = {}
        self._load_last()

    # ------------------------------------------------------------ arquivos
    def add_files(self, paths: list[str]) -> list[str]:
        """Adiciona PDFs à lista. Devolve mensagens de problemas."""
        problems = []
        for p in paths:
            pp = Path(p)
            if pp.is_dir():
                problems += self.add_files([str(x) for x in sorted(pp.glob("*.pdf"))])
                continue
            if pp.suffix.lower() != ".pdf":
                problems.append(f"{pp.name}: não é PDF")
                continue
            try:
                with open(pp, "rb") as f:
                    head = f.read(1024)
                if b"%PDF" not in head:
                    problems.append(f"{pp.name}: arquivo não parece PDF")
                    continue
            except OSError as e:
                problems.append(f"{pp.name}: não foi possível abrir ({e})")
                continue
            if pp.resolve() not in [x.resolve() for x in self.files]:
                self.files.append(pp)
        return problems

    def remove_file(self, index: int) -> None:
        if 0 <= index < len(self.files):
            self.files.pop(index)

    def clear_files(self) -> None:
        self.files = []

    # ------------------------------------------------------------ extração
    def router(self) -> LLMRouter | None:
        keys = config.load_keys()
        if not self.settings.use_ai or not any(keys.values()):
            return None
        return LLMRouter(keys, config.data_dir(), order=self.settings.order, models=self.settings.models,
                         log=lambda m: self.events.put({"msg": m}))

    def ai_configured(self) -> bool:
        return any(config.load_keys().values())

    def start(self) -> str:
        if self.running:
            return "Já existe uma extração em andamento."
        if not self.files:
            return "Adicione pelo menos um PDF."
        stamp = time.strftime("%Y-%m-%d_%H-%M-%S")
        out = self.settings.out / f"extracao_{stamp}"
        (out / "pdfs").mkdir(parents=True, exist_ok=True)
        copies = []
        used = set()
        for p in self.files:
            name = p.name
            k = 2
            while name.lower() in used:
                name = f"{p.stem}_{k}.pdf"
                k += 1
            used.add(name.lower())
            dst = out / "pdfs" / name
            shutil.copy2(p, dst)
            copies.append(str(dst))
        self.running = True
        threading.Thread(target=self._work, args=(copies, out), daemon=True).start()
        return ""

    def _work(self, copies: list[str], out: Path) -> None:
        log: list[str] = []
        try:
            router = self.router()
            opts = JobOptions(use_ai=router is not None, crossref=self.settings.crossref,
                              crossref_email=self.settings.crossref_email, ocr=self.settings.ocr_scanned_pages,
                              workers=max(1, int(self.settings.workers)))

            def prog(ev: dict) -> None:
                if ev.get("msg"):
                    log.append(f"{time.strftime('%H:%M:%S')} {ev['msg']}")
                self.events.put(ev)

            job = run_job(copies, opts, router, prog)
            ia = ", ".join(sorted({f"{c['provider']}/{c['model']}" for c in job.ai_calls})) or "nenhuma"
            info = {"versao": config.VERSION, "data": time.strftime("%Y-%m-%d %H:%M"), "ia": ia,
                    "segundos": job.seconds, "arquivos": [Path(c).name for c in copies]}
            paths = export_job(job.articles, out, info)
            info["paths"] = paths
            save_state(out, job.articles, info)
            (out / "registro.txt").write_text("\n".join(log + job.log), encoding="utf-8")
            self.articles, self.out_dir, self.paths = job.articles, out, paths
            (config.data_dir() / "ultima_extracao.txt").write_text(str(out), encoding="utf-8")
            self.files = []
            self.events.put({"stage": "fim", "pct": 100, "msg": f"Pronto em {job.seconds:.0f} s", "done": True})
        except Exception as e:
            (out / "registro.txt").write_text("\n".join(log) + "\n" + traceback.format_exc(), encoding="utf-8")
            self.events.put({"stage": "erro", "pct": 0, "msg": "Erro na extração",
                             "error": f"{type(e).__name__}: {e}", "done": True})
        finally:
            self.running = False

    def _load_last(self) -> None:
        try:
            d = Path((config.data_dir() / "ultima_extracao.txt").read_text(encoding="utf-8").strip())
            if (d / "extracao.json").exists():
                self.articles, info = load_state(d)
                self.out_dir = d
                self.paths = info.get("paths", {})
        except Exception:
            pass

    def open_folder(self, folder: str | Path) -> bool:
        d = Path(folder)
        if not d.is_dir():
            return False
        try:
            self.articles, info = load_state(d)
            self.out_dir = d
            self.paths = info.get("paths", {})
            (config.data_dir() / "ultima_extracao.txt").write_text(str(d), encoding="utf-8")
            return True
        except Exception:
            return False

    # ------------------------------------------------------------ resumo
    def summary(self) -> dict:
        arts = []
        tot = {"artigos": 0, "isolados": 0, "ok": 0, "revisar": 0, "outros": 0}
        for a in self.articles:
            main, review, others = split_rows(a)
            iso = sum(1 for c in a.compounds if c.isolation == "isolado")
            arts.append({"key": a.key, "titulo": a.title, "doi": a.doi, "doi_status": a.doi_status,
                         "tipo": a.study_type, "isolados": iso, "ok": len(main), "revisar": len(review),
                         "outros": len(others), "avisos": a.warnings[:8], "segundos": a.seconds})
            tot["artigos"] += 1
            tot["isolados"] += iso
            tot["ok"] += len(main)
            tot["revisar"] += len(review)
            tot["outros"] += len(others)
        return {"artigos": arts, "total": tot, "pasta": str(self.out_dir or "")}

    # ------------------------------------------------------------ revisão
    def review_items(self) -> list[dict]:
        items = []
        for a in self.articles:
            _, review, _ = split_rows(a)
            for r in review:
                e = r.evidence
                info = " ".join(x for x in [r.measure, r.operator if r.value else "", r.value,
                                            f"± {r.error}" if r.error else "", r.unit, r.categorical] if x).strip()
                items.append({
                    "key": r.key, "artigo": a.key, "doi": a.doi, "composto": r.compound_name, "id": r.compound_id,
                    "isolamento": r.isolation, "atividade": r.activity, "alvo": r.target, "info": info,
                    "campos": {k: getattr(r, k) for k in ["compound_id", "compound_name", "isolation", "activity",
                                                          "target", "measure", "operator", "value", "error",
                                                          "unit", "categorical", "concentration", "conditions"]},
                    "arquivo": e.file, "pagina": e.page, "pagina_impressa": e.page_label, "linha": e.line_start,
                    "linha_fim": e.line_end, "tabela": e.table, "coluna": e.table_col, "trecho": e.snippet,
                    "trecho_isolamento": r.isolation_snippet, "motivos": r.reasons, "metodo": e.method,
                })
        return items

    def decide(self, key: str, decision: str, fields: dict | None = None) -> str:
        """Aplica a decisão e regrava Excel/CSV. Devolve aviso (ou "")."""
        if not self.out_dir:
            return "Nenhuma extração aberta."
        r = apply_decision(self.articles, key, decision, fields or {}, self.out_dir)
        if r is None:
            return "Item não encontrado."
        info = {"versao": config.VERSION, "data": time.strftime("%Y-%m-%d %H:%M"), "paths": self.paths}
        warn = ""
        try:
            self.paths = export_job(self.articles, self.out_dir, info)
            info["paths"] = self.paths
        except PermissionError:
            warn = "A planilha está aberta no Excel. Feche-a: ela será atualizada na próxima decisão."
        save_state(self.out_dir, self.articles, info)
        return warn

    def page_image(self, file: str, page: int, line_start: int, line_end: int, scale: float = 1.6):
        """Imagem (PIL) da página com a linha da evidência destacada."""
        import pypdfium2 as pdfium
        from PIL import ImageDraw

        from .pdf.reader import read_pdf

        if not self.out_dir:
            raise FileNotFoundError("nenhuma extração aberta")
        path = (self.out_dir / "pdfs" / Path(file).name)
        if not path.exists():
            raise FileNotFoundError(file)
        doc = self._pdf_cache.get(str(path))
        if doc is None:
            doc = read_pdf(path)
            self._pdf_cache = {str(path): doc}
        pdf = pdfium.PdfDocument(str(path))
        try:
            img = pdf[page - 1].render(scale=scale).to_pil().convert("RGB")
        finally:
            pdf.close()
        first_top = None
        if 0 < page <= len(doc.pages):
            pg = doc.pages[page - 1]
            sx, sy = img.size[0] / pg.width, img.size[1] / pg.height
            dr = ImageDraw.Draw(img, "RGBA")
            hi = max(line_end or line_start, line_start)
            for ln in pg.lines:
                if line_start and line_start <= ln.number <= hi and "texto_girado" not in " ".join(ln.flags):
                    box = [(ln.x0 - 2) * sx, (ln.top - 2) * sy, (ln.x1 + 2) * sx, (ln.bottom + 2) * sy]
                    dr.rectangle(box, fill=(255, 214, 0, 80), outline=(230, 120, 0, 255), width=3)
                    first_top = box[1] if first_top is None else min(first_top, box[1])
        return img, first_top

    # ------------------------------------------------------------ configurações
    def providers(self) -> list[dict]:
        keys = config.load_keys()
        return [{"id": p, "nome": PROVIDERS[p]["label"], "site": PROVIDERS[p]["signup"].split(" ")[0],
                 "dica": PROVIDERS[p]["key_hint"], "tem_chave": bool(keys.get(p)),
                 "mascara": config.masked(keys.get(p, ""))} for p in self.settings.order]

    def save_keys(self, keys: dict[str, str]) -> None:
        keys = {k: str(v).strip() for k, v in keys.items() if k in PROVIDERS and str(v or '').strip()}
        if keys:
            config.save_keys(keys)

    def remove_key(self, provider: str) -> None:
        config.save_keys({provider: ""})

    def test_provider(self, provider: str) -> dict:
        keys = config.load_keys()
        r = LLMRouter(keys, config.data_dir(), order=[provider], models=self.settings.models)
        return r.test(provider)

    def save_settings(self) -> None:
        self.settings.save()


def open_path(p: str | Path) -> None:
    """Abre arquivo/pasta no programa padrão do sistema."""
    p = str(p)
    if sys.platform.startswith("win"):
        os.startfile(p)  # type: ignore[attr-defined]
    elif sys.platform == "darwin":
        subprocess.Popen(["open", p])
    else:
        subprocess.Popen(["xdg-open", p])
