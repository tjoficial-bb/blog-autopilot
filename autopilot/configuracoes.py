"""Conferencia das configuracoes do sistema: quais chaves estao nos Secrets do GitHub (so os NOMES, nunca os valores),
quais faltam, para que serve cada uma e onde conseguir. Tambem testa as que da para testar. Salva data/configuracoes.json."""
from __future__ import annotations

import json
import os
from typing import Any

import requests

from .config import DATA_DIR
from .storage import now, write_json

ITENS: list[dict[str, Any]] = [
    {"nome": "ANTHROPIC_API_KEY", "grupo": "Essencial", "para": "escrever e melhorar os artigos (Claude)", "onde": "console.anthropic.com › API Keys"},
    {"nome": "GSC_SERVICE_ACCOUNT_JSON", "grupo": "Essencial", "para": "Search Console, Google Analytics e indexação", "onde": "Google Cloud › conta de serviço › chave JSON"},
    {"nome": "DATAFORSEO_LOGIN", "grupo": "Pesquisa", "para": "volume de busca, concorrentes, posições", "onde": "app.dataforseo.com › API Access"},
    {"nome": "DATAFORSEO_PASSWORD", "grupo": "Pesquisa", "para": "par do login do DataForSEO", "onde": "app.dataforseo.com › API Access"},
    {"nome": "NEURONWRITER_API_KEY", "grupo": "Pesquisa", "para": "nota de SEO dos artigos", "onde": "NeuronWriter › Profile › API"},
    {"nome": "BING_API_KEY", "grupo": "Pesquisa", "para": "dados do Bing e envio de URLs", "onde": "Bing Webmaster › Settings › API Access"},
    {"nome": "PAGESPEED_API_KEY", "grupo": "Pesquisa", "para": "velocidade dos sites no celular (sem limite baixo)", "onde": "Google Cloud › APIs › PageSpeed Insights API › Credenciais"},
    {"nome": "PEXELS_API_KEY", "grupo": "Imagens", "para": "fotos dos artigos", "onde": "pexels.com/api"},
    {"nome": "PIXABAY_API_KEY", "grupo": "Imagens", "para": "fotos dos artigos (reserva)", "onde": "pixabay.com/api/docs"},
    {"nome": "DIGISTORE24_API_KEY", "grupo": "Afiliados", "para": "conta e links do Digistore24", "onde": "Digistore24 › Configurações › Acesso à conta › Chaves de API"},
    {"nome": "CLICKBANK_API_KEY", "grupo": "Afiliados", "para": "vendas e cliques por produto do ClickBank", "onde": "ClickBank › Settings › API Management"},
    {"nome": "AWIN_API_TOKEN", "grupo": "Afiliados", "para": "programas aprovados, produtos e links da Awin", "onde": "Awin › menu do usuário (canto superior direito) › API Credentials"},
    {"nome": "AWIN_PUBLISHER_ID", "grupo": "Afiliados", "para": "número da sua conta de publisher na Awin", "onde": "Awin › número que aparece ao lado do nome da conta (e no endereço da página)"},
    {"nome": "ANTHROPIC_ADMIN_KEY", "grupo": "Opcional", "para": "relatório oficial de gasto do Claude", "onde": "console.anthropic.com › Admin keys"},
    {"nome": "COPYSCAPE_USER", "grupo": "Opcional", "para": "checagem de plágio", "onde": "copyscape.com › Premium API"},
]


def _todos() -> dict[str, str]:
    try:
        return json.loads(os.getenv("ALL_SECRETS") or "{}") or {}
    except Exception:  # noqa: BLE001
        return {}


def run() -> dict[str, Any]:
    seg = _todos()
    nomes = set(seg) | {k for k in os.environ if k.isupper()}
    out = []
    for it in ITENS:
        tem = bool(seg.get(it["nome"]) or os.getenv(it["nome"], "").strip() if it["nome"] != "GSC_SERVICE_ACCOUNT_JSON" else seg.get(it["nome"]))
        teste = None
        if tem and it["nome"] == "PAGESPEED_API_KEY":
            r = requests.get("https://www.googleapis.com/pagespeedonline/v5/runPagespeed", timeout=120,
                             params={"url": "https://example.com", "strategy": "mobile", "category": "performance", "key": seg.get(it["nome"]) or os.getenv(it["nome"])})
            teste = "funcionando" if r.ok else f"erro {r.status_code}: {(r.json().get('error') or {}).get('message', '')[:150] if r.headers.get('content-type', '').startswith('application/json') else ''}"
        out.append({**it, "configurado": tem, "teste": teste})
    esperados = {i["nome"] for i in ITENS}
    # nomes parecidos (ex.: PAGESPEED, PAGE_SPEED_KEY) que talvez sejam a mesma chave com outro nome
    parecidos = []
    for n in sorted(seg):
        if n in esperados or n.startswith(("WP_PASS", "GITHUB_")) or n in ("BRASMED_DE", "BRASMED_FR", "BRASMED_MX", "MYWEBSITEOFFICIAL_US"):
            continue
        base = n.replace("_", "")
        for e in esperados:
            eb = e.replace("_", "")
            if e not in seg and (base[:6] == eb[:6] or eb[:-6] in base):
                parecidos.append({"tem": n, "esperado": e})
    sites = sorted(n for n in seg if n.startswith("WP_PASS") or n in ("BRASMED_DE", "BRASMED_FR", "BRASMED_MX", "MYWEBSITEOFFICIAL_US"))
    outros = sorted(n for n in seg if n not in esperados and n not in sites and n != "github_token")
    res = {"atualizado": now(), "itens": out, "nomes_parecidos": parecidos, "senhas_wordpress": sites, "outros": outros}
    write_json(DATA_DIR / "configuracoes.json", res)
    return res
