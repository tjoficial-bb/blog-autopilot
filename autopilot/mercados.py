"""Comparacao de paises para novos sites de afiliado (saude/infoproduto): volume, dificuldade e sites grandes no topo.
Saida: data/mercados/<PAIS>.json e data/mercados/resumo.json (o painel e o chat leem)."""
from __future__ import annotations

from datetime import date

from . import dataforseo
from .adulto import _grande
from .config import DATA_DIR
from .storage import read_json, write_json

dataforseo.LOCATIONS.update({"CA": 2124, "AU": 2036, "IT": 2380, "PL": 2616, "NL": 2528, "PT": 2620})
JA_TEM = {"DE", "MX", "US"}  # brasmed.de, brasmed.com.mx, mywebsiteofficial.com
PAISES = {"GB": "en", "CA": "en", "AU": "en", "BR": "pt", "PT": "pt", "ES": "es", "FR": "fr", "IT": "it", "PL": "pl", "NL": "nl"}
SEMENTES = {
    "en": ["prostate health supplement", "blood sugar support", "joint pain relief", "tinnitus relief", "weight loss supplement", "sleep aid natural"],
    "pt": ["suplemento para próstata", "controle da glicemia", "dor nas articulações", "zumbido no ouvido", "emagrecer rápido", "insônia natural"],
    "es": ["suplemento para la próstata", "controlar el azúcar en sangre", "dolor de articulaciones", "tinnitus zumbido", "adelgazar rápido", "insomnio natural"],
    "fr": ["complément prostate", "diabète glycémie naturel", "douleur articulaire", "acouphènes soulagement", "perdre du poids rapidement", "insomnie naturel"],
    "it": ["integratore prostata", "glicemia alta rimedi", "dolori articolari rimedi", "acufene rimedi", "dimagrire velocemente", "insonnia rimedi naturali"],
    "pl": ["suplement na prostatę", "obniżenie cukru we krwi", "ból stawów", "szumy uszne", "szybkie odchudzanie", "bezsenność naturalne sposoby"],
    "nl": ["prostaat supplement", "bloedsuiker verlagen", "gewrichtspijn", "oorsuizen", "snel afvallen", "slecht slapen natuurlijk"],
}


def pesquisar(pais: str, n_serp: int = 6) -> dict:
    lang = PAISES[pais]
    itens = dataforseo.opportunities(SEMENTES[lang], pais, lang, top=60)
    kds = [i["difficulty"] for i in itens if i.get("difficulty") is not None]
    serp = []
    for it in itens[:n_serp]:
        rows = dataforseo._post("serp/google/organic/live/regular", [{
            "keyword": it["keyword"], "location_code": dataforseo.LOCATIONS[pais], "language_code": lang, "depth": 10}])
        org = [x for x in (rows[0].get("items") or []) if x.get("type") == "organic"] if rows else []
        doms = [dataforseo.dominio_real(x) for x in org[:10]]
        serp.append({"palavra": it["keyword"], "volume": it["volume"], "grandes": sum(_grande(d) for d in doms), "top3": doms[:3]})
    out = {"pais": pais, "idioma": lang, "data": date.today().isoformat(),
           "buscas_mes_top60": sum(i["volume"] for i in itens),
           "dificuldade_media": round(sum(kds) / len(kds)) if kds else None,
           "grandes_pct_top10": round(100 * sum(s["grandes"] for s in serp) / (10 * len(serp))) if serp else None,
           "top": itens[:15], "serp": serp}
    write_json(DATA_DIR / "mercados" / f"{pais}.json", out)
    return out


def resumo() -> list[dict]:
    linhas = []
    for pais in PAISES:
        p = read_json(DATA_DIR / "mercados" / f"{pais}.json", {})
        if p:
            linhas.append({k: p.get(k) for k in ("pais", "idioma", "buscas_mes_top60", "dificuldade_media", "grandes_pct_top10", "data")})
    write_json(DATA_DIR / "mercados" / "resumo.json", {"linhas": linhas})
    return linhas
