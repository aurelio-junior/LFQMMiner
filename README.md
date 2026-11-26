# LFQMMiner

Programa de computador (Windows) do LFQMM/Unifal que **lê artigos científicos e seus suplementos em PDF**,
**separa os compostos efetivamente isolados no estudo** e entrega, **por artigo**, uma tabela com cada composto
ligado aos ensaios e aos resultados (numéricos ou categóricos), **sempre dizendo de onde veio cada dado**
(arquivo, página, linha, tabela e o trecho copiado do PDF).

- Funciona com PDFs de qualquer revista e idioma: 1, 2, 3 ou 4 colunas, tabelas com e sem linhas, tabelas que
  continuam na página seguinte, tabelas verticais (giradas), tabelas com estruturas químicas desenhadas, notas de
  rodapé de tabela, numeração de linha na margem, texto escondido no PDF e páginas escaneadas (com IA de visão).
- Usa **IA online gratuita com modelos open source** (NVIDIA, Mistral, OpenRouter, GitHub Models), com troca
  automática de serviço quando um chega ao limite. **Nenhuma IA roda no seu computador.** Sem IA o programa
  também funciona, só com as regras.
- A IA **nunca é a autora do dado**: ela só interpreta. Todo trecho que a IA cita é procurado no PDF pelo
  programa; se não existir, a informação é descartada ou vai para revisão.
- Um **agente revisor** confere cada linha. O que ele confirma vai direto para o Excel/CSV; o resto vai para a aba
  **Revisão**, com página, linha, trecho e o motivo.

---

## 1. Instalação (uma vez só)

1. **Instale o Python 3.12** em <https://www.python.org/downloads/>.
   Na primeira tela do instalador, **marque “Add python.exe to PATH”** e clique em *Install Now*.
2. **Descompacte** a pasta do LFQMMiner onde quiser (ex.: `D:\Documentos\LFQMM`).
3. Abra a pasta e dê **dois cliques em `scripts\instalar.bat`**. Espere terminar (precisa de internet;
   leva 1–3 minutos). Deve aparecer *“Instalado!”*.
4. Para abrir o programa: **dois cliques em `abrir_LFQMMiner.bat`**.

> Quer um `LFQMMiner.exe` para levar a outros computadores, sem instalar Python? Depois do passo 3, dê dois
> cliques em `scripts\gerar_exe.bat`. A pasta `dist\LFQMMiner` inteira é o programa: copie-a e abra o
> `LFQMMiner.exe`.

## 2. Ativar a IA grátis (5 minutos, recomendado)

Abra o programa → aba **Configurações** → cole a chave de **pelo menos um** serviço → **Testar** → **Salvar**.
Com mais de uma chave, quando um serviço chega ao limite o programa passa sozinho para o próximo.

| Serviço | Onde criar a chave | Observações (nov/2026 — os sites podem mudar) |
|---|---|---|
| **NVIDIA** | <https://build.nvidia.com> → entrar → *Get API Key* | grátis, cerca de 40 pedidos/min, modelos abertos grandes (Qwen, DeepSeek, Llama). Pede confirmação por telefone. |
| **Mistral** | <https://console.mistral.ai> → *API Keys* | sem cartão. No modo grátis a Mistral pode usar os pedidos para treinar modelos; dá para desligar no painel. |
| **OpenRouter** | <https://openrouter.ai/keys> | sem cartão; o programa usa só modelos `:free` (limite de ~50 pedidos/dia). |
| **GitHub Models** | <https://github.com/settings/tokens> → *Fine-grained token* com permissão **Models: read** | usa sua conta do GitHub; limite baixo por pedido. |

As chaves ficam **cifradas** neste computador (proteção de dados do próprio Windows). Só trechos dos artigos
são enviados à IA, nunca o PDF inteiro.

## 3. Como usar

### Aba **Extrair**
1. **Adicionar PDFs** (ou arraste os arquivos para a janela). Pode misturar artigos e suplementos: o programa
   descobre sozinho qual suplemento é de qual artigo.
2. **Extrair dados**. A barra mostra o andamento.
3. **Abrir Excel** ou **Abrir pasta (Excel + CSV)**.

### Aba **Revisão**
Cada item mostra o composto, a informação extraída, **onde** ela está (arquivo, página, linha, tabela),
o **trecho** do artigo e **por que** precisa de revisão.

- **Está certo** → vai para a planilha.
- **Corrigir...** → ajuste os campos e salve (vai para a planilha corrigido).
- **Descartar** → sai da planilha.
- **Ver no PDF** → abre a página com a linha marcada em amarelo.

A planilha é atualizada na hora (se ela estiver aberta no Excel, feche-a para atualizar).
**Abrir outra extração...** reabre uma extração antiga para continuar a revisão.

## 4. O que o programa entrega

Uma pasta por extração em `Documentos\LFQMMiner\Resultados\extracao_<data>`:

| Arquivo | Conteúdo |
|---|---|
| `LFQMMiner_resultados.xlsx` | **Resumo** (um artigo por linha) · **uma aba por artigo** (só compostos isolados com dado confirmado) · **Revisão** · **Outros compostos** (padrões/controles, derivados sintéticos, identificados só por MS, citados) · **Como ler** |
| `csv\<artigo>.csv` | a tabela de cada artigo (separador `;`, UTF-8 — abre no Excel e no KNIME) |
| `csv\_todos_os_resultados_com_status.csv` | tudo, com status e motivo |
| `auditoria.json` | tudo o que o programa encontrou, para auditoria |
| `decisoes_revisao.json` | cada decisão da revisão humana, com data e hora |
| `pdfs\` | cópia dos PDFs usados |

Colunas da tabela de cada artigo:

| Campo | Para quê |
|---|---|
| DOI e ID do composto no artigo | vincular o registro à publicação e ao número usado nas tabelas |
| Nome do composto | identificar a substância |
| Evidência de isolamento (+ trecho) | separar isolados, padrões, derivados sintéticos, identificados sem isolamento e citados |
| Material de origem | extrato/fração/parte de onde saiu o composto (quando o artigo diz) |
| Atividade e alvo/modelo | o que foi avaliado e em quê |
| Tipo de medida, operador, valor, erro, unidade | ex.: `IC50 = 4.2 ± 0.3 µM` ou `IC50 > 100 µM` |
| Resultado categórico original | “ativo”, “inativo”, “n.d.”… como o artigo escreveu |
| Concentração e condições | % de inibição a 10 µM, tempo, notas de rodapé da tabela |
| Arquivo, página, linha, tabela, trecho | para conferir cada dado |
| Extraído por / Status / Motivo | regra ou IA (qual modelo); OK ou REVISAR e por quê |

## 5. Como ele decide (resumo)

```
PDFs ─► leitura (letras + posições) ─► colunas, tabelas, notas, seções ─► artigo + suplementos
     ─► DOI (texto + Crossref) ─► compostos e pistas de isolamento (regras) ─► agente de compostos (IA)
     ─► resultados de tabelas (regras) e de frases (agente) ─► conferência literal no PDF
     ─► agente revisor (IA, de preferência outro modelo) ─► OK = planilha | REVISAR = aba Revisão
```

Vai para **Revisão**, entre outros casos: composto com isolamento não confirmado ou feito “em trabalho
anterior”; trecho da IA que não existe no PDF; símbolo ilegível no PDF (ex.: `±` ou letra grega sem Unicode);
valores diferentes para o mesmo composto/ensaio; resultado tirado só do texto sem confirmação; página escaneada.

## 6. Limites conhecidos

- **Valores que só existem dentro de gráficos** (barras, curvas) não são extraídos; o programa **avisa** quais
  figuras parecem ter resultados para a pessoa conferir.
- **Páginas escaneadas** só são lidas com a IA de visão ligada, e tudo o que sair delas vai para revisão.
- Os **limites grátis** dos serviços de IA mudam com o tempo. Com muitos artigos por dia, cadastre mais de um
  serviço. Respostas ficam em cache: rodar o mesmo artigo de novo não gasta cota.
- PDF protegido por senha não é aberto.

## 7. Para quem desenvolve (Claude Code / terminal)

```
lfqmminer/
  pdf/reader.py           leitura: palavras, linhas, colunas (corte XY), texto girado, camadas escondidas
  extract/structure.py    seções, legendas, tabelas (colunas pelo "rio" de espaço, blocos, notas)
  extract/doi.py          DOI + Crossref        extract/grouping.py   artigo ↔ suplementos
  extract/compounds.py    compostos, nomes, pistas de isolamento
  extract/measures.py     IC50 = 4,2 ± 0,3 µM, > 100, n.d....
  extract/results.py      composto × ensaio × valor (tabelas e frases)
  extract/vocab.py        vocabulário multilíngue (dá para ampliar com vocabulario_extra.json)
  llm/client.py           IA online grátis: 4 provedores, limites, troca automática, cache, só modelos abertos
  llm/agents.py           agentes: compostos, resultados do texto, tabela, revisor, OCR
  pipeline.py             orquestra tudo e decide OK/REVISAR
  export.py               Excel + CSV + auditoria        state.py   salvar/reabrir + revisão humana
  controller.py           lógica da janela              gui.py     janela (tkinter)
tests/                    testes (pytest) e gabarito
scripts/avaliar_gabarito.py   mede o acerto contra o gabarito
```

Comandos:

```
.venv\Scripts\activate
python -m pytest -q                                   # testes
python scripts\avaliar_gabarito.py C:\pasta\dos\pdfs  # acerto contra o gabarito (tests\gabarito)
python -m lfqmminer --cli artigo1.pdf supl1.pdf       # extrair sem abrir a janela
```

Resultado atual do gabarito (6 PDFs de teste, sem IA): DOI 5/5 · compostos isolados: precisão 100%,
revocação 100% · 35/35 valores do gabarito encontrados. Os testes `test_layouts_sinteticos.py` cobrem
layouts que esses PDFs não têm (português, 4 colunas, tabela girada, página escaneada).
