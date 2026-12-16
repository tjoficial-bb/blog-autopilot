"""Ranking de paises pela estrategia de funil por DOR/NICHO (acao `mercado-funil`).
Para cada pais x nicho (so temas com oferta em alguma rede e fora dos sensiveis): soma TODAS as buscas do cluster da dor
(Planejador do Google, ate 500 ideias, volume >= 50) em vez de so 3 sementes, conta as buscas de cauda longa e cruza com as
ofertas disponiveis no pais (AdCombo, Dr Cash, BuyGoods, SmartADV, WebVork). Nota = volume do cluster x ofertas (teto 8) / 8.
Saida: data/mercados/funil_paises.json (ranking de paises e melhores nichos de cada um)."""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from datetime import date

from . import google_ads
from .config import DATA_DIR
from .mercados import PAISES, SENSIVEIS, _sementes
from .oportunidades import _ofertas
from .planner import PROIBIDOS
from .storage import read_json, write_json

# paises novos (id do Google Ads: pais, idioma)
NOVOS = {"FI": (2246, "fi", 1011), "SE": (2752, "sv", 1015), "DK": (2208, "da", 1009), "IE": (2372, "en", 1000), "CZ": (2203, "cs", 1021),
         "SK": (2703, "sk", 1033), "BG": (2100, "bg", 1020), "HR": (2191, "hr", 1039), "NO": (2578, "no", 1013), "BE": (2056, "nl", 1010)}
for _p, (_g, _l, _i) in NOVOS.items():
    google_ads.LOCATIONS.setdefault(_p, _g)
    google_ads.IDIOMAS.setdefault(_l, _i)
    PAISES.setdefault(_p, _l)

PAISES_ANALISE = ["US", "DE", "FR", "GB", "IT", "ES", "MX", "PL", "PT", "NL", "AT", "CH", "RO", "HU", "GR", "FI", "SE", "DK", "IE", "CZ", "SK", "BG", "HR", "NO", "BE"]


def _um(pais: str, tema: str, ofs: list[dict]) -> dict | None:
    lang = PAISES[pais]
    try:
        sem = _sementes(lang).get(tema, [])
        ideias = google_ads.keyword_ideas(sem[:3], pais, lang, limit=500)
    except Exception as e:  # noqa: BLE001
        return {"pais": pais, "tema": tema, "erro": str(e)[:80]}
    ok = [i for i in ideias if i["volume"] >= 50 and not PROIBIDOS.search(i["keyword"])]
    redes: dict[str, int] = {}
    for o in ofs:
        if o["tema"] == tema and pais in o["paises"]:
            redes[o["rede"]] = redes.get(o["rede"], 0) + 1
    n = sum(redes.values())
    vol = sum(i["volume"] for i in ok)
    cpcs = [i["cpc"] for i in ok[:20] if i.get("cpc")]
    return {"pais": pais, "tema": tema, "volume_cluster": vol, "buscas_distintas": len(ok), "cauda_longa": sum(1 for i in ok if i["volume"] <= 1000),
            "cpc": round(sum(cpcs) / len(cpcs), 2) if cpcs else None, "ofertas": n, "redes": redes, "nota": round(vol * min(n, 8) / 8),
            "top": [i["keyword"] for i in ok[:5]]}


def rodar(paises: list[str] | None = None) -> list[str]:
    ofs = _ofertas()
    temas = sorted({o["tema"] for o in ofs} - SENSIVEIS)
    paises = paises or PAISES_ANALISE
    jobs = [(p, t) for p in paises for t in temas if p in PAISES]
    with ThreadPoolExecutor(max_workers=4) as ex:
        res = [r for r in ex.map(lambda a: _um(a[0], a[1], ofs), jobs) if r]
    erros = sum(1 for r in res if r.get("erro"))
    res = [r for r in res if not r.get("erro") and r["ofertas"] > 0]
    por_pais: dict[str, dict] = {}
    for r in res:
        d = por_pais.setdefault(r["pais"], {"nota": 0, "volume": 0, "ofertas": 0, "nichos": []})
        d["nota"] += r["nota"]; d["volume"] += r["volume_cluster"]; d["ofertas"] += r["ofertas"]; d["nichos"].append(r)
    for d in por_pais.values():
        d["nichos"].sort(key=lambda x: -x["nota"])
        d["nichos"] = d["nichos"][:8]
    rank = dict(sorted(por_pais.items(), key=lambda kv: -kv[1]["nota"]))
    write_json(DATA_DIR / "mercados" / "funil_paises.json", {"data": date.today().isoformat(), "erros": erros, "ranking": rank})
    log = [f"{p}: nota {d['nota']:,} | volume dos clusters {d['volume']:,} | ofertas {d['ofertas']} | melhores: "
           + ", ".join(f"{n['tema']} ({n['volume_cluster']:,}/{n['ofertas']} of.)" for n in d["nichos"][:3]) for p, d in rank.items()]
    return log + [f"erros do planner: {erros}"]
