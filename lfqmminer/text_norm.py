"""Normalização de texto.

Regra de ouro do LFQMMiner: o texto que vai para a planilha é sempre o texto
lido do PDF (só com ligaduras expandidas e acentos recompostos). A
normalização "forte" abaixo serve apenas para COMPARAR textos (por exemplo,
conferir se o trecho que a IA devolveu existe mesmo no PDF). Ela nunca é
gravada como dado.
"""

from __future__ import annotations

import re
import unicodedata

# Caractere usado no lugar de glifos que o PDF não mapeia para Unicode
# ("(cid:12)" no pdfminer e códigos de controle U+0000–U+001F).
UNMAPPED = "�"

_LIGATURES = {
    "ﬀ": "ff",
    "ﬁ": "fi",
    "ﬂ": "fl",
    "ﬃ": "ffi",
    "ﬄ": "ffl",
    "ﬅ": "st",
    "ﬆ": "st",
}

_CID_RE = re.compile(r"\(cid:\d+\)")
_CONTROL_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")

# Variações de hífen/traço/menos que aparecem em artigos.
_DASHES = "‐‑‒–—―−﹘﹣－­"
_DASH_RE = re.compile(f"[{_DASHES}]")
_QUOTES = {"‘": "'", "’": "'", "‛": "'", "′": "'", "″": "''",
           "“": '"', "”": '"', "´": "'", "`": "'"}
_SPACE_RE = re.compile(r"\s+")


def clean_char_text(text: str) -> tuple[str, bool]:
    """Limpa o texto de UM caractere vindo do PDF.

    Devolve (texto, nao_mapeado). Ligaduras viram letras; glifos sem
    Unicode viram U+FFFD e são sinalizados, nunca "adivinhados".
    """
    if not text:
        return "", False
    unmapped = False
    if _CID_RE.search(text):
        text = _CID_RE.sub(UNMAPPED, text)
        unmapped = True
    if _CONTROL_RE.search(text):
        text = _CONTROL_RE.sub(UNMAPPED, text)
        unmapped = True
    if text in _LIGATURES:
        text = _LIGATURES[text]
    return text, unmapped


def display(text: str) -> str:
    """Forma de exibição: NFC (acentos recompostos) sem hífen suave."""
    text = unicodedata.normalize("NFC", text)
    for k, v in _LIGATURES.items():
        text = text.replace(k, v)
    return text.replace("­", "")


def for_match(text: str) -> str:
    """Forma de comparação: tolerante a variações tipográficas.

    - NFKC (µ e μ viram o mesmo caractere, ₅₀ vira 50, ligaduras somem);
    - todos os traços viram '-', aspas tipográficas viram retas;
    - espaços colapsados; minúsculas.
    """
    text = unicodedata.normalize("NFKC", text)
    text = text.replace("µ", "μ")  # micro -> mu grego
    text = _DASH_RE.sub("-", text)
    for k, v in _QUOTES.items():
        text = text.replace(k, v)
    text = _SPACE_RE.sub(" ", text).strip().lower()
    return text


def for_match_nospace(text: str) -> str:
    """Comparação ignorando espaços (PDFs de LaTeX às vezes perdem ou ganham
    espaços entre palavras)."""
    return for_match(text).replace(" ", "")


_KEEP_HYPHEN_BEFORE = re.compile(
    r"(\d+[a-z]?|[A-Z]|[a-z]|alpha|beta|gamma|delta|epsilon|omega|iso|nor|epi|cis|trans|neo|seco|ent|meso|"
    r"endo|exo|syn|anti|ortho|meta|para|tert|sec|n|α|β|γ|δ|ω|[0-9,′'’]+)$",
    re.I,
)


def dehyphenate_join(lines: list[str]) -> str:
    """Junta linhas de um parágrafo/célula desfazendo hifenização de fim de
    linha, mas mantendo hífens de nomes químicos.

    "sesqui-" + "terpenes"            -> "sesquiterpenes"
    "3-trifluorometh-" + "ylphenyl"   -> "3-trifluoromethylphenyl"
    "4-chloro-alpha-" + "chamigrane"  -> "4-chloro-alpha-chamigrane"
    "piperazin-1-" + "ylmethyl"       -> "piperazin-1-ylmethyl"
    """
    out = ""
    for ln in lines:
        ln = ln.strip()
        if not ln:
            continue
        if not out:
            out = ln
            continue
        if out.endswith(("-", "\u2010", "\u00ad")) and ln[:1].isalpha():
            stem = out[:-1]
            last = re.split(r"[\s\-(\[,]", stem)[-1] if stem else ""
            if out.endswith("\u00ad") or (ln[:1].islower() and last and not _KEEP_HYPHEN_BEFORE.fullmatch(last)):
                out = stem + ln
            else:
                out = out + ln
        else:
            out = out + " " + ln
    return out


def has_unmapped(text: str) -> bool:
    return UNMAPPED in text
