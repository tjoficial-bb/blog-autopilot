"""Modulo de saude por afiliacao (separado de todos os outros): dois sites, masculino e feminino.

Pesquisa de demanda: volume e dificuldade dos temas em cada mercado (DataForSEO), para decidir onde comecar.
Saida: data/adulto/sites.json (estrutura dos dois sites) e data/adulto/pesquisa-<site>-<PAIS>.json.
Sem conteudo explicito: so temas de saude sexual, lubrificantes e saude intima, com as regras de conformidade do sistema.
"""
from __future__ import annotations

from datetime import date

from . import dataforseo
from .config import DATA_DIR
from .storage import read_json, write_json

MERCADOS = {"US": "en", "BR": "pt", "MX": "es", "DE": "de"}

# temas-semente por site e idioma (so saude e bem-estar, sem linguagem sexual explicita)
SEMENTES = {
    "masculino": {
        "pt": ["saude masculina", "pomada para ereção", "cápsula para ereção", "cápsula para libido masculina", "disfunção erétil", "ejaculação precoce", "creme retardante", "testosterona natural"],
        "en": ["male enhancement pills", "erection cream", "erection pills", "male libido supplement", "erectile dysfunction", "premature ejaculation", "delay spray", "natural testosterone booster"],
        "es": ["pastilla para erección", "crema para erección", "cápsulas para libido masculina", "disfunción eréctil", "eyaculación precoz", "retardante masculino", "testosterona natural"],
        "de": ["potenzmittel", "potenzpille", "potenzcreme", "libido kapseln mann", "erektile dysfunktion", "vorzeitige ejakulation", "verzögerungsspray", "natürliches testosteron"],
    },
    "feminino": {
        "pt": ["lubrificante intimo", "gel lubrificante", "cápsula para libido feminina", "creme para libido feminina", "ressecamento vaginal", "menopausa libido", "saude intima feminina"],
        "en": ["female libido supplement", "libido pills for women", "personal lubricant", "vaginal dryness", "menopause libido", "women's intimate health"],
        "es": ["lubricante intimo", "gel lubricante", "pastillas para libido femenina", "sequedad vaginal", "menopausia libido", "salud intima femenina"],
        "de": ["gleitgel", "gleitmittel", "libido kapseln frau", "lustlosigkeit frau", "vaginale trockenheit", "wechseljahre libido"],
    },
}

ESTRUTURA = [
    {"id": "masculino", "nome": "Saúde masculina", "foco": "ereção, desempenho, libido masculina, pomadas e cápsulas de bem-estar",
     "dominio": None, "status": "aguardando domínio e mercado"},
    {"id": "feminino", "nome": "Saúde feminina", "foco": "libido feminina, lubrificantes, saúde íntima e menopausa",
     "dominio": None, "status": "aguardando domínio e mercado"},
]
CONTAS = ["buygoods", "drcash", "clickbank"]


def estrutura() -> dict:
    """Cria (ou mantem) a estrutura dos dois sites, separada de tudo que ja existe no sistema."""
    arq = DATA_DIR / "adulto" / "sites.json"
    atual = read_json(arq, {})
    out = {"sites": [dict(s) for s in ESTRUTURA], "contas": CONTAS,
           "mercado_escolhido": atual.get("mercado_escolhido"), "atualizado": date.today().isoformat()}
    for novo in out["sites"]:  # preserva dominio e status ja preenchidos
        antigo = next((x for x in atual.get("sites") or [] if x.get("id") == novo["id"]), None)
        if antigo:
            novo.update({k: antigo[k] for k in ("dominio", "status") if antigo.get(k)})
    write_json(arq, out)
    return out


def pesquisar(site: str, pais: str) -> dict:
    """Volume e dificuldade dos temas do site no mercado; ordenado por oportunidade (busca alta, dificuldade baixa)."""
    lang = MERCADOS[pais]
    itens = dataforseo.opportunities(SEMENTES[site][lang], pais, lang, top=60)
    total = sum(i["volume"] for i in itens)
    kds = [i["difficulty"] for i in itens if i.get("difficulty") is not None]
    out = {"site": site, "pais": pais, "idioma": lang, "data": date.today().isoformat(),
           "buscas_mes_top60": total,
           "dificuldade_media": round(sum(kds) / len(kds)) if kds else None,
           "oportunidades_facil": sum(1 for i in itens if i["volume"] >= 100 and (i.get("difficulty") or 100) <= 30),
           "top": itens[:30]}
    write_json(DATA_DIR / "adulto" / f"pesquisa-{site}-{pais}.json", out)
    return out


def resumo() -> list[dict]:
    """Linha por site e mercado para comparar: quanto volume, quao dificil e quantas oportunidades faceis."""
    linhas = []
    for site in SEMENTES:
        for pais in MERCADOS:
            p = read_json(DATA_DIR / "adulto" / f"pesquisa-{site}-{pais}.json", {})
            if p:
                linhas.append({k: p.get(k) for k in ("site", "pais", "buscas_mes_top60", "dificuldade_media", "oportunidades_facil", "grandes_pct_top10", "data")})
    write_json(DATA_DIR / "adulto" / "resumo.json", {"linhas": linhas})
    return linhas


# sites grandes de saude/varejo/redes: quando dominam o topo, ranquear um site novo fica muito dificil
GRANDES = {"amazon", "walmart", "webmd", "healthline", "mayoclinic", "drugs.com", "wikipedia", "youtube", "reddit",
           "cvs", "walgreens", "nhs.uk", "netdoctor", "apotheke", "shop-apotheke", "doctolib", "gesundheit.de",
           "medlineplus", "cleveclinic", "everydayhealth", "verywellhealth", "menshealth", "womenshealth", "ro.co",
           "hims.com", "hers.com", "prevention.com", "self.com", "cosmopolitan.com", "mdsaude", "minhavida", "drauzio",
           "tuasaude", "saude.abril", "cnnbrasil", "g1.globo", "uol.com", "mercadolivre", "drogasil", "pague menos",
           "mundodomexico", "farmaciasdesconto", "pastillas", "farmaciasguadalajara", "similares", "benavides"}


def _grande(dominio: str) -> bool:
    d = (dominio or "").lower().replace("www.", "")
    return any(g in d for g in GRANDES)


def verificar_serp(site: str, pais: str, n: int = 8) -> dict:
    """Le o topo do Google para os temas mais buscados: quantos resultados sao de sites grandes.
    Isso mostra a dificuldade de verdade, porque a dificuldade do endpoint veio quase toda em 0."""
    arq = DATA_DIR / "adulto" / f"pesquisa-{site}-{pais}.json"
    p = read_json(arq, {})
    if not p:
        return {}
    lang = MERCADOS[pais]
    leituras = []
    for item in p.get("top", [])[:n]:
        rows = dataforseo._post("serp/google/organic/live/regular", [{
            "keyword": item["keyword"], "location_code": dataforseo.LOCATIONS.get(pais, 2840),
            "language_code": lang, "depth": 10}])
        org = [it for it in (rows[0].get("items") or []) if it.get("type") == "organic"] if rows else []
        doms = [(it.get("domain") or "").replace("www.", "") for it in org[:10]]
        grandes_top10 = sum(1 for d in doms if _grande(d))
        leituras.append({"palavra": item["keyword"], "volume": item["volume"],
                         "grandes_no_top10": grandes_top10, "top3": doms[:3]})
    total = sum(x["grandes_no_top10"] for x in leituras)
    p["serp"] = leituras
    p["grandes_pct_top10"] = round(100 * total / (10 * len(leituras))) if leituras else None
    write_json(arq, p)
    return {"site": site, "pais": pais, "grandes_pct_top10": p["grandes_pct_top10"]}
