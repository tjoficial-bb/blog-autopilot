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
        "pt": ["saude masculina", "ereção", "disfunção erétil", "ejaculação precoce", "libido masculina", "testosterona natural"],
        "en": ["men's health", "erectile dysfunction", "premature ejaculation", "male libido", "natural testosterone"],
        "es": ["salud masculina", "disfunción eréctil", "eyaculación precoz", "libido masculina", "testosterona natural"],
        "de": ["männergesundheit", "erektile dysfunktion", "vorzeitige ejakulation", "libido mann", "natürliches testosteron"],
    },
    "feminino": {
        "pt": ["saude intima feminina", "lubrificante intimo", "ressecamento vaginal", "libido feminina", "menopausa libido"],
        "en": ["women's intimate health", "vaginal dryness", "personal lubricant", "female libido", "menopause libido"],
        "es": ["salud intima femenina", "sequedad vaginal", "lubricante intimo", "libido femenina", "menopausia libido"],
        "de": ["intimgesundheit frau", "vaginale trockenheit", "gleitgel", "libido frau", "wechseljahre libido"],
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
                linhas.append({k: p.get(k) for k in ("site", "pais", "buscas_mes_top60", "dificuldade_media", "oportunidades_facil", "data")})
    write_json(DATA_DIR / "adulto" / "resumo.json", {"linhas": linhas})
    return linhas
