# LFQMMiner — regras do projeto

Programa desktop (Windows, tkinter) que extrai de artigos/suplementos em PDF os compostos isolados, os ensaios
e os resultados, com evidência (arquivo, página, linha, tabela, trecho). Usuários: pessoal de farmácia/química
que não programa → interface com poucos botões, textos em português.

## Regras que não podem ser quebradas
1. **A IA só interpreta; quem copia e confere é o código.** Todo trecho vindo da IA passa por
   `TextIndex.find` antes de virar dado. Trecho inexistente → descartar ou marcar REVISAR.
2. **Nada de dado inventado.** Valor, unidade e nome saem do PDF como estão (`display`), nunca "corrigidos".
   `for_match` serve só para comparar.
3. **Glifo ilegível nunca é adivinhado**: vira U+FFFD + flag `caractere_nao_mapeado` → REVISAR.
4. **IA só online, gratuita e de pesos abertos** (`OPEN_WEIGHT_RE`). Proibido: IA local (Ollama/llama.cpp),
   Gemini, Groq, provedores pagos. O programa tem que funcionar sem IA (só regras).
5. **Desktop, não web**: nada de servidor HTTP local nem navegador para a interface.
6. **Extrator global**: nenhuma regra específica de editora/PDF. Os PDFs de teste só revelam defeitos gerais.
   Toda correção nova precisa de teste (de preferência PDF sintético em `tests/test_layouts_sinteticos.py`).

## Fluxo
`pipeline.run_job` → `pdf.reader.read_pdf` → `extract.structure.analyze` → `extract.grouping` → `ArticleJob`
(DOI → compostos → resultados → montagem → revisor → status). Status: `HARD` sempre REVISAR; `SOFT` só passa
com o revisor de IA (ou sem IA, se não houver outra pendência).

## Antes de terminar qualquer mudança
- `python -m pytest -q` (todos verdes)
- `python scripts/avaliar_gabarito.py <pasta dos PDFs de teste>` sem piorar os números do README
