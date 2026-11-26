"""Estruturas de dados do LFQMMiner (sem dependências externas)."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any


@dataclass
class Word:
    text: str
    x0: float
    x1: float
    top: float
    bottom: float
    size: float
    bold: bool = False
    italic: bool = False
    unmapped: bool = False


@dataclass
class Line:
    """Uma linha de texto reconstruída a partir dos caracteres do PDF."""

    page: int  # posição física da página no PDF (1, 2, 3...)
    number: int  # ordem de leitura da linha na página (1, 2, 3...)
    text: str
    x0: float
    x1: float
    top: float
    bottom: float
    size: float
    column: str = "full"  # "left", "right" ou "full"
    words: list[Word] = field(default_factory=list)
    cells: list[tuple[str, float, float]] = field(default_factory=list)  # pedaços separados por vãos largos
    section: str = ""  # seção do artigo (preenchida depois)
    is_heading: bool = False
    is_margin: bool = False  # cabeçalho/rodapé da página
    flags: list[str] = field(default_factory=list)

    @property
    def bold_words(self) -> list[str]:
        return [w.text for w in self.words if w.bold]


@dataclass
class Page:
    number: int
    width: float
    height: float
    lines: list[Line] = field(default_factory=list)
    has_text: bool = True
    columns: int = 1
    label: str = ""  # número impresso na página, se encontrado
    rotated: bool = False
    flags: list[str] = field(default_factory=list)

    @property
    def text(self) -> str:
        return "\n".join(ln.text for ln in self.lines)


@dataclass
class TableCell:
    text: str
    row: int
    col: int
    x0: float = 0.0
    x1: float = 0.0


@dataclass
class Table:
    """Tabela encontrada no PDF, com a legenda e as notas de rodapé."""

    table_id: str  # ex.: "Table 2" (como escrito no artigo)
    file: str
    page: int
    caption: str
    header: list[list[str]]  # linhas de cabeçalho (podem ser várias)
    rows: list[list[str]]  # corpo da tabela (texto literal de cada célula)
    footnotes: list[str] = field(default_factory=list)
    line_numbers: list[int] = field(default_factory=list)  # linhas do corpo
    method: str = "regra"  # "regra" ou "ia:<modelo>"
    flags: list[str] = field(default_factory=list)
    row_line_numbers: list[int] = field(default_factory=list)
    raw_lines: list[str] = field(default_factory=list)
    row_texts: list[str] = field(default_factory=list)  # texto literal de cada linha/bloco da tabela
    row_line_ends: list[int] = field(default_factory=list)


@dataclass
class PdfDoc:
    path: str
    name: str
    sha256: str
    n_pages: int
    pages: list[Page] = field(default_factory=list)
    metadata: dict[str, Any] = field(default_factory=dict)
    role: str = "desconhecido"  # "artigo", "suplemento" ou "desconhecido"
    errors: list[str] = field(default_factory=list)
    read_seconds: float = 0.0

    def all_lines(self) -> list[Line]:
        return [ln for p in self.pages for ln in p.lines]


@dataclass
class Evidence:
    """De onde veio a informação: arquivo, página, linha, tabela e trecho."""

    file: str = ""
    role: str = ""  # artigo / suplemento
    page: int = 0
    page_label: str = ""
    line_start: int = 0
    line_end: int = 0
    table: str = ""
    table_row: str = ""
    table_col: str = ""
    snippet: str = ""
    method: str = "regra"  # "regra", "ia:<provedor>/<modelo>", "ocr-ia:..."
    verified: str = ""  # "exato", "aproximado", "nao_encontrado", ""

    def ref(self) -> str:
        parts = []
        if self.file:
            parts.append(self.file)
        if self.page:
            parts.append(f"p. {self.page}")
        if self.line_start:
            parts.append(
                f"l. {self.line_start}" if self.line_end in (0, self.line_start)
                else f"l. {self.line_start}-{self.line_end}"
            )
        if self.table:
            parts.append(self.table)
        return ", ".join(parts)


@dataclass
class Compound:
    cid: str  # identificador usado no artigo (ex.: "3", "2a", "S1")
    name: str = ""
    isolation: str = "incerto"  # ver ISOLATION_CLASSES
    isolation_evidence: Evidence = field(default_factory=Evidence)
    sample: str = ""  # material de onde foi isolado (extrato, fração, parte)
    is_new: bool | None = None
    name_evidence: Evidence = field(default_factory=Evidence)
    aliases: list[str] = field(default_factory=list)
    rule_cues: list[str] = field(default_factory=list)
    ai_class: str = ""
    ai_method: str = ""
    flags: list[str] = field(default_factory=list)


ISOLATION_CLASSES = (
    "isolado",  # isolado/purificado neste estudo
    "padrão/controle",  # substância de referência, controle positivo
    "derivado sintético",  # preparado por síntese/semissíntese
    "identificado sem isolamento",  # anotado por MS, desreplicação, CG-EM...
    "apenas citado",  # mencionado (introdução, discussão, referências)
    "incerto",
)


@dataclass
class Result:
    """Uma linha da tabela final: composto × ensaio × resultado."""

    doi: str = ""
    compound_id: str = ""
    compound_name: str = ""
    isolation: str = ""
    isolation_snippet: str = ""
    sample: str = ""
    activity: str = ""
    target: str = ""
    measure: str = ""
    operator: str = ""
    value: str = ""
    error: str = ""
    unit: str = ""
    categorical: str = ""
    concentration: str = ""
    conditions: str = ""
    evidence: Evidence = field(default_factory=Evidence)
    status: str = "REVISAR"
    reasons: list[str] = field(default_factory=list)
    human: str = ""  # "", "confirmado", "corrigido", "descartado"
    key: str = ""  # identificador estável da linha (para a revisão humana)


@dataclass
class ArticleResult:
    key: str
    title: str = ""
    doi: str = ""
    doi_status: str = ""
    doi_evidence: Evidence = field(default_factory=Evidence)
    journal: str = ""
    year: str = ""
    files: list[str] = field(default_factory=list)
    study_type: str = ""
    compounds: list[Compound] = field(default_factory=list)
    results: list[Result] = field(default_factory=list)
    tables: list[Table] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    seconds: float = 0.0
    llm_calls: list[dict[str, Any]] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)
