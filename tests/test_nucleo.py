"""Testes do núcleo (não precisam de internet nem de IA)."""
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from lfqmminer.extract.doi import clean_doi  # noqa: E402
from lfqmminer.extract.measures import find_measure, find_unit, parse_cell, parse_text_values  # noqa: E402
from lfqmminer.text_norm import dehyphenate_join, for_match  # noqa: E402


def test_valores_de_celula():
    v = parse_cell("1.08 ± 0.09")
    assert (v.operator, v.value, v.error) == ("=", "1.08", "0.09")
    v = parse_cell("> 200")
    assert (v.operator, v.value) == (">", "200")
    v = parse_cell("0,17 ± 0,03")
    assert v.value == "0,17" and v.error == "0,03" and abs(v.number - 0.17) < 1e-9
    assert parse_cell("(n.d.)").no_data
    assert parse_cell("inactive").categorical_norm == "inativo"
    assert parse_cell("H-3, H-7") is None and parse_cell("3.00 (m)") is None
    v = parse_cell("0.65�0.10")
    assert v.error == "0.10" and "simbolo_nao_mapeado_lido_como_±" in v.flags


def test_valores_em_frase():
    vals = parse_text_values("showed MIC values less than 10 µg/mL and IC50 = 4,2 ± 0,3 μM after 48 h")
    got = [(v.operator, v.value, v.error, v.unit) for v, _, _ in vals]
    assert ("<", "10", "", "µg/mL") in got and ("=", "4,2", "0,3", "μM") in got


def test_medidas_e_unidades():
    assert find_measure("T. cruzi EC50 [μM]*") == "EC50"
    assert find_unit("T. cruzi EC50 [μM]*") == "μM"
    assert find_measure("% Inhibition at 10 µM") == "% inibição"
    assert find_measure("CIM (µg/mL)") == "MIC"


def test_doi():
    assert clean_doi("https://doi.org/10.1016/S0031-9422(00)00123-4.") == "10.1016/S0031-9422(00)00123-4"
    assert clean_doi("doi:10.3390/md21040224)") == "10.3390/md21040224"


def test_hifen_quimico():
    assert dehyphenate_join(["sesqui-", "terpenes"]) == "sesquiterpenes"
    assert dehyphenate_join(["4-chloro-alpha-", "chamigrane"]) == "4-chloro-alpha-chamigrane"
    assert dehyphenate_join(["piperazin-1-", "ylmethyl"]) == "piperazin-1-ylmethyl"


def test_comparacao_tipografica():
    assert for_match("IC₅₀ = 4.2 µM") == for_match("IC50 = 4.2 μM")
    assert for_match("(−)-elatol") == for_match("(-)-elatol")
