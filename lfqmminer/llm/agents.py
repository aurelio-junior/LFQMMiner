"""Agentes de IA (um por tarefa). Todos seguem as mesmas regras:

* a IA só INTERPRETA; quem copia texto e confere é o código;
* toda afirmação precisa de um trecho LITERAL do artigo, que depois é
  procurado no PDF (se não existir, a afirmação é descartada ou vai para
  revisão);
* resposta sempre em JSON;
* na dúvida, "incerto" (nunca inventar).

Agentes:
  AgenteCompostos   - classifica cada composto (isolado, padrão, derivado...)
                      e aponta isolados que as regras perderam
  AgenteResultados  - lê frases com resultados (sem tabela)
  AgenteTabela      - reconstrói tabelas difíceis (imagens, quebras)
  AgenteRevisor     - confere cada linha extraída contra a evidência
  AgenteOCR         - transcreve páginas escaneadas (modelo de visão)
"""

from __future__ import annotations

import base64
import io
import json
from dataclasses import dataclass
from typing import Any

from .client import LLMResponse, LLMRouter, LLMUnavailable, parse_json

RULES = (
    "Você é um assistente de extração de dados científicos (química de produtos naturais e farmacologia). "
    "Regras obrigatórias: (1) use SOMENTE o texto fornecido; (2) todo campo 'trecho' deve ser cópia LITERAL "
    "de um pedaço do texto fornecido (mesmas palavras, sem resumir, até ~200 caracteres); (3) não invente "
    "compostos, valores, unidades ou alvos; (4) na dúvida use 'incerto' ou deixe vazio; (5) responda APENAS "
    "com um objeto JSON válido, sem texto antes ou depois. O artigo pode estar em qualquer idioma: copie os "
    "trechos no idioma original."
)

CLASSES = ["isolado", "padrão/controle", "derivado sintético", "identificado sem isolamento", "apenas citado", "incerto"]


@dataclass
class AgentResult:
    data: Any
    response: LLMResponse | None
    error: str = ""

    @property
    def method(self) -> str:
        return self.response.method if self.response else ""


def _ask(router: LLMRouter, system: str, user: str, purpose: str, max_tokens: int = 2500,
         avoid: list[str] | None = None) -> AgentResult:
    msgs = [{"role": "system", "content": system}, {"role": "user", "content": user}]
    try:
        r = router.chat(msgs, purpose=purpose, max_tokens=max_tokens, avoid=avoid)
    except LLMUnavailable as e:
        return AgentResult(None, None, f"IA indisponível: {e}")
    try:
        data = parse_json(r.text)
    except Exception:
        # uma segunda tentativa pedindo só JSON
        try:
            msgs.append({"role": "assistant", "content": r.text[:2000]})
            msgs.append({"role": "user", "content": "Responda novamente APENAS com o JSON válido."})
            r = router.chat(msgs, purpose=purpose + ":retry", max_tokens=max_tokens, avoid=avoid, cache=False)
            data = parse_json(r.text)
        except Exception as e:
            return AgentResult(None, r, f"resposta da IA não é JSON: {e}")
    return AgentResult(data, r)


def _clip(text: str, n: int) -> str:
    return text if len(text) <= n else text[: n - 20] + " [...]"


# ---------------------------------------------------------------------------
def agent_compounds(router: LLMRouter, title: str, abstract: str, methods: str, candidates: list[dict],
                    budget_chars: int = 14000) -> AgentResult:
    """candidates: [{"id","nome","classe_regra","trecho_regra"}]"""
    cand_txt = json.dumps(candidates[:80], ensure_ascii=False)
    room = max(3000, budget_chars - len(cand_txt) - len(abstract[:2500]))
    user = (
        "TAREFA: para cada composto candidato, diga se foi EFETIVAMENTE ISOLADO NESTE ESTUDO.\n"
        f"Classes permitidas: {CLASSES}.\n"
        "- 'isolado': purificado/obtido do material natural neste trabalho (ex.: rendimento em mg, "
        "dados de caracterização, 'was isolated', 'afforded'); reisolamento também conta.\n"
        "- 'padrão/controle': fármaco ou substância de referência/controle positivo, ou comprado.\n"
        "- 'derivado sintético': preparado por síntese/semissíntese neste trabalho (inclusive subprodutos de "
        "reação 'isolados' de uma síntese).\n"
        "- 'identificado sem isolamento': só anotado/identificado por MS, LC-MS, GC-MS, rede molecular, "
        "desreplicação etc.\n"
        "- 'apenas citado': só mencionado (introdução, discussão, literatura).\n"
        "Também liste em 'faltantes' compostos ISOLADOS neste estudo que não estão entre os candidatos.\n"
        "Formato: {\"compostos\":[{\"id\":\"1\",\"nome\":\"...\",\"classe\":\"...\",\"trecho\":\"cópia literal\","
        "\"fonte_amostra\":\"material de onde foi isolado, se dito (ex.: fração AcOEt das folhas)\",\"novo\":true|false|null}],"
        "\"faltantes\":[mesmo formato]}\n\n"
        f"TÍTULO: {title}\n\nRESUMO: {_clip(abstract, 2500)}\n\n"
        f"TRECHOS DE MÉTODOS/ISOLAMENTO/RESULTADOS:\n{_clip(methods, room)}\n\n"
        f"CANDIDATOS (com a classificação proposta pelas regras):\n{cand_txt}"
    )
    return _ask(router, RULES, user, "compostos", max_tokens=3500)


def agent_text_results(router: LLMRouter, sentences: list[str], compounds: list[dict],
                       budget_chars: int = 12000) -> AgentResult:
    comp = json.dumps(compounds[:80], ensure_ascii=False)
    sent = "\n".join(f"[{i}] {s}" for i, s in enumerate(sentences))
    user = (
        "TAREFA: extraia resultados biológicos ESCRITOS NAS FRASES abaixo (não em tabelas). Para cada resultado: "
        "o composto (use o id/nome da lista de compostos), a atividade, o alvo ou modelo (linhagem, organismo, "
        "enzima), o tipo de medida (IC50, MIC, % inibição...), o operador (=, <, >, ≤, ≥, ~), o valor como "
        "escrito, o erro (±) se houver, a unidade, o resultado categórico se houver (ativo/inativo...), "
        "concentração/condições relevantes. Em listas com 'respectively', associe na ordem.\n"
        "Ignore valores de controles/padrões a não ser que estejam na lista de compostos.\n"
        "Formato: {\"resultados\":[{\"frase\":0,\"composto\":\"id ou nome\",\"atividade\":\"\",\"alvo\":\"\","
        "\"medida\":\"\",\"operador\":\"\",\"valor\":\"\",\"erro\":\"\",\"unidade\":\"\",\"categorico\":\"\","
        "\"concentracao\":\"\",\"condicoes\":\"\",\"trecho\":\"cópia literal do pedaço da frase com o valor\"}]}\n\n"
        f"COMPOSTOS: {comp}\n\nFRASES:\n{_clip(sent, budget_chars)}"
    )
    return _ask(router, RULES, user, "resultados_texto", max_tokens=3500)


def agent_table(router: LLMRouter, caption: str, raw_lines: list[str], footnotes: list[str],
                compounds: list[dict], budget_chars: int = 12000) -> AgentResult:
    comp = json.dumps(compounds[:80], ensure_ascii=False)
    lines = "\n".join(f"[{i}] {s}" for i, s in enumerate(raw_lines))
    user = (
        "TAREFA: a tabela abaixo foi lida do PDF linha por linha e pode estar desalinhada (estruturas químicas "
        "como imagem, células quebradas, colunas grudadas). Reconstrua APENAS os resultados de atividade "
        "biológica: para cada composto × coluna de resultado, devolva o rótulo da linha e o texto da célula "
        "exatamente como aparecem. Ignore colunas de estrutura, RMN, massa, fórmula.\n"
        "Formato: {\"colunas\":[{\"cabecalho\":\"texto literal\",\"atividade\":\"\",\"alvo\":\"\",\"medida\":\"\","
        "\"unidade\":\"\",\"concentracao\":\"\"}],\"celulas\":[{\"linha\":0,\"composto\":\"rótulo literal\","
        "\"cabecalho\":\"texto literal da coluna\",\"valor\":\"texto literal da célula\"}]}\n\n"
        f"COMPOSTOS CONHECIDOS: {comp}\n\nLEGENDA: {caption}\n\nLINHAS:\n{_clip(lines, budget_chars)}\n\n"
        f"NOTAS DE RODAPÉ: {_clip(' | '.join(footnotes), 2000)}"
    )
    return _ask(router, RULES, user, "tabela", max_tokens=4000)


def agent_review(router: LLMRouter, context: str, rows: list[dict], avoid: list[str] | None = None) -> AgentResult:
    """rows: [{"i","composto","atividade","alvo","medida","operador","valor","erro","unidade","categorico",
    "concentracao","evidencia"}]"""
    user = (
        "TAREFA: você é o REVISOR. Confira cada linha extraída contra a evidência e o contexto. Uma linha é "
        "'correto' se o composto, a medida, o valor, o operador, a unidade, o alvo e a atividade batem com a "
        "evidência. 'incorreto' se algo está errado (diga o campo e a correção, copiando do texto). 'incerto' "
        "se a evidência não basta. Não invente: correções só com texto que aparece na evidência/contexto.\n"
        "Formato: {\"revisao\":[{\"i\":0,\"veredito\":\"correto|incorreto|incerto\",\"campos_errados\":[],"
        "\"correcao\":{\"campo\":\"valor corrigido\"},\"motivo\":\"curto, em português\"}]}\n\n"
        f"CONTEXTO (legenda, cabeçalhos, notas ou parágrafo):\n{_clip(context, 5000)}\n\n"
        f"LINHAS EXTRAÍDAS:\n{json.dumps(rows, ensure_ascii=False)}"
    )
    return _ask(router, RULES, user, "revisao", max_tokens=min(400 + 120 * len(rows), 6000), avoid=avoid)


def agent_ocr(router: LLMRouter, page_image, page_no: int) -> AgentResult:
    """Transcreve página escaneada com modelo de visão aberto (resultado
    SEMPRE vai para revisão)."""
    buf = io.BytesIO()
    page_image.convert("RGB").save(buf, format="JPEG", quality=80)
    b64 = base64.b64encode(buf.getvalue()).decode()
    msgs = [
        {"role": "system", "content": "Transcreva fielmente o texto da página, linha por linha, incluindo "
                                      "tabelas (células separadas por ' | '). Não corrija, não resuma, não traduza. "
                                      "Responda só com o texto transcrito."},
        {"role": "user", "content": [
            {"type": "text", "text": f"Página {page_no}:"},
            {"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{b64}"}},
        ]},
    ]
    try:
        r = router.chat(msgs, purpose=f"ocr:p{page_no}", max_tokens=4000, json_mode=False, vision=True)
    except LLMUnavailable as e:
        return AgentResult(None, None, f"IA de visão indisponível: {e}")
    return AgentResult(r.text, r)
