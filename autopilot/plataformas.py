"""Situacao de cada plataforma de afiliado: se esta conectada (chave de API nos Secrets do GitHub), quantos produtos
o sistema usa dela, quantos links estao quebrados e quando as ofertas foram coletadas. Salva em data/plataformas.json.

Senhas NAO sao usadas: o sistema so trabalha com chaves de API (podem ser so-leitura e revogadas a qualquer hora).
Plataformas sem API de catalogo para afiliado tem as ofertas coletadas pelo navegador ja logado do dono.
"""
from __future__ import annotations

import os
from typing import Any

import requests

from .config import DATA_DIR, _segredo
from .storage import now, read_json, write_json

PLATAFORMAS: list[dict[str, Any]] = [
    {"id": "digistore24", "nome": "Digistore24", "area": "info", "paises": ["DE", "MX", "US", "FR"],
     "chaves": ["DIGISTORE24_API_KEY"], "api": "vendas, links e checagem da conta (a busca no marketplace não tem API para afiliado)",
     "ofertas": "coletadas pelo seu navegador logado", "como": "Digistore24 › Configurações › Acesso à conta › Chaves de API › Nova chave (permissão: somente leitura)"},
    {"id": "clickbank", "nome": "ClickBank", "area": "info", "paises": ["US"], "chaves": ["CLICKBANK_API_KEY"],
     "api": "vendas e cliques por produto (Analytics); o marketplace não tem API",
     "ofertas": "coletadas pelo seu navegador logado", "como": "ClickBank › Settings › API Management › Create API key (só Analytics, leitura)"},
    {"id": "nutriprofits", "nome": "NutriProfits", "area": "info", "paises": ["DE", "MX", "US", "FR"], "chaves": [],
     "api": "sem API pública", "ofertas": "coletadas pelo seu navegador logado", "como": "nada a cadastrar: os links já funcionam"},
    {"id": "buygoods", "nome": "BuyGoods", "area": "info", "paises": ["US"], "chaves": [],
     "api": "só postback de vendas (sem API de ofertas)", "ofertas": "coletadas pelo seu navegador logado",
     "como": "crie a conta de afiliado; o sistema monta os links com o seu ID"},
    {"id": "smartadv", "nome": "SmartADV", "area": "info", "paises": ["US", "DE", "MX"], "chaves": [],
     "api": "postback por oferta (Everflow); sem API de ofertas", "ofertas": "coletadas pelo seu navegador logado",
     "como": "peça aprovação nas ofertas (Organic/SEO); o sistema usa os links aprovados e o postback com o código do clique",
     "modelo": "CPA por venda (suplementos DTC)"},
    {"id": "maxweb", "nome": "MaxWeb", "area": "info", "paises": ["US"], "chaves": [],
     "api": "só postback de vendas (sem API de ofertas)", "ofertas": "coletadas pelo seu navegador logado",
     "como": "crie a conta e peça aprovação nas ofertas; o sistema usa os links aprovados"},
    {"id": "hotmart", "nome": "Hotmart", "area": "info", "paises": ["MX", "BR"], "chaves": [],
     "api": "a API é para produtores (vendas); o mercado de afiliação não tem API",
     "ofertas": "coletadas pelo seu navegador logado", "como": "afilie-se aos produtos no Mercado da Hotmart"},
    {"id": "drcash", "nome": "Dr.Cash", "area": "info", "paises": ["DE", "MX", "US", "FR"], "chaves": [],
     "api": "catálogo público de ofertas (o sistema busca sozinho toda segunda)",
     "ofertas": "automático (catálogo público por país)", "como": "escolha a oferta, crie o fluxo no painel da Dr.Cash e cole o link no sistema",
     "modelo": "CPA por pedido aprovado (pagamento na entrega / COD); produtos físicos de saúde e beleza"},
    {"id": "terraleads", "nome": "Terra Leads", "area": "info", "paises": ["DE", "MX", "US", "FR"], "chaves": [],
     "api": "API só para enviar pedidos (leads); a vitrine de ofertas fica no painel deles",
     "ofertas": "coletadas pelo seu navegador logado (filtro por país)", "como": "escolha a oferta, crie o fluxo e use o link gerado",
     "modelo": "CPA por pedido aprovado (COD); produtos físicos de saúde, beleza e dieta"},
    {"id": "warriorplus", "nome": "WarriorPlus", "area": "info", "paises": ["US"], "chaves": [],
     "api": "sem API de ofertas para afiliado", "ofertas": "coletadas pelo seu navegador logado",
     "como": "peça aprovação na oferta e use o link de afiliado", "modelo": "infoprodutos (mais marketing digital e software)"},
    {"id": "paykickstart", "nome": "PayKickstart", "area": "info", "paises": ["US"], "chaves": [],
     "api": "é a plataforma de pagamento do vendedor; cada produto tem o próprio programa", "ofertas": "por produto (link do vendedor)",
     "como": "use o link do programa de cada produto", "modelo": "infoprodutos e software"},
    {"id": "adcell", "nome": "ADCELL", "area": "marketplace", "paises": ["DE"], "chaves": [],
     "api": "API de programas e links (depois da conta aprovada)", "ofertas": "programas alemães de saúde, farmácia e suplementos",
     "como": "crie a conta em adcell.de e candidate-se aos programas de saúde", "modelo": "% por venda em lojas alemãs"},
    {"id": "mercadolibre", "nome": "Mercado Libre Afiliados", "area": "marketplace", "paises": ["MX"], "chaves": [],
     "api": "links gerados no painel de afiliados", "ofertas": "qualquer produto do Mercado Libre México",
     "como": "entre em mercadolibre.com.mx/l/afiliados com sua conta e cadastre o site", "modelo": "% por venda (varia por categoria)"},
    {"id": "awin", "nome": "Awin", "area": "marketplace", "paises": ["DE", "US", "FR"], "chaves": ["AWIN_API_TOKEN", "AWIN_PUBLISHER_ID"],
     "api": "programas aprovados e feeds de produtos (escolha automática de produto e link)",
     "ofertas": "automático pela API", "como": "Awin › Toolbox › API Credentials (token) e o número de publisher"},
    {"id": "amazon", "nome": "Amazon Afiliados", "area": "marketplace", "paises": ["DE", "MX", "US", "FR"], "chaves": [],
     "api": "Creators API só depois de 10 vendas em 30 dias", "ofertas": "busca na web com a sua tag",
     "como": "cadastre a tag de cada país em Ajustes › Área e modelos"},
    {"id": "impact", "nome": "Impact", "area": "marketplace", "paises": ["US"], "chaves": ["IMPACT_ACCOUNT_SID", "IMPACT_AUTH_TOKEN"],
     "api": "catálogos de produtos das marcas aprovadas", "ofertas": "automático pela API",
     "como": "Impact › Settings › API (Account SID e Auth Token, só leitura)"},
]


def _chave(nome: str) -> str:
    return os.getenv(nome, "").strip() or _segredo(nome)


def _testar(pid: str) -> tuple[str, str]:
    """(estado, detalhe): conectada | erro | sem_chave | sem_api"""
    p = next(x for x in PLATAFORMAS if x["id"] == pid)
    if not p["chaves"]:
        return "sem_api", p["api"]
    faltam = [k for k in p["chaves"] if not _chave(k)]
    if faltam:
        return "sem_chave", "falta o secret " + ", ".join(faltam)
    try:
        if pid == "digistore24":
            from . import digistore
            info = digistore.call("getUserInfo")
            return "conectada", f"conta {info.get('user_name') or info.get('user_id') or 'ok'}"
        if pid == "clickbank":
            r = requests.get("https://api.clickbank.com/rest/1.3/quickstats/count", timeout=30,
                             headers={"Authorization": _chave("CLICKBANK_API_KEY"), "Accept": "application/json"})
            return ("conectada", "API de análise respondendo") if r.ok else ("erro", f"ClickBank respondeu {r.status_code}")
        if pid == "awin":
            r = requests.get(f"https://api.awin.com/publishers/{_chave('AWIN_PUBLISHER_ID')}/programmes",
                             params={"relationship": "joined"}, timeout=30, headers={"Authorization": "Bearer " + _chave("AWIN_API_TOKEN")})
            if r.ok:
                progs = r.json()
                write_json(DATA_DIR / "ofertas" / "awin_programas.json", {"atualizado": now(), "programas": progs})
                return "conectada", f"{len(progs)} programas aprovados"
            return "erro", f"Awin respondeu {r.status_code}"
        if pid == "impact":
            sid = _chave("IMPACT_ACCOUNT_SID")
            r = requests.get(f"https://api.impact.com/Mediapartners/{sid}/Campaigns", auth=(sid, _chave("IMPACT_AUTH_TOKEN")),
                             headers={"Accept": "application/json"}, timeout=30)
            return ("conectada", f"{len((r.json() or {}).get('Campaigns', []))} marcas") if r.ok else ("erro", f"Impact respondeu {r.status_code}")
    except Exception as e:  # noqa: BLE001
        return "erro", str(e)[:200]
    return "sem_api", ""


def contas() -> set[str]:
    """Plataformas em que o dono ja tem conta (data/minhas_plataformas.json, editado pelo painel ou pelo Claude)."""
    return set((read_json(DATA_DIR / "minhas_plataformas.json", {}) or {}).get("contas") or [])


def run() -> dict[str, Any]:
    from .config import load_blogs
    blogs = load_blogs()
    uso: dict[str, dict] = {}
    for key, b in blogs.items():
        prods = read_json(b.data_dir / "produtos.json", [])
        links = (read_json(b.data_dir / "links.json", {}) or {}).get("links") or []
        hist = read_json(b.data_dir / "history.json", [])
        for p in prods:
            u = uso.setdefault(p.get("network") or "?", {"produtos": 0, "sites": set(), "artigos": 0, "quebrados": 0})
            u["produtos"] += 1
            u["sites"].add(key)
            u["artigos"] += sum(1 for h in hist if h.get("product") == p.get("id") and not h.get("refreshed_post"))
            hl = p.get("hoplink") or ""
            if any(l.get("url") == hl and l.get("problema") and l.get("problema") != "bloqueia robos" for l in links):
                u["quebrados"] += 1
    out = []
    minhas = contas()
    for p in PLATAFORMAS:
        estado, det = _testar(p["id"])
        u = uso.get(p["id"], {})
        of = read_json(DATA_DIR / "ofertas" / (f"{p['id']}_resumo.json" if p["id"] == "drcash" else f"{p['id']}.json"), {}) or {}
        out.append({**{k: p[k] for k in ("id", "nome", "area", "paises", "chaves", "api", "ofertas", "como")}, "modelo": p.get("modelo", ""),
                    "tenho_conta": p["id"] in minhas or estado == "conectada" or u.get("produtos", 0) > 0,
                    "estado": estado, "detalhe": det, "produtos": u.get("produtos", 0), "sites": sorted(u.get("sites", [])),
                    "artigos": u.get("artigos", 0), "links_quebrados": u.get("quebrados", 0),
                    "ofertas_coletadas": len(of.get("ofertas") or []), "ofertas_em": of.get("atualizado")})
    res = {"atualizado": now(), "plataformas": out}
    write_json(DATA_DIR / "plataformas.json", res)
    return res
