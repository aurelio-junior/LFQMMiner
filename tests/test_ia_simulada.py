"""IA simulada: testa roteador (limite, troca de provedor, chave inválida),
leitura de JSON e a conferência literal das respostas, sem internet."""
import glob
import json
import os
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from lfqmminer.llm.client import LLMRouter, LLMUnavailable, parse_json  # noqa: E402
from lfqmminer.pipeline import JobOptions, run_job  # noqa: E402

ART = sorted(glob.glob(os.path.join(os.environ.get("LFQMM_PDFS", "/home/claude/artigos"), "*.pdf")))


class FakeHTTP:
    """nvidia: 1º pedido 429, depois responde; mistral: chave inválida."""

    def __init__(self):
        self.calls = []
        self.nvidia_hits = 0

    def __call__(self, method, url, headers, body, timeout):
        self.calls.append((method, url))
        if "mistral" in url:
            return 401, {"error": "bad key"}, {}, "unauthorized"
        if method == "GET":
            return 200, {"data": [{"id": "meta/llama-3.3-70b-instruct"}, {"id": "openai/gpt-5"},
                                  {"id": "qwen/qwen3-235b-a22b-instruct"}]}, {}, ""
        self.nvidia_hits += 1
        if self.nvidia_hits == 1:
            return 429, {"error": "rate"}, {"Retry-After": "1"}, "rate limited"
        sys_prompt = body["messages"][-1]["content"]
        if isinstance(sys_prompt, list):
            sys_prompt = str(sys_prompt)
        if "Responda só: OK" in sys_prompt:
            content = "OK"
        elif "EFETIVAMENTE ISOLADO" in sys_prompt:
            content = json.dumps({"compostos": [
                {"id": "1", "nome": "(+)-elatol", "classe": "isolado",
                 "trecho": "were isolated from the organic extracts of specimens of the Laurencia dendroidea",
                 "fonte_amostra": "extratos orgânicos de L. dendroidea", "novo": False},
                {"id": "2", "nome": "(−)-elatol", "classe": "isolado",
                 "trecho": "ESTE TRECHO NÃO EXISTE NO PDF", "novo": False}],
                "faltantes": [{"id": "99", "nome": "inventadol", "classe": "isolado", "trecho": "inventado"}]})
            content = "```json\n" + content + "\n```"  # com cerca de código
        elif "REVISOR" in sys_prompt:
            rows = json.loads(sys_prompt.split("LINHAS EXTRAÍDAS:\n", 1)[1])
            content = json.dumps({"revisao": [{"i": r["i"], "veredito": "correto" if k % 5 else "incorreto",
                                               "motivo": "teste"} for k, r in enumerate(rows)]})
        elif "ESCRITOS NAS FRASES" in sys_prompt:
            content = '{"resultados": [{"frase": 0, "composto": "1", "medida": "IC50", "valor": "999", ' \
                      '"unidade": "µM", "trecho": "valor inventado"},]}'  # vírgula sobrando + valor falso
        elif "reconstrua" in sys_prompt.lower() or "Reconstrua" in sys_prompt:
            content = '{"colunas": [], "celulas": []}'
        else:
            content = "{}"
        return 200, {"choices": [{"message": {"content": content}}], "usage": {}}, {}, ""


def test_parse_json_tolerante():
    assert parse_json('texto antes {"a": [1, 2,],} depois') == {"a": [1, 2]}
    assert parse_json("<think>x</think>```json\n[1]\n```") == [1]


def test_roteador_troca_e_desativa(tmp_path):
    http = FakeHTTP()
    r = LLMRouter({"mistral": "x", "nvidia": "y"}, tmp_path, order=["mistral", "nvidia"], http=http)
    res = r.chat([{"role": "user", "content": "Responda só: OK"}], json_mode=False, max_wait=10)
    assert res.provider == "nvidia" and res.text == "OK"
    assert r.states["mistral"].disabled_reason  # chave inválida desativa
    assert res.model == "qwen/qwen3-235b-a22b-instruct"  # só modelos abertos, na ordem de preferência
    # cache: mesma pergunta não gasta cota
    n = len(http.calls)
    res2 = r.chat([{"role": "user", "content": "Responda só: OK"}], json_mode=False)
    assert res2.cached and len(http.calls) == n


def test_sem_provedor(tmp_path):
    r = LLMRouter({}, tmp_path)
    with pytest.raises(LLMUnavailable):
        r.chat([{"role": "user", "content": "oi"}])


@pytest.mark.skipif(not ART, reason="PDFs de teste ausentes")
def test_pipeline_com_ia_simulada(tmp_path):
    http = FakeHTTP()
    router = LLMRouter({"nvidia": "y"}, tmp_path, order=["nvidia"], http=http)
    md = [p for p in ART if "marinedrugs" in p]
    job = run_job(md, JobOptions(use_ai=True, crossref=False, workers=1), router, http_get=None)
    art = job.articles[0]
    c1 = next(c for c in art.compounds if c.cid == "1")
    assert c1.isolation == "isolado" and c1.isolation_evidence.verified in ("exato", "aproximado")
    c2 = next(c for c in art.compounds if c.cid == "2")
    assert "ia_trecho_invalido" in c2.flags  # trecho inexistente é detectado
    assert not any(c.name == "inventadol" for c in art.compounds)  # composto inventado é descartado
    vals = [r.value for r in art.results]
    assert "999" not in vals or all("trecho" in " ".join(r.reasons) for r in art.results if r.value == "999")
    st = {r.status for r in art.results}
    assert "OK" in st and "REVISAR" in st  # revisor aprovou parte e reprovou parte
    bad = [r for r in art.results if any("revisor" in x for x in r.reasons) and r.status == "REVISAR"]
    assert bad
