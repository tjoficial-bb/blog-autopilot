"""Pesquisa de mercado para sites de aluguel (rank & rent) nos EUA: nichos x cidades, so com dados do Google Ads (gratis).

Para cada cidade e nicho mede quantas pessoas DA CIDADE buscam os termos do servico e quanto os anunciantes pagam por clique.
Dificuldade de ranquear NAO entra aqui: e medida depois, so nas finalistas (gasta DataForSEO).
"""
from __future__ import annotations

from datetime import datetime

from . import google_ads
from .config import DATA_DIR
from .storage import write_json

NICHOS = {
    "plumbing": ["emergency plumber", "plumber near me", "drain cleaning", "sewer line repair", "water heater repair", "burst pipe repair"],
    "tree service": ["tree removal", "tree service", "tree trimming", "stump grinding", "emergency tree removal"],
    "concrete": ["concrete contractor", "concrete driveway", "concrete repair", "concrete patio"],
    "drywall": ["drywall repair", "drywall contractor", "drywall installation", "water damaged drywall"],
    "water damage": ["water damage restoration", "water damage repair", "flood cleanup", "mold remediation"],
    "roofing": ["roof repair", "roofing company", "roofing contractor", "roof replacement"],
}

# cidades de porte medio (cerca de 100 a 300 mil habitantes), de varias regioes
CIDADES = [
    ("Chattanooga", "Tennessee"), ("Knoxville", "Tennessee"), ("Little Rock", "Arkansas"), ("Huntsville", "Alabama"),
    ("Montgomery", "Alabama"), ("Mobile", "Alabama"), ("Spokane", "Washington"), ("Fort Wayne", "Indiana"),
    ("Akron", "Ohio"), ("Toledo", "Ohio"), ("Springfield", "Missouri"), ("Wichita", "Kansas"), ("Boise", "Idaho"),
    ("Salem", "Oregon"), ("Columbia", "South Carolina"), ("Augusta", "Georgia"), ("Savannah", "Georgia"),
    ("Lexington", "Kentucky"), ("Grand Rapids", "Michigan"), ("Des Moines", "Iowa"),
]


def ranking(cidades=CIDADES, nichos=NICHOS, lang="en", pais="United States", saida="ranking-eua.json", sufixo_estado="State of ") -> dict:
    moeda = google_ads.moeda()
    linhas, falhas = [], []
    for cidade, estado in cidades:
        nome = f"{cidade},{sufixo_estado}{estado},{pais}"
        try:
            geo = google_ads.geo_por_nome(nome, lang)
            if not geo:
                falhas.append(f"{cidade}: nao achada no Google")
                continue
            todas = sorted({k for ks in nichos.values() for k in ks})
            m = google_ads.metricas(todas, geo, lang)
        except Exception as e:  # noqa: BLE001
            falhas.append(f"{cidade}: {str(e)[:120]}")
            continue
        g = lambda k: m.get(k.lower()) or m.get(google_ads._sa(k.lower())) or {}  # noqa: E731
        for nicho, ks in nichos.items():
            vol = sum(g(k).get("volume", 0) for k in ks)
            com_cpc = [(g(k)["volume"], g(k)["cpc"]) for k in ks if g(k).get("volume") and g(k).get("cpc")]
            peso = sum(v for v, _ in com_cpc)
            cpc = round(sum(v * c for v, c in com_cpc) / peso, 2) if peso else 0.0
            idx = [int(g(k)["indice"]) for k in ks if g(k).get("indice") is not None and g(k).get("volume")]
            linhas.append({"cidade": f"{cidade}, {estado}", "nicho": nicho, "buscas_mes": vol, "cpc": cpc,
                           "valor_cliques": round(vol * cpc), "anuncios_0a100": round(sum(idx) / len(idx)) if idx else None,
                           "termos": {k: g(k).get("volume", 0) for k in ks}})
    linhas.sort(key=lambda x: -x["valor_cliques"])
    res = {"atualizado": datetime.now().isoformat(timespec="seconds"), "moeda": moeda, "linhas": linhas, "falhas": falhas}
    write_json(DATA_DIR / "aluguel" / saida, res)
    return res


# ---- Brasil (capitais) e America Latina: so Google Ads ----
NICHOS_BR = {
    "desentupidora": ["desentupidora", "desentupimento", "desentupidora 24 horas", "desentupir vaso", "desentupir pia", "limpa fossa"],
    "dedetizacao": ["dedetizadora", "dedetizacao", "controle de pragas", "dedetizacao de baratas", "desratizacao"],
    "chaveiro": ["chaveiro 24 horas", "chaveiro", "abertura de portas", "troca de fechadura"],
    "caixa dagua": ["limpeza de caixa d'agua", "limpeza de caixa dagua", "higienizacao de caixa d'agua"],
    "ar condicionado": ["manutencao ar condicionado", "instalacao ar condicionado", "limpeza de ar condicionado", "conserto de ar condicionado"],
}
CAPITAIS_BR = [("Curitiba", "State of Parana"), ("Porto Alegre", "State of Rio Grande do Sul"), ("Goiania", "State of Goias"),
               ("Salvador", "State of Bahia"), ("Fortaleza", "State of Ceara"), ("Recife", "State of Pernambuco"),
               ("Brasilia", "Federal District"), ("Florianopolis", "State of Santa Catarina"), ("Vitoria", "State of Espirito Santo"),
               ("Campo Grande", "State of Mato Grosso do Sul"), ("Belem", "State of Para"), ("Manaus", "State of Amazonas"),
               ("Natal", "State of Rio Grande do Norte"), ("Joao Pessoa", "State of Paraiba"), ("Maceio", "State of Alagoas"),
               ("Sao Luis", "State of Maranhao"), ("Teresina", "State of Piaui"), ("Aracaju", "State of Sergipe"),
               ("Cuiaba", "State of Mato Grosso"), ("Porto Velho", "State of Rondonia")]
NICHOS_ES = {
    "plomero": ["plomero", "plomero urgente", "destape de cañerías", "destapar cañerías", "plomeria 24 horas"],
    "fumigacion": ["fumigación", "control de plagas", "fumigación de cucarachas", "fumigador"],
    "cerrajero": ["cerrajero 24 horas", "cerrajero", "apertura de puertas", "cambio de cerradura"],
    "limpieza de tanques": ["limpieza de tanque de agua", "limpieza de cisterna", "limpieza de tinaco"],
    "aire acondicionado": ["reparación aire acondicionado", "instalación aire acondicionado", "mantenimiento aire acondicionado"],
}
CIDADES_LATAM = [("Medellin", "Antioquia", "Colombia"), ("Cali", "Valle del Cauca", "Colombia"), ("Barranquilla", "Atlantico", "Colombia"),
                 ("Bucaramanga", "Santander", "Colombia"), ("Santiago", "Santiago Metropolitan Region", "Chile"),
                 ("Valparaiso", "Valparaiso Region", "Chile"), ("Concepcion", "Biobio Region", "Chile"),
                 ("Lima", "Lima Region", "Peru"), ("Arequipa", "Arequipa Region", "Peru"), ("Trujillo", "La Libertad Region", "Peru"),
                 ("Cordoba", "Cordoba Province", "Argentina"), ("Rosario", "Santa Fe Province", "Argentina"),
                 ("Mendoza", "Mendoza Province", "Argentina"), ("Montevideo", "Montevideo Department", "Uruguay"),
                 ("Quito", "Pichincha", "Ecuador"), ("Guayaquil", "Guayas", "Ecuador"),
                 ("Guadalajara", "Jalisco", "Mexico"), ("Monterrey", "Nuevo Leon", "Mexico"), ("Puebla", "Puebla", "Mexico"),
                 ("Queretaro", "Queretaro", "Mexico")]


def ranking_br_latam() -> dict:
    br = ranking(CAPITAIS_BR, NICHOS_BR, "pt", "Brazil", "ranking-capitais-br.json")
    linhas, falhas = [], []
    for cid, est, pais in CIDADES_LATAM:
        r = ranking([(cid, est)], NICHOS_ES, "es", pais, "ranking-latam.json")
        for l in r["linhas"]:
            l["cidade"] = f"{cid}, {pais}"
            linhas.append(l)
        falhas += [f"{cid}: {f}" for f in r["falhas"]]
    linhas.sort(key=lambda x: -x["valor_cliques"])
    lat = {"atualizado": datetime.now().isoformat(timespec="seconds"), "moeda": br["moeda"], "linhas": linhas, "falhas": falhas}
    write_json(DATA_DIR / "aluguel" / "ranking-latam.json", lat)
    return {"br": br, "latam": lat}


def comparar_desentupidora() -> dict:
    """Mesmos termos de busca do desentupebh (sem os que citam BH ou bairros) medidos em cada capital + BH de referencia."""
    import re
    from .storage import read_json
    e = read_json(DATA_DIR / "aluguel" / "desentupidora-belo-horizonte.json", {})
    locais = {x.lower() for x in (e.get("bairros") or [])} | {"bh", "belo horizonte", "mg", "minas", "nova lima", "contagem", "betim"}
    termos = []
    for i in e.get("ideias") or []:
        k = i["keyword"].lower()
        if any(re.search(rf"\b{re.escape(l)}\b", k) for l in locais if l):
            continue
        termos.append(k)
    termos = termos[:60]
    cidades = [("Belo Horizonte", "State of Minas Gerais"), ("Sao Paulo", "State of Sao Paulo")] + CAPITAIS_BR
    linhas, falhas = [], []
    for cidade, estado in cidades:
        try:
            geo = google_ads.geo_por_nome(f"{cidade},{estado},Brazil", "pt")
            m = google_ads.metricas(termos, geo, "pt") if geo else {}
        except Exception as ex:  # noqa: BLE001
            falhas.append(f"{cidade}: {str(ex)[:100]}")
            continue
        g = lambda k: m.get(k) or m.get(google_ads._sa(k)) or {}  # noqa: E731
        vol = sum(g(k).get("volume", 0) for k in termos)
        pesos = [(g(k)["volume"], g(k)["cpc"]) for k in termos if g(k).get("volume") and g(k).get("cpc")]
        cpc = round(sum(v * c for v, c in pesos) / sum(v for v, _ in pesos), 2) if pesos else 0
        idx = [(g(k)["volume"], int(g(k)["indice"])) for k in termos if g(k).get("volume") and g(k).get("indice") is not None]
        anun = round(sum(v * i for v, i in idx) / sum(v for v, _ in idx)) if idx else None
        linhas.append({"cidade": cidade, "buscas_mes": vol, "cpc": cpc, "valor_cliques": round(vol * cpc), "anuncios_0a100": anun})
    linhas.sort(key=lambda x: -x["buscas_mes"])
    res = {"atualizado": datetime.now().isoformat(timespec="seconds"), "n_termos": len(termos), "linhas": linhas, "falhas": falhas}
    write_json(DATA_DIR / "aluguel" / "desentupidora-capitais.json", res)
    return res
