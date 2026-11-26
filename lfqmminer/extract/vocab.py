"""Vocabulário multilíngue usado pelas regras (inglês, português, espanhol,
francês, alemão e italiano).

As regras só servem para ACHAR candidatos e pistas; a decisão final de
casos ambíguos é da IA + revisor. O laboratório pode ampliar o vocabulário
sem mexer no código: basta criar o arquivo `vocabulario_extra.json` na pasta
de dados do programa (veja config.py) com as mesmas chaves deste módulo.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

# --------------------------------------------------------------------------
# Seções do artigo (títulos)
# --------------------------------------------------------------------------
SECTION_PATTERNS: dict[str, list[str]] = {
    "resumo": [r"abstract", r"resumo", r"resumen", r"r[ée]sum[ée]", r"zusammenfassung", r"riassunto",
               r"summary", r"graphical abstract"],
    "introducao": [r"introduction", r"introdu[çc][ãa]o", r"introducci[óo]n", r"einleitung", r"introduzione",
                   r"background"],
    "metodos": [r"(materials? and |material e |materiais e |material y |materiales y )?(methods?|m[ée]todos?)",
                r"experimental( section| part| procedures?)?", r"parte experimental", r"secci[óo]n experimental",
                r"partie exp[ée]rimentale", r"mat[ée]riel et m[ée]thodes", r"material und methoden",
                r"methodology", r"metodologia", r"metodolog[íi]a", r"general experimental procedures?",
                r"procedimentos? experimenta(l|is)"],
    "isolamento": [r"(extraction|isolation|purification|fractionation)( and (isolation|purification|identification))?",
                   r"isolamento", r"extra[çc][ãa]o( e isolamento)?", r"aislamiento", r"extracci[óo]n( y aislamiento)?",
                   r"isolement", r"isolierung", r"isolamento e purifica[çc][ãa]o"],
    "material_biologico": [r"plant material", r"material vegetal", r"biological material", r"fungal material",
                           r"(strain|organism|animal) (material|collection)", r"coleta", r"colecta"],
    "ensaios": [r"(biological|in vitro|in vivo|pharmacological|antimicrobial|antioxidant|cytotoxic(ity)?|enzyme|"
                r"antiparasitic|anti-?inflammatory|antibacterial|antifungal) (assays?|activit(y|ies)|evaluation|tests?)",
                r"bioassays?", r"ensaios? biol[óo]gicos?", r"atividades? biol[óo]gicas?", r"ensayos? biol[óo]gicos?",
                r"actividad(es)? biol[óo]gicas?", r"essais biologiques", r"biologische (tests|aktivit[äa]t)",
                r"cell (culture|viability)", r"statistical analysis", r"an[áa]lise estat[íi]stica"],
    "resultados": [r"results?( and discussion)?", r"resultados?( e discuss[ãa]o| y discusi[óo]n)?",
                   r"r[ée]sultats( et discussion)?", r"ergebnisse( und diskussion)?", r"risultati"],
    "discussao": [r"discussion", r"discuss[ãa]o", r"discusi[óo]n", r"diskussion", r"discussione"],
    "conclusao": [r"conclusions?", r"conclus[ãa]o", r"conclusi[óo]n(es)?", r"schlussfolgerung(en)?",
                  r"concluding remarks", r"conclusioni"],
    "agradecimentos": [r"acknowledge?ments?", r"agradecimentos?", r"agradecimientos?", r"remerciements",
                       r"danksagung", r"funding", r"financiamento", r"author contributions?",
                       r"conflicts? of interest", r"declaration of (competing )?interests?", r"data availability",
                       r"institutional review board statement", r"informed consent statement",
                       r"supplementary materials?", r"supporting information", r"material suplementar",
                       r"informa[çc][ãa]o suplementar", r"abbreviations"],
    "referencias": [r"references?( and notes)?", r"refer[êe]ncias( bibliogr[áa]ficas)?", r"referencias",
                    r"r[ée]f[ée]rences", r"literatur(verzeichnis)?", r"bibliograph(y|ie)", r"bibliografia",
                    r"literature cited", r"notes and references", r"riferimenti"],
}

# --------------------------------------------------------------------------
# Legendas de tabela/figura (qualquer idioma comum)
# --------------------------------------------------------------------------
TABLE_CAPTION_RE = re.compile(
    r"^\s*(table|tabela|tabla|tableau|tabelle|tabella|tab\.)\s*"
    r"(S\s?\d+[A-Za-z]?|\d+[A-Za-z]?|[IVXLC]+)\b\s*[.:|\-–—]?\s*(.*)$",
    re.I,
)
TABLE_CONT_RE = re.compile(r"\b(cont(\.|inued|inua[çc][ãa]o|inuaci[óo]n)?|\(cont\.?\)|suite|fortsetzung)\b", re.I)
FIGURE_CAPTION_RE = re.compile(
    r"^\s*(figure|fig\.|figura|abbildung|abb\.|scheme|esquema|sch[ée]ma|chart|gr[áa]fico)\s*"
    r"(S\s?\d+[A-Za-z]?|\d+[A-Za-z]?)\b\s*[.:|\-–—]?\s*(.*)$",
    re.I,
)

# --------------------------------------------------------------------------
# Tipos de medida
# --------------------------------------------------------------------------
# nome canônico -> padrões (sem âncora). A ordem importa: mais específicos antes.
MEASURES: list[tuple[str, str]] = [
    ("MIC50", r"MIC\s?50"), ("MIC90", r"MIC\s?90"),
    ("IC50", r"IC\s?50"), ("IC90", r"IC\s?90"), ("IC25", r"IC\s?25"),
    ("EC50", r"EC\s?50"), ("EC90", r"EC\s?90"),
    ("CC50", r"CC\s?50"), ("GI50", r"GI\s?50"), ("TGI", r"TGI"), ("LC50", r"LC\s?50"), ("LC90", r"LC\s?90"),
    ("LD50", r"LD\s?50"), ("ED50", r"ED\s?50"), ("ID50", r"ID\s?50"), ("TC50", r"TC\s?50"),
    ("CE50", r"CE\s?50"), ("CI50", r"CI\s?50"), ("DL50", r"DL\s?50"), ("CL50", r"CL\s?50"),
    ("MIC", r"MIC|CIM|CMI"), ("MBC", r"MBC|CBM"), ("MFC", r"MFC|CFM"), ("MMC", r"MMC"),
    ("Ki", r"K\s?i\b"), ("Kd", r"K\s?[dD]\b"), ("SI", r"\bSI\b|selectivity index|[íi]ndice de seletividade"),
    ("% inibição", r"%\s?inhibition|inhibition\s?\(%\)|inhibition\s?%|%\s?inibi[çc][ãa]o|inibi[çc][ãa]o\s?\(%\)|%\s?inhibici[óo]n"),
    ("% viabilidade", r"%\s?(cell )?viability|viability\s?\(%\)|%\s?viabilidade|viabilidade\s?\(%\)"),
    ("% atividade", r"%\s?activity|activity\s?\(%\)|%\s?atividade"),
    ("halo de inibição", r"(zone|diameter|halo)s? of inhibition|inhibition zone|halo de inibi[çc][ãa]o|zona de inhibici[óo]n"),
    ("% sequestro", r"%\s?(scavenging|radical scavenging)|scavenging\s?\(%\)|%\s?sequestro"),
    ("TEAC", r"TEAC"), ("ORAC", r"ORAC"), ("FRAP", r"FRAP"),
]
MEASURE_RES = [(name, re.compile(rf"(?<![A-Za-z]){pat}(?![a-z])", re.I)) for name, pat in MEASURES]

# --------------------------------------------------------------------------
# Unidades
# --------------------------------------------------------------------------
UNIT_PATTERN = (
    r"(?:[µμu]g\s?/\s?m[lL]|[µμu]g\s?m[lL]\s?[-−–]\s?1|mg\s?/\s?m[lL]|mg\s?m[lL]\s?[-−–]\s?1|ng\s?/\s?m[lL]|"
    r"g\s?/\s?m[lL]|mg\s?/\s?L|[µμu]g\s?/\s?L|mg\s?/\s?kg|g\s?/\s?kg|[µμu]g\s?/\s?(?:disc|disk|well|po[çc]o|disco)|"
    r"[µμu]mol\s?/\s?L|mmol\s?/\s?L|nmol\s?/\s?L|[µμu]mol\s?L\s?[-−–]\s?1|mmol\s?L\s?[-−–]\s?1|"
    r"[pnµμum]M|M\b|ppm|ppb|IU\s?/\s?m[lL]|U\s?/\s?m[lL]|mg\s?TE\s?/\s?g|mg\s?GAE\s?/\s?g|"
    r"mm\b|cm\b|%|h\b|min\b)"
)
UNIT_RE = re.compile(UNIT_PATTERN)

# --------------------------------------------------------------------------
# Resultados categóricos e sinais de "sem dado"
# --------------------------------------------------------------------------
CATEGORICAL: dict[str, str] = {
    r"inactive|inativo|inativa|inactivo|inactiva|inactif|inaktiv|not active|no activity|sem atividade|"
    r"sin actividad|no effect|sem efeito": "inativo",
    r"active|ativo|ativa|activo|activa|actif|aktiv": "ativo",
    r"weak(ly active)?|fraco|fraca|d[ée]bil|faible": "fraco",
    r"moderate(ly active)?|moderado|moderada|mod[ée]r[ée]": "moderado",
    r"strong(ly active)?|potent|forte|fuerte|potente": "forte",
    r"n\.?\s?a\.?|not applicable": "NA",
    r"n\.?\s?d\.?|not determined|n[ãa]o determinado|no determinado": "ND",
    r"n\.?\s?t\.?|not tested|n[ãa]o testado|no ensayado": "NT",
}
NO_DATA_TOKENS = {"-", "–", "—", "−", "", "/", "nd", "n.d.", "nt", "n.t.", "na", "n.a.", "ni", "n.i."}

# --------------------------------------------------------------------------
# Pistas de isolamento / identidade do composto
# --------------------------------------------------------------------------
ISOLATION_CUES = [
    r"\bisolated\b", r"\bisolation\b", r"\bpurified\b", r"\bafford(ed|ing)?\b", r"\byield(ed|ing)?\b",
    r"\bto give\b", r"\bgave\b", r"\bobtained\b", r"\bfurnish(ed)?\b", r"\bprovid(ed|ing)\b", r"\bresulted in\b",
    r"\bisolad[oa]s?\b", r"\bisolamento\b", r"\bpurificad[oa]s?\b", r"\bobtid[oa]s?\b", r"\bforneceu\b",
    r"\bfornecendo\b", r"\brendeu\b", r"\baislad[oa]s?\b", r"\bobtenid[oa]s?\b", r"\bpurificad[oa]s?\b",
    r"\bisol[ée]e?s?\b", r"\bobtenue?s?\b", r"\bisoliert\b", r"\bgereinigt\b", r"\breisolat(ed|ion)\b",
    r"\bnew (natural product|compound|metabolite)s?\b", r"\bnovel\b", r"\bnov[oa]s? (composto|metab[óo]lito)",
]
ISOLATION_STRONG = [
    r"\(\s*\d+(?:[.,]\d+)?\s*mg\s*\)",  # "(12.5 mg)"
    r"\b\d+(?:[.,]\d+)?\s*mg\s+of\b", r"\b\d+(?:[.,]\d+)?\s*mg\s+de\b",
    r"\[\s*α\s*\]\s*[dD]", r"\bHR-?ESI-?MS\b", r"\bHRESIMS\b", r"\bm\.?p\.?\b|\bmelting point\b|ponto de fus[ãa]o",
    r"\bamorphous (powder|solid)\b|\bwhite (powder|solid|crystals)\b|\byellow (powder|solid|oil)\b|"
    r"\bcolou?rless (oil|crystals|needles)\b|\bp[óo] amorfo\b|\bs[óo]lido (branco|amarelo)\b|\b[óo]leo (amarelo|incolor)\b",
]
STANDARD_CUES = [
    r"positive control", r"negative control", r"reference (drug|compound|standard)", r"\bstandard\b",
    r"used as (a )?(control|reference|standard)", r"controle positivo", r"controle negativo",
    r"f[áa]rmaco de refer[êe]ncia", r"padr[ãa]o", r"control positivo", r"f[áa]rmaco de referencia",
    r"t[ée]moin positif", r"r[ée]f[ée]rence", r"positivkontrolle", r"commercially available|purchased|"
    r"obtained from sigma|sigma-aldrich|adquirid[oa]|comercial",
]
SYNTHETIC_CUES = [
    r"\bsynthesi[sz]ed\b", r"\bsynthesis\b", r"\bsemi-?synthe", r"\bderivatives? (were|was) (prepared|obtained)",
    r"\bprepared (by|from|via)\b", r"\bacetylation\b", r"\bmethylation\b", r"\besterification\b", r"\breaction\b",
    r"\bsintetizad[oa]s?\b", r"\bs[íi]ntese\b", r"\bsemissint", r"\bderivad[oa]s? (sint[ée]tic|preparad)",
    r"\bsintetizad[oa]s?\b", r"\bs[íi]ntesis\b", r"\bsynth[ée]tis[ée]", r"\bsynthetisiert\b",
    r"\bside products?\b", r"\bMannich\b", r"\bcoupling\b", r"\bhydrolysis\b", r"\breflux\b",
]
DEREPLICATION_CUES = [
    r"\bdereplicat", r"\bdesreplica", r"\bmolecular network", r"\brede molecular", r"\bGNPS\b",
    r"\bputative(ly)?\b", r"\btentative(ly)?\b", r"\bannotat(ed|ion)\b", r"\banotad[oa]s?\b", r"\banota[çc][ãa]o\b",
    r"\bmetabolom", r"\bmetabol[óo]mica\b", r"\bUPLC-?(Q?TOF|MS)", r"\bLC-?MS(/MS|\^?2|E)?\b", r"\bHPLC-?(DAD-?)?MS",
    r"\bGC-?MS\b", r"\bCG-?EM\b", r"\bfingerprint", r"\bchemical profil", r"\bperfil (qu[íi]mico|metab)",
    r"\bidentified by (comparison with|MS|mass|HPLC|LC)", r"\bspectral librar", r"\bMS/MS spectra\b",
]
# fonte natural (isolamento de verdade) x síntese química
NATURAL_SOURCE_CUES = [
    r"\bextracts?\b", r"\bextrat[oa]s?\b", r"\bextracto", r"\bfractions?\b", r"\bfra[çc][ãa]o", r"\bvoucher\b",
    r"\bherbarium\b", r"\bherb[áa]rio\b", r"\bcollected\b", r"\bcoletad[oa]s?\b", r"\bplant material\b",
    r"\bmaterial vegetal\b", r"\bleaves\b", r"\bfolhas\b", r"\broots?\b", r"\bra[íi]zes\b", r"\bbark\b",
    r"\bflowers\b", r"\bflores\b", r"\bfruits?\b", r"\bseeds?\b", r"\bstems?\b", r"\bfung(us|i|al)\b",
    r"\bstrain\b", r"\bfermentation\b", r"\bcultivat", r"\bculture (broth|medium)\b", r"\balga(e)?\b",
    r"\bsponge\b", r"\bmarine\b", r"\bpropolis\b", r"\bsephadex\b", r"\bcolumn chromatography\b",
    r"\bcromatografia em coluna\b", r"\bmacerat", r"\bpartition", r"\bparti[çc][ãa]o\b",
]
SYNTHESIS_STRONG_CUES = [
    r"\bmmol\b", r"\bequiv\b", r"\bstirred\b", r"\breflux", r"\breaction mixture\b", r"\bgeneral procedure\b",
    r"\bdropwise\b", r"\bcatalys", r"\bcoupling\b", r"\bsynthetic route\b", r"\bsynthesi[sz]ed\b",
    r"\bsemi-?synthe", r"\bsintetizad", r"\bagitad[oa]\b", r"\brefluxo\b", r"\bprocedimento geral\b",
]
CITED_ONLY_SECTIONS = {"introducao", "referencias", "agradecimentos"}

# Fármacos e substâncias de referência comuns (controle positivo).
REFERENCE_DRUGS = [
    "doxorubicin", "doxorrubicina", "cisplatin", "cisplatina", "paclitaxel", "taxol", "etoposide", "etoposídeo",
    "5-fluorouracil", "5-fu", "camptothecin", "vinblastine", "vincristine", "colchicine", "mitomycin c",
    "ascorbic acid", "ácido ascórbico", "vitamin c", "trolox", "bht", "butylated hydroxytoluene", "gallic acid",
    "ácido gálico", "quercetin", "rutin", "acarbose", "galantamine", "galanthamine", "donepezil", "tacrine",
    "physostigmine", "eserine", "neostigmine", "kojic acid", "ácido kójico", "allopurinol", "indomethacin",
    "indometacina", "dexamethasone", "dexametasona", "diclofenac", "ibuprofen", "celecoxib", "aspirin",
    "l-nmma", "l-name", "ampicillin", "ampicilina", "amoxicillin", "gentamicin", "gentamicina", "ciprofloxacin",
    "ciprofloxacino", "chloramphenicol", "cloranfenicol", "streptomycin", "estreptomicina", "vancomycin",
    "vancomicina", "tetracycline", "tetraciclina", "kanamycin", "penicillin", "oxacillin", "rifampicin",
    "rifampicina", "isoniazid", "isoniazida", "amphotericin b", "anfotericina b", "fluconazole", "fluconazol",
    "ketoconazole", "cetoconazol", "nystatin", "nistatina", "itraconazole", "miltefosine", "miltefosina",
    "benznidazole", "benznidazol", "nifurtimox", "pentamidine", "pentamidina", "suramin", "suramine",
    "chloroquine", "cloroquina", "artemisinin", "artemisinina", "artesunate", "mefloquine", "glucantime",
    "meglumine antimoniate", "antimoniato de meglumina", "praziquantel", "albendazole", "ivermectin",
    "acyclovir", "aciclovir", "ribavirin", "oseltamivir", "metformin", "glibenclamide", "orlistat",
    "staurosporine", "emodin", "sorafenib", "imatinib", "erlotinib", "gefitinib", "tamoxifen", "curcumin",
]

# Linhagens celulares (alvo/modelo) — lista base; a IA cobre o resto.
CELL_LINES = [
    "HeLa", "MCF-7", "MCF7", "MDA-MB-231", "MDA-MB-468", "T47D", "A549", "H460", "NCI-H460", "H1299", "HepG2",
    "Hep G2", "Huh7", "Huh-7", "SMMC-7721", "HCT116", "HCT-116", "HCT-8", "HT-29", "HT29", "SW480", "SW620",
    "Caco-2", "LoVo", "PC-3", "PC3", "DU145", "DU-145", "LNCaP", "K562", "K-562", "HL-60", "HL60", "Jurkat",
    "U937", "MOLT-4", "THP-1", "U87", "U-87 MG", "U251", "SH-SY5Y", "A375", "B16F10", "B16-F10", "SK-OV-3",
    "OVCAR-3", "SK-MEL-28", "SK-BR-3", "KB", "PANC-1", "MIA PaCa-2", "BGC-823", "SGC-7901", "AGS", "ACHN",
    "786-O", "A431", "A427", "RAW 264.7", "RAW264.7", "J774", "J774A.1", "J774.A1", "Vero", "HEK293",
    "HEK-293", "L929", "NIH/3T3", "3T3", "MRC-5", "MCR-5", "WI-38", "HUVEC", "PBMC", "CHO", "BHK-21", "4T1",
    "CT26", "LLC", "HaCaT", "CRL-8155", "PMM", "BV-2", "PC12", "C6", "MDCK", "LLC-MK2",
]

ORGANISMS = [
    r"Staphylococcus aureus", r"S\. aureus", r"MRSA", r"Staphylococcus epidermidis", r"Escherichia coli",
    r"E\. coli", r"Pseudomonas aeruginosa", r"P\. aeruginosa", r"Bacillus subtilis", r"B\. subtilis",
    r"Bacillus cereus", r"Enterococcus faecalis", r"E\. faecalis", r"Klebsiella pneumoniae", r"K\. pneumoniae",
    r"Salmonella [a-z]+", r"Listeria monocytogenes", r"Streptococcus [a-z]+", r"Acinetobacter baumannii",
    r"Mycobacterium tuberculosis", r"M\. tuberculosis", r"Helicobacter pylori", r"Candida albicans",
    r"C\. albicans", r"Candida [a-z]+", r"Cryptococcus neoformans", r"Aspergillus [a-z]+", r"Trichophyton [a-z]+",
    r"Fusarium [a-z]+", r"Leishmania [a-z]+", r"L\. (amazonensis|infantum|donovani|major|braziliensis)",
    r"Trypanosoma cruzi", r"T\. cruzi", r"Trypanosoma brucei( brucei| rhodesiense| gambiense)?",
    r"T\. b(rucei|\.) ?(brucei|rhodesiense)?", r"Plasmodium falciparum", r"P\. falciparum",
    r"Toxoplasma gondii", r"Naegleria fowleri", r"N\. fowleri", r"Acanthamoeba [a-z]+", r"Schistosoma mansoni",
    r"Giardia [a-z]+", r"Entamoeba histolytica", r"Trichomonas vaginalis",
]

ENZYMES = [
    r"acetylcholinesterase|AChE", r"butyrylcholinesterase|BChE|BuChE", r"α-glucosidase|alpha-glucosidase",
    r"α-amylase|alpha-amylase", r"tyrosinase", r"xanthine oxidase", r"PTP1B", r"lipase", r"urease",
    r"COX-1|COX-2|cyclooxygenase", r"5-LOX|lipoxygenase", r"CK2|casein kinase", r"topoisomerase( I{1,2})?",
    r"HIV-1 (protease|integrase|reverse transcriptase)", r"elastase", r"collagenase", r"hyaluronidase",
    r"aldose reductase", r"ACE|angiotensin[- ]converting enzyme", r"MAO-?[AB]|monoamine oxidase",
    r"β-secretase|BACE1", r"DPP-?4|DPP-?IV", r"carbonic anhydrase", r"trypanothione reductase", r"cruzain",
    r"proteasome", r"HDAC", r"kinase", r"protease", r"NF-κB|NF-kB", r"iNOS", r"nitric oxide|NO production",
]

ASSAY_ACTIVITY: list[tuple[str, str]] = [
    ("citotoxicidade", r"cytotoxic|citot[óo]xic|MTT|SRB|sulforhodamine|XTT|resazurin|alamar ?blue|CCK-?8|"
                      r"antiproliferat|antiprolifera|cell viability|viabilidade celular|anticancer|antitumou?r|"
                      r"antitumoral|antineopl"),
    ("antioxidante", r"antioxidant|antioxidante|DPPH|ABTS|FRAP|ORAC|radical scaveng|sequestr|TEAC|"
                     r"lipid peroxidation|β-carotene bleaching"),
    ("antibacteriana", r"antibacterial|antibacteriana|antibacteriano|bacteri"),
    ("antifúngica", r"antifungal|antif[úu]ngic|fungicid|anticandida"),
    ("antimicrobiana", r"antimicrobial|antimicrobiana|antimicrobiano|MIC\b|microdilution|microdilui|disk diffusion|"
                       r"disc diffusion|agar diffusion|difus[ãa]o em [áa]gar"),
    ("antiparasitária", r"antiparasit|leishmanicid|antileishmanial|anti-?leishmania|trypanocid|"
                        r"antitrypanosom|anti-?trypanosom|antiplasmod|antimalarial|antimal[áa]ric|amoebicid|"
                        r"anti-?Naegleria|cysticidal|schistosomicid|anthelmint|anti-?helm"),
    ("antiviral", r"antiviral|anti-?HIV|anti-?HSV|anti-?influenza|anti-?SARS|virucid"),
    ("anti-inflamatória", r"anti-?inflammat|anti-?inflamat|nitric oxide|NO production|TNF-?α|IL-?6|IL-?1β|"
                          r"COX-?2|LPS-?(stimulated|induced)|edema|paw edema"),
    ("inibição enzimática", r"inhibit(ion|ory) (of|activity|assay)|enzyme inhibit|inibi[çc][ãa]o enzim|"
                            r"acetylcholinesterase|AChE|BChE|glucosidase|amylase|tyrosinase|xanthine oxidase|"
                            r"PTP1B|kinase|lipase|urease|elastase|protease|topoisomerase"),
    ("antidiabética", r"antidiabet|hypoglycemic|hipoglic|glucose uptake|insulin"),
    ("neuroprotetora", r"neuroprotect|neuroprote"),
    ("hepatoprotetora", r"hepatoprotect|hepatoprote"),
    ("larvicida/inseticida", r"larvicid|insecticid|inseticid|Aedes aegypti|repellent|repelente"),
    ("fitotóxica", r"phytotoxic|fitot[óo]xic|allelopath|alelop[áa]t|herbicid"),
    ("toxicidade", r"toxicity|toxicidade|Artemia salina|brine shrimp|hemoly|hem[óo]lis|hemolytic"),
]

EXTRACT_WORDS = re.compile(
    r"\b(extract|extracts|extrato|extratos|extracto|extractos|extrait|extrakt|fraction|fractions|fra[çc][ãa]o|"
    r"fra[çc][õo]es|fracci[óo]n|oil|[óo]leo|aceite|essential oil|[óo]leo essencial|propolis|pr[óo]polis|"
    r"infusion|infus[ãa]o|decoction|decoc[çc][ãa]o|tincture|tintura|latex|resin|resina)\b",
    re.I,
)

# Sufixos e padrões que indicam nome químico (para separar nome de palavra comum).
CHEM_SUFFIX_RE = re.compile(
    r"(ine|ines|in|ins|ol|ols|one|ones|ide|ides|oside|osides|side|sides|ate|ates|ene|enes|ane|anes|al|ose|oses|"
    r"one|lactone|lactam|oid|oids|ic acid|acid|ína|ina|ol|ona|ídeo|ideo|ósido|osido|ato|eno|ano|ácido|"
    r"xanthone|flavone|coumarin|quinone|chromene|chromane|terpene|amide|amine|ester|ether)\b",
    re.I,
)
CHEM_PREFIX_RE = re.compile(r"^[\(\[]?[+\-−–±]?[\)\]]?-?|^\(?[RS](,[RS])*\)?-|^(cis|trans|iso|neo|nor|epi|seco|dehydro|dihydro|"
                            r"tetrahydro|hydroxy|methoxy|acetyl|oxo|deoxy|desoxy|O-|N-|α|β|γ|δ|alpha|beta)", re.I)


def compile_any(patterns: list[str]) -> re.Pattern:
    return re.compile("|".join(f"(?:{p})" for p in patterns), re.I)


ISOLATION_CUE_RE = compile_any(ISOLATION_CUES)
ISOLATION_STRONG_RE = compile_any(ISOLATION_STRONG)
STANDARD_CUE_RE = compile_any(STANDARD_CUES)
SYNTHETIC_CUE_RE = compile_any(SYNTHETIC_CUES)
DEREPLICATION_CUE_RE = compile_any(DEREPLICATION_CUES)
NATURAL_SOURCE_RE = compile_any(NATURAL_SOURCE_CUES)
PREVIOUS_ISOLATION_RE = re.compile(
    r"(isolat\w*|obtained|purified|isolad[oa]s?|obtid[oa]s?)[^.;]{0,80}(as (described|reported) (earlier|previously|before)|"
    r"in (a|our) previous (study|work)|previously|em (trabalho|estudo) anterior|anteriormente|previamente)|"
    r"(previously|earlier|anteriormente|previamente) (isolated|described|reported|isolad[oa]s?|descrit[oa]s?)|"
    r"isolation[^.;]{0,60}(has been|was|were) (described|reported) (earlier|previously|elsewhere)",
    re.I)
SYNTHESIS_STRONG_RE = compile_any(SYNTHESIS_STRONG_CUES)
ORGANISM_RE = re.compile("|".join(rf"(?<![A-Za-z])(?:{p})(?![a-z])" for p in ORGANISMS))
ENZYME_RE = re.compile("|".join(rf"(?<![A-Za-z])(?:{p})(?![a-z])" for p in ENZYMES), re.I)
PARASITE_RE = re.compile(r"leishmania|trypanosom|T\. ?cruzi|T\. ?b|plasmodium|falciparum|naegleria|fowleri|"
                         r"toxoplasma|schistosoma|giardia|entamoeba|trichomonas|acanthamoeba|amoeb", re.I)
FUNGUS_RE = re.compile(r"candida|aspergillus|cryptococcus|trichophyton|fusarium|penicillium|saccharomyces|"
                       r"microsporum|sporothrix|fung|albicans|glabrata|krusei|tropicalis|parapsilosis|"
                       r"neoformans|A\. ?(niger|fumigatus|flavus)|T\. ?(rubrum|mentagrophytes)|levedura|yeast",
                       re.I)
BACTERIA_RE = re.compile(r"staphylococc|S\. ?aureus|MRSA|escherichia|E\. ?coli|pseudomonas|bacillus|enterococc|"
                         r"klebsiella|salmonella|listeria|streptococc|acinetobacter|mycobacter|helicobacter|bacteri",
                         re.I)
NORMAL_CELL_RE = re.compile(r"macrophage|fibroblast|J774|RAW ?264|Vero|HEK|L929|3T3|MRC-?5|MCR-?5|WI-?38|HUVEC|"
                            r"PBMC|normal cells?|c[ée]lulas normais|hepatocytes?|PMM|CRL-?8155|HaCaT|erythrocyt|"
                            r"red blood", re.I)
CELL_LINE_RE = re.compile(
    r"(?<![A-Za-z0-9])(" + "|".join(re.escape(c) for c in sorted(set(CELL_LINES), key=len, reverse=True)) +
    r")(?![A-Za-z0-9])"
)
REFERENCE_DRUG_RE = re.compile(
    r"(?<![A-Za-z])(" + "|".join(re.escape(d) for d in sorted(set(REFERENCE_DRUGS), key=len, reverse=True)) +
    r")(?![a-z])", re.I
)
ASSAY_RES = [(name, re.compile(pat, re.I)) for name, pat in ASSAY_ACTIVITY]
SECTION_RES = {k: re.compile(r"^\s*(?:[0-9IVX]+(?:\.[0-9]+)*\.?\s*)?(?:" + "|".join(v) + r")\s*[.:]?\s*$", re.I)
               for k, v in SECTION_PATTERNS.items()}
SECTION_PREFIX_RES = {k: re.compile(r"^\s*(?:[0-9IVX]+(?:\.[0-9]+)*\.?\s*)?(?:" + "|".join(v) + r")\s*[.:]\s+\S", re.I)
                      for k, v in SECTION_PATTERNS.items()}


def load_extra(path: Path) -> None:
    """Acrescenta vocabulário do usuário (sem apagar o padrão)."""
    global CELL_LINE_RE, REFERENCE_DRUG_RE
    if not path.exists():
        return
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return
    for c in data.get("CELL_LINES", []):
        if c not in CELL_LINES:
            CELL_LINES.append(c)
    for d in data.get("REFERENCE_DRUGS", []):
        if d.lower() not in REFERENCE_DRUGS:
            REFERENCE_DRUGS.append(d.lower())
    CELL_LINE_RE = re.compile(
        r"(?<![A-Za-z0-9])(" + "|".join(re.escape(c) for c in sorted(set(CELL_LINES), key=len, reverse=True)) +
        r")(?![A-Za-z0-9])"
    )
    REFERENCE_DRUG_RE = re.compile(
        r"(?<![A-Za-z])(" + "|".join(re.escape(d) for d in sorted(set(REFERENCE_DRUGS), key=len, reverse=True)) +
        r")(?![a-z])", re.I
    )
