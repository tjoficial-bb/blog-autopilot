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


def ranking(cidades=CIDADES, nichos=NICHOS) -> dict:
    moeda = google_ads.moeda()
    linhas, falhas = [], []
    for cidade, estado in cidades:
        nome = f"{cidade},State of {estado},United States"
        try:
            geo = google_ads.geo_por_nome(nome, "en")
            if not geo:
                falhas.append(f"{cidade}: nao achada no Google")
                continue
            todas = sorted({k for ks in nichos.values() for k in ks})
            m = google_ads.metricas(todas, geo)
        except Exception as e:  # noqa: BLE001
            falhas.append(f"{cidade}: {str(e)[:120]}")
            continue
        for nicho, ks in nichos.items():
            vol = sum(m.get(k, {}).get("volume", 0) for k in ks)
            com_cpc = [(m[k]["volume"], m[k]["cpc"]) for k in ks if k in m and m[k]["volume"] and m[k]["cpc"]]
            peso = sum(v for v, _ in com_cpc)
            cpc = round(sum(v * c for v, c in com_cpc) / peso, 2) if peso else 0.0
            idx = [int(m[k]["indice"]) for k in ks if k in m and m[k].get("indice") is not None and m[k]["volume"]]
            linhas.append({"cidade": f"{cidade}, {estado}", "nicho": nicho, "buscas_mes": vol, "cpc": cpc,
                           "valor_cliques": round(vol * cpc), "anuncios_0a100": round(sum(idx) / len(idx)) if idx else None,
                           "termos": {k: m.get(k, {}).get("volume", 0) for k in ks}})
    linhas.sort(key=lambda x: -x["valor_cliques"])
    res = {"atualizado": datetime.now().isoformat(timespec="seconds"), "moeda": moeda, "linhas": linhas, "falhas": falhas}
    write_json(DATA_DIR / "aluguel" / "ranking-eua.json", res)
    return res
