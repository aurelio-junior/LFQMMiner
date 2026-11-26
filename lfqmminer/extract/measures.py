"""Leitura de resultados numéricos e categóricos.

Exemplos que este módulo entende (de células de tabela ou de frases):

    "1.08 ± 0.09"       -> operador "=", valor "1.08", erro "0.09"
    ">150", "> 200"     -> operador ">", valor "150"
    "0.17 ± 0,03"       -> erro "0,03" (vírgula decimal preservada no texto)
    "(0.32 ± 0.20)"     -> parênteses ignorados
    "4.2–5.1"           -> faixa
    "1.07 × 10-5"       -> notação científica (sinalizada para revisar)
    "n.d.", "NA", "–"   -> sem dado / categórico
    "IC50 = 4.2 µM", "IC50 values of 1.08 µM", "MIC > 100 µg/mL"

O texto ORIGINAL sempre é guardado; o número convertido serve só para
comparar e ordenar.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from ..text_norm import UNMAPPED
from . import vocab

NUM = r"[-+−]?\d+(?:[.,]\d+)?"
_OP_WORDS = {
    "less than": "<", "lower than": "<", "below": "<", "under": "<", "menor que": "<", "inferior a": "<",
    "greater than": ">", "higher than": ">", "more than": ">", "above": ">", "maior que": ">", "superior a": ">",
    "up to": "≤", "até": "≤", "approximately": "~", "approx.": "~", "about": "~", "ca.": "~", "cerca de": "~",
    "aproximadamente": "~",
}
_OP_SYMBOLS = {"<": "<", ">": ">", "≤": "≤", "≥": "≥", "<=": "≤", ">=": "≥", "~": "~", "≈": "~", "∼": "~",
               "=": "=", "＜": "<", "＞": ">"}

CELL_RE = re.compile(
    rf"^\(?\s*(?P<op>[<>≤≥~≈∼=＜＞]=?)?\s*(?P<num>{NUM})"
    rf"(?:\s*(?P<range>[-–—]|to|a)\s*(?P<num2>{NUM}))?"
    rf"(?:\s*(?P<sci>[×xX]\s*10\s*(?P<exp>[-−–]?\s*\d+)?))?"
    rf"(?:\s*(?P<pm>±|\+/-|\+-|{UNMAPPED})\s*(?P<err>{NUM}))?"
    rf"(?:\s*(?P<unit>{vocab.UNIT_PATTERN}))?"
    rf"\s*\)?\s*(?P<mark>[a-z*†‡§#]{{0,3}}|\[[a-z,]+\])?\s*$",
    re.I,
)

TEXT_VALUE_RE = re.compile(
    rf"(?P<opw>less than|lower than|greater than|higher than|more than|up to|approximately|approx\.|about|ca\.|"
    rf"menor que|maior que|inferior a|superior a|cerca de|aproximadamente)?\s*"
    rf"(?P<op>[<>≤≥~≈∼=]=?)?\s*(?P<num>{NUM})"
    rf"(?:\s*(?P<range>[-–—]|to)\s*(?P<num2>{NUM}))?"
    rf"(?:\s*(?P<pm>±|\+/-|{UNMAPPED})\s*(?P<err>{NUM}))?"
    rf"\s*(?P<unit>{vocab.UNIT_PATTERN})",
    re.I,
)


@dataclass
class Value:
    raw: str
    operator: str = ""
    value: str = ""
    value2: str = ""  # fim da faixa, se houver
    error: str = ""
    unit: str = ""
    categorical: str = ""  # texto categórico original ("inactive", "n.d.")
    categorical_norm: str = ""
    no_data: bool = False
    number: float | None = None
    flags: list[str] = field(default_factory=list)

    @property
    def is_numeric(self) -> bool:
        return bool(self.value)


def to_float(s: str) -> float | None:
    s = s.replace("−", "-").replace(" ", "")
    if s.count(",") == 1 and s.count(".") == 0:
        s = s.replace(",", ".")
    elif s.count(",") >= 1 and s.count(".") == 1:
        s = s.replace(",", "")
    try:
        return float(s)
    except ValueError:
        return None


def categorical_of(text: str) -> str:
    t = text.strip().lower().strip("()[]* ")
    for pat, norm in vocab.CATEGORICAL.items():
        if re.fullmatch(rf"(?:{pat})\.?", t):
            return norm
    return ""


def parse_cell(text: str) -> Value | None:
    """Interpreta uma célula de tabela. Devolve None se não for resultado."""
    raw = text.strip()
    if not raw:
        return None
    t = raw.strip()
    tl = t.lower().strip("() ")
    if tl in vocab.NO_DATA_TOKENS or re.fullmatch(r"[-–—−]+", t):
        return Value(raw=raw, categorical=raw, no_data=True)
    cat = categorical_of(t)
    if cat:
        return Value(raw=raw, categorical=raw, categorical_norm=cat, no_data=cat in ("ND", "NT", "NA"))
    if re.fullmatch(r"\+{1,4}|[-–]", t):
        return Value(raw=raw, categorical=raw, categorical_norm="ativo" if "+" in t else "inativo")
    m = CELL_RE.match(t)
    if not m:
        return None
    v = Value(raw=raw)
    op = m.group("op") or ""
    v.operator = _OP_SYMBOLS.get(op, op) or "="
    v.value = m.group("num").replace("−", "-")
    v.number = to_float(v.value)
    if m.group("num2"):
        v.value2 = m.group("num2")
        v.flags.append("faixa")
    if m.group("sci"):
        exp = (m.group("exp") or "").replace(" ", "").replace("−", "-").replace("–", "-")
        v.value = f"{v.value} × 10^{exp}" if exp else f"{v.value} × 10"
        v.flags.append("notacao_cientifica")
        if exp and v.number is not None:
            try:
                v.number = v.number * (10 ** int(exp))
            except ValueError:
                pass
        else:
            v.flags.append("expoente_ausente")
    if m.group("err"):
        v.error = m.group("err")
        if m.group("pm") == UNMAPPED:
            v.flags.append("simbolo_nao_mapeado_lido_como_±")
    if m.group("unit"):
        v.unit = m.group("unit").strip()
    if m.group("mark"):
        v.flags.append(f"marcador:{m.group('mark')}")
    return v


def parse_text_values(sentence: str) -> list[tuple[Value, int, int]]:
    """Valores com unidade dentro de uma frase. Devolve (valor, início, fim)."""
    out = []
    for m in TEXT_VALUE_RE.finditer(sentence):
        unit = m.group("unit").strip()
        # "%" e "mm" sozinhos só contam perto de uma medida
        v = Value(raw=m.group(0).strip())
        opw = (m.group("opw") or "").lower()
        op = m.group("op") or ""
        v.operator = _OP_WORDS.get(opw, "") or _OP_SYMBOLS.get(op, op) or "="
        v.value = m.group("num").replace("−", "-")
        v.number = to_float(v.value)
        if m.group("num2"):
            v.value2 = m.group("num2")
            v.flags.append("faixa")
        if m.group("err"):
            v.error = m.group("err")
            if m.group("pm") == UNMAPPED:
                v.flags.append("simbolo_nao_mapeado_lido_como_±")
        v.unit = unit
        out.append((v, m.start(), m.end()))
    return out


def find_measure(text: str) -> str:
    for name, rx in vocab.MEASURE_RES:
        if rx.search(text):
            return name
    return ""


def find_unit(text: str) -> str:
    """Unidade escrita num cabeçalho/legenda: '(µM)', '[μM]', 'IC50, µM',
    'µg/mL'. Ignora '%' isolado em frases longas."""
    for m in re.finditer(rf"[\(\[,;]\s*(?P<u>{vocab.UNIT_PATTERN})\s*[\)\],;]?", text):
        return m.group("u").strip()
    for m in re.finditer(rf"(?:in|em|en|/)\s*(?P<u>{vocab.UNIT_PATTERN})", text):
        u = m.group("u").strip()
        if u not in ("h", "min"):
            return u
    m = re.search(rf"(?<![A-Za-z])(?P<u>[µμu]M|nM|mM|[µμu]g\s?/\s?m[lL]|mg\s?/\s?m[lL]|[µμu]g\s?m[lL]\s?[-−–]\s?1)(?![A-Za-z])", text)
    if m:
        return m.group("u").strip()
    return ""


def find_concentration(text: str) -> str:
    """'at 10 µM', 'a 100 µg/mL', '(50 µM)' para % de inibição etc."""
    m = re.search(rf"\b(?:at|a|em|en|à|of|de)\s+({NUM}\s*{vocab.UNIT_PATTERN})", text, re.I)
    if m and not m.group(1).strip().endswith(("h", "min", "%")):
        return m.group(1).strip()
    return ""
