"""Guias de compra com produtos do OTTO (Awin): nome, foto, link de afiliado e descricao vem do feed oficial da Awin.

Mesmo modelo de loja/ranking da Amazon (layouts.py), mas:
  - os produtos sao REAIS do feed (data/ofertas/awin_feed_<id>.json, baixado pela acao 'awin');
  - foto = aw_image_url do feed (uso permitido pela Awin); link = aw_deep_link (rastreio Awin);
  - preco so como 'Preis laut OTTO-Feed (Stand dd.mm.)' + aviso de que pode mudar; nada de estrelas de terceiros;
  - textos (resumo, pros, contras) escritos so a partir da descricao do feed; nada inventado nem promessa de cura.
"""
from __future__ import annotations

import copy
import re
from typing import Any

from . import amazon, llm
from .config import DATA_DIR, Blog
from .storage import read_json

ADV_LOJA = {14336: "OTTO", 33889: "Petcube"}
ADV_RUIDO = re.compile(r"filter|refill|replacement|mount|bracket|cable|charger|adapter|ersatz|zubehör", re.I)
LANGS = {
    "de": dict(nome="ALEMAO", preco="Preis laut {loja}-Feed", crit="Qualität, Bedienung, Funktionen, Preis-Leistung", dica="'test', 'kaufen', 'worauf achten', 'für Senioren'"),
    "en": dict(nome="INGLES (US)", preco="Price per {loja} feed", crit="Quality, Ease of use, Features, Value for money", dica="'review', 'best', 'is it worth it', 'for large dogs'"),
}
AVISO_EN = ("Note: These are affiliate links (Awin). If you buy through them, we may earn a commission at no extra cost to you. "
            "Prices and availability can change; the price shown on the store's site at the time of purchase applies.")

AVISO = {
    "de": "Hinweis: Das sind Affiliate-Links (Awin). Kaufst du darüber bei OTTO, erhalten wir eine Provision; für dich ändert sich der Preis nicht. "
          "Preise und Verfügbarkeit können sich ändern; maßgeblich ist die Angabe bei OTTO zum Zeitpunkt des Kaufs.",
}

ESQ = copy.deepcopy(amazon.ESQUEMA)
_it = ESQ["properties"]["produtos"]["items"]
_it["properties"]["idx"] = {"type": "integer"}
_it["required"] = list(_it["required"]) + ["idx"]


def adv_de(produto_id: str) -> tuple[int, str]:
    """'awin33889-cameras' -> (33889, 'cameras'); ids 'otto-*' -> (14336, '')."""
    m = re.match(r"awin(\d+)-(.+)$", produto_id or "")
    return (int(m.group(1)), m.group(2)) if m else (14336, "")


def loja_de(produto_id: str) -> str:
    return ADV_LOJA.get(adv_de(produto_id)[0], "the store")


def candidatos(produto_id: str, adv: int = 14336) -> list[dict]:
    adv, slug = adv_de(produto_id)
    d = read_json(DATA_DIR / "ofertas" / f"awin_feed_{adv}.json", {})
    if slug:  # outro anunciante: itens do feed filtrados pela categoria
        out = []
        for it in d.get("itens") or []:
            nome = str(it.get("product_name") or "")
            cat = str(it.get("merchant_category") or it.get("category_name") or "")
            if slug.lower() in (cat + " " + nome).lower() and not ADV_RUIDO.search(nome) and (it.get("aw_image_url") or it.get("merchant_image_url")):
                out.append(it)
        return out
    return (d.get("por_termo") or {}).get(produto_id) or []


def _preco(it: dict, data: str, lang: str = "de") -> str:
    try:
        v = float(it.get("search_price") or 0)
    except ValueError:
        v = 0
    if not v:
        return ""
    if lang != "de":
        sim = {"USD": "$", "GBP": "£", "EUR": "€"}.get(str(it.get("currency") or "USD").upper(), "$")
        return f"{sim}{v:,.2f} (as of {data})"
    return f"{v:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".") + f" € (Stand {data})"


def escolher_produtos(blog: Blog, keyword: str, produto_id: str, n: int = 5, foco: bool = False) -> dict[str, Any]:
    from datetime import datetime
    cands = candidatos(produto_id)
    if len(cands) < 2:
        print(f"  (OTTO: feed sem produtos para {produto_id}; rode a acao 'awin')", flush=True)
        return {"produtos": []}
    lang = str(blog.language_code)[:2]
    L = LANGS.get(lang, LANGS["en"])
    loja = loja_de(produto_id)
    data = datetime.now().strftime("%d.%m.%Y" if lang == "de" else "%m/%d/%Y")
    lista = "\n".join(f"[{i}] {c['product_name']} | marca: {c.get('brand_name') or '-'} | categoria: {c.get('merchant_category') or c.get('category_name') or '-'} | "
                      f"preco: {c.get('search_price')} {c.get('currency') or ''} | descricao: {(c.get('description') or '')[:450]}"
                      for i, c in enumerate(cands))
    extra = ""
    if foco:
        extra = (f"\nATENCAO: a busca e por UM produto especifico ('{keyword}'). O PRIMEIRO item deve ser exatamente esse produto da lista (selo 'melhor'); "
                 "os demais sao 2 a 3 alternativas proximas.\n")
    prompt = (extra + f"Voce e especialista em SEO e redator de guias de compra em {L['nome']} (blog {blog.url}). A pessoa pesquisa no Google: '{keyword}'.\n"
              f"Escolha {n} produtos da lista abaixo (feed oficial de {loja}) que melhor respondem a essa busca: variados em faixa e tipo, sem acessorios, "
              "sem refis/filtros de reposicao, sem duplicatas da mesma linha. 'idx' = numero entre colchetes.\n"
              f"Para cada um (tudo em {L['nome']}, so com base na descricao do feed; nada inventado, nada de promessa de cura ou de resultado medico):\n"
              "- nome: o nome curto e limpo (marca + modelo), sem textos de marketing do titulo; marca; busca = nome; asin = ''.\n"
              "- selo: exatamente um 'melhor', um 'custo' e um 'premium'; os demais 'nenhum'.\n"
              "- nota: nota da redacao de 1.0 a 5.0 (criterio proprio; nao existe nota do OTTO).\n"
              "- ideal_para, resumo (2 frases), veredito (1 frase), pros (3), contras (2, honestos), dados (3 a 5 especificacoes do feed; mesmas chaves em todos), "
              "criterios (4 notas 0-10 com os mesmos nomes: " + L['crit'] + ").\n"
              "- como_escolhemos: 2 frases explicando os criterios.\n"
              "Termos de busca reais ajudam: use na redacao as palavras que as pessoas digitam (ex. " + L['dica'] + ").\n\n"
              "PRODUTOS DO FEED:\n" + lista)
    dados = llm.structured(prompt, ESQ, model=blog.model, max_tokens=8000, tag="otto-produtos")
    out = []
    for p in dados.get("produtos") or []:
        try:
            c = cands[int(p["idx"])]
        except (KeyError, ValueError, IndexError):
            continue
        p["link"] = c.get("aw_deep_link") or ""
        p["imagem"] = c.get("aw_image_url") or c.get("merchant_image_url") or ""
        p["quadrada"] = True
        pr = _preco(c, data, lang)
        if pr:
            p["dados"] = list(p.get("dados") or []) + [{"k": L["preco"].format(loja=loja), "v": pr}]
        if p["link"] and p["imagem"]:
            out.append(p)
    dados["produtos"] = out
    if out:
        top = sorted(out, key=lambda x: -float(x.get("nota") or 0))[0]
        dados["imagem"] = top["imagem"]
    print(f"  (OTTO: {len(out)} produtos do feed para '{keyword}')", flush=True)
    return dados


def trocar_textos(partes: dict[str, str], lang: str = "de", loja: str = "OTTO") -> dict[str, str]:
    """Troca os textos da Amazon pela loja do feed nos blocos ja montados."""
    aviso = AVISO.get(lang) or (AVISO_EN if lang == "en" else AVISO["de"])
    out = {}
    for k, v in partes.items():
        v = re.sub(r'(<p class="bap-lx-disc">)[^<]*Amazon[^<]*(</p>)', lambda m: m.group(1) + aviso + m.group(2), v)
        v = (v.replace("Preis auf Amazon prüfen", f"Bei {loja} ansehen").replace("Aktuellen Preis auf Amazon ansehen", f"Aktuellen Preis bei {loja} ansehen")
              .replace("Check price on Amazon", f"View at {loja}").replace("See today's price on Amazon", f"See today's price at {loja}"))
        out[k] = v.replace("Amazon", loja)
    return out


def pautas_individuais(blog: Blog, n: int = 20, minimo: int = 30) -> list[str]:
    """Artigos de UM produto do feed ("Modelo Erfahrungen"), so os que o Planejador mostra que alguem busca."""
    import math
    from datetime import datetime
    from . import dataforseo, keywords
    from .storage import write_json
    d = read_json(DATA_DIR / "ofertas" / "awin_feed_14336.json", {}).get("por_termo") or {}
    cand = []
    for pid, itens in d.items():
        vistos = set()
        for it in itens:
            nome = re.split(r"[,(]| - ", str(it.get("product_name") or ""))[0].strip()
            if not (2 <= len(nome.split()) <= 6) or nome.lower() in vistos or re.search(r"ersatz|zubehör|set \d|\dx", nome, re.I):
                continue
            vistos.add(nome.lower())
            cand.append({"produto": pid, "nome": nome, "keywords": [f"{nome} erfahrungen", f"{nome} test"], "nome_busca": nome})
    todas = [k for c in cand for k in c["keywords"] + [c["nome_busca"]]]
    vols = dataforseo.search_volume(todas, blog.country, blog.language_code)
    fila = read_json(blog.data_dir / "queue.json", [])
    ja = {keywords._norm(q.get("keyword", "")) for q in fila}
    pautas = []
    for c in cand:
        k = c["keywords"][0]
        v = max([vols.get(x) or 0 for x in c["keywords"] + [c["nome_busca"]]])  # busca pelo nome do produto tambem conta
        if v >= minimo and keywords._norm(k) not in ja:
            pautas.append((v, k, c))
    pautas.sort(key=lambda x: -x[0])
    agora = datetime.now().isoformat(timespec="seconds")
    novas = [{"keyword": k, "secondary": [], "intent": "commercial", "article_type": "review de produto", "layout": "produto",
              "angle": f"Review independente do produto: {c['nome']}", "why": f"Planejador: {v} buscas/mes", "priority": 100,
              "product_id": c["produto"], "category": "", "volume": v, "difficulty": None, "cpc": None, "origem": "otto-produto", "added_at": agora}
             for v, k, c in pautas[:n]]
    write_json(blog.data_dir / "queue.json", novas + fila)
    return [f"{blog.key}: {len(cand)} produtos do feed avaliados; {len(novas)} artigos individuais na fila"] + [f"  {q['volume']:>5}/mes  {q['keyword']}" for q in novas]
