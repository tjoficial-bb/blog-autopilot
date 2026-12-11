"""Palavras dos concorrentes que o blog ainda nao cobre (DataForSEO Labs).

1. Descobre os concorrentes reais: quem divide as mesmas buscas com o blog (competitors_domain) e quem aparece
   no top 10 das palavras principais dos artigos.
2. Puxa as palavras em que cada concorrente esta no top 20 (ranked_keywords).
3. Tira as que o blog ja tem (Search Console, DataForSEO, artigos, fila) e as que nao combinam com o nicho (Haiku).
4. Ordena por oportunidade: buscas altas, dificuldade baixa, varios concorrentes ranqueando.

Saida: data/<blog>/concorrencia.json. Custo aproximado: US$ 0,15 a 0,30 por blog por rodada.
"""
from __future__ import annotations

import math
import re
import unicodedata
from collections import Counter
from datetime import datetime
from urllib.parse import urlparse

from . import dataforseo, llm
from .config import Blog
from .storage import log, read_json, registrar, write_json

# sites gigantes/genericos: nao servem de modelo para um blog pequeno
GIGANTES = {
    "wikipedia.org", "youtube.com", "amazon.com", "amazon.de", "amazon.com.mx", "amazon.fr", "facebook.com",
    "instagram.com", "pinterest.com", "reddit.com", "tiktok.com", "x.com", "twitter.com", "linkedin.com",
    "quora.com", "ebay.de", "ebay.com", "mercadolibre.com.mx", "google.com", "apple.com", "microsoft.com",
    "nih.gov", "ncbi.nlm.nih.gov", "who.int", "mayoclinic.org", "webmd.com", "healthline.com", "clevelandclinic.org",
    "medlineplus.gov", "cdc.gov", "nhs.uk", "gutefrage.net", "spiegel.de", "bild.de", "focus.de", "welt.de",
    "walmart.com", "target.com", "costco.com", "dictionary.cambridge.org", "cambridge.org", "merriam-webster.com",
    "dictionary.com", "definitions.net", "wordtype.org", "english-web.com", "collinsdictionary.com", "thefreedictionary.com",
    "vocabulary.com", "wiktionary.org", "duden.de", "rae.es", "wordreference.com", "linguee.com", "britannica.com",
    "etsy.com", "aliexpress.com", "temu.com", "otto.de", "dm.de", "rossmann.de", "shop-apotheke.com",
}


def _norm(k: str) -> str:
    k = unicodedata.normalize("NFKD", str(k).lower())
    k = "".join(c for c in k if not unicodedata.combining(c))
    return " ".join(re.sub(r"[^\w\s]", " ", k).split())


def _tokens(k: str) -> frozenset:
    return frozenset(t for t in _norm(k).split() if len(t) > 2)


def _dom(u: str) -> str:
    d = (urlparse(u).netloc if "://" in str(u) else str(u)).lower()
    return d[4:] if d.startswith("www.") else d


def _gigante(d: str) -> bool:
    lojas = ("ubuy.", "desertcart", "amazon.", "ebay.", "walmart.", "aliexpress", "mercadolibre", "mercadolivre")
    return (any(d == g or d.endswith("." + g) for g in GIGANTES) or d.endswith(".gov") or d.endswith(".edu")
            or any(x in d for x in lojas))


def _loc(blog: Blog) -> dict:
    return {"location_code": dataforseo.LOCATIONS.get(blog.country.upper(), 2840), "language_code": blog.language_code}


_DF = {"ok": None}


def _df_ok() -> bool:
    """DataForSEO responde (tem saldo)? Testa uma vez por execucao."""
    if _DF["ok"] is None:
        try:
            import requests
            from .config import env
            r = requests.get("https://api.dataforseo.com/v3/appendix/user_data", timeout=30,
                             auth=(env("DATAFORSEO_LOGIN"), env("DATAFORSEO_PASSWORD")))
            _DF["ok"] = float(r.json()["tasks"][0]["result"][0]["money"]["balance"]) > 0.5
        except Exception:  # noqa: BLE001
            _DF["ok"] = False
    return _DF["ok"]


def ranked(target: str, blog: Blog, limit: int = 300, max_pos: int = 20, min_vol: int = 30) -> list[dict]:
    """Palavras em que um dominio (ou pagina) esta no top `max_pos` do Google.
    Sem DataForSEO (sem saldo/chave): usa as buscas que o Keyword Planner do Google liga ao site do concorrente."""
    from . import google_ads
    if google_ads.enabled() and not (dataforseo.enabled() and _df_ok()):
        return google_ads.ideias_do_site(_dom(target), blog.country, blog.language_code, limit)
    rows = dataforseo._post("dataforseo_labs/google/ranked_keywords/live", [{
        "target": target, **_loc(blog), "limit": limit,
        "filters": [["ranked_serp_element.serp_item.rank_group", "<=", max_pos], "and",
                    ["keyword_data.keyword_info.search_volume", ">=", min_vol]],
        "order_by": ["keyword_data.keyword_info.search_volume,desc"]}])
    out = []
    for it in (rows[0].get("items") or []) if rows else []:
        kd = it.get("keyword_data") or {}
        info, props = kd.get("keyword_info") or {}, kd.get("keyword_properties") or {}
        se = (it.get("ranked_serp_element") or {}).get("serp_item") or {}
        out.append({"keyword": kd.get("keyword"), "volume": info.get("search_volume") or 0, "cpc": info.get("cpc"),
                    "kd": props.get("keyword_difficulty"),
                    "intencao": ((kd.get("search_intent_info") or {}).get("main_intent")),
                    "posicao": se.get("rank_group"), "url": se.get("url"), "etv": round(se.get("etv") or 0, 1)})
    return [o for o in out if o["keyword"]]


def descobrir_concorrentes(blog: Blog, seo: dict, n: int = 5) -> list[dict]:
    meu = _dom(blog.url)
    pontos: Counter = Counter()
    info: dict[str, dict] = {}
    # a) quem divide buscas com o blog (precisa o blog ja ter algumas posicoes)
    try:
        rows = dataforseo._post("dataforseo_labs/google/competitors_domain/live", [{
            "target": meu, **_loc(blog), "limit": 30, "exclude_top_domains": True}])
        for it in (rows[0].get("items") or []) if rows else []:
            d = _dom(it.get("domain") or "")
            if d and d != meu and not _gigante(d):
                pontos[d] += 1 + min(it.get("intersections") or 0, 20) / 10
                info.setdefault(d, {})["em_comum"] = it.get("intersections")
    except Exception as e:  # noqa: BLE001
        log(blog.data_dir, f"concorrencia competitors_domain: {e}")
    # b) quem aparece no top 10 das palavras principais (e das oportunidades ja analisadas)
    kws = sorted((v for v in (seo.get("kw_principal") or {}).values() if v and v.get("kw")),
                 key=lambda v: -(v.get("vol") or 0))
    vistos = set()
    for v in kws:
        if len(vistos) >= 8:
            break
        if v["kw"] in vistos:
            continue
        vistos.add(v["kw"])
        try:
            rows = dataforseo._post("serp/google/organic/live/regular", [{"keyword": v["kw"], **_loc(blog), "depth": 10}])
            for it in (rows[0].get("items") or []) if rows else []:
                if it.get("type") != "organic":
                    continue
                d = _dom(it.get("domain") or "")
                if d.startswith("google."):
                    m = re.match(r"https?://([^/\s›]+)", it.get("breadcrumb") or "")
                    d = _dom(m.group(1)) if m else ""
                if d and d != meu and not _gigante(d):
                    pontos[d] += 3  # aparece no top 10 dos temas do blog: concorrente de verdade
        except Exception as e:  # noqa: BLE001
            log(blog.data_dir, f"concorrencia serp '{v['kw']}': {e}")
    for op in seo.get("oportunidades") or []:
        for c in op.get("concorrentes") or []:
            d = _dom(c.get("dominio") or "")
            if d and d != meu and not _gigante(d):
                pontos[d] += 1
    if len(pontos) < 2:  # sem DataForSEO: usa os concorrentes ja conhecidos (rodada anterior e lista do blog)
        for c in (read_json(blog.data_dir / "concorrencia.json", {}) or {}).get("concorrentes") or []:
            if c.get("dominio") and c["dominio"] != meu:
                pontos[c["dominio"]] += 1
        for d in blog.get("concorrentes") or []:
            pontos[_dom(d)] += 5
    return [{"dominio": d, "pontos": p, **info.get(d, {})} for d, p in pontos.most_common(n)]


def descobrir_concorrentes_google(blog: Blog, seo: dict, n: int = 5) -> list[dict]:
    """Sem DataForSEO: concorrentes ja vistos nas oportunidades, na rodada anterior ou na lista do blog."""
    meu = _dom(blog.url)
    pontos: Counter = Counter()
    for op in seo.get("oportunidades") or []:
        for c in op.get("concorrentes") or []:
            d = _dom(c.get("dominio") or "")
            if d and d != meu and not _gigante(d):
                pontos[d] += 1
    for c in (read_json(blog.data_dir / "concorrencia.json", {}) or {}).get("concorrentes") or []:
        if c.get("dominio") and c["dominio"] != meu:
            pontos[c["dominio"]] += 2
    for d in blog.get("concorrentes") or []:
        pontos[_dom(d)] += 5
    return [{"dominio": d, "pontos": p} for d, p in pontos.most_common(n)]


def _ja_tenho(blog: Blog, seo: dict) -> tuple[set, set]:
    kws = set()
    for p in seo.get("palavras") or []:
        kws.add(p.get("keyword"))
    for p in seo.get("ranking_dataforseo") or []:
        kws.add(p.get("keyword"))
    for v in (seo.get("kw_principal") or {}).values():
        kws.add((v or {}).get("kw"))
    for h in read_json(blog.data_dir / "history.json", []):
        kws.add(h.get("keyword"))
    for q in read_json(blog.data_dir / "queue.json", []):
        kws.add(q.get("keyword"))
    kws = {_norm(k) for k in kws if k}
    return kws, {_tokens(k) for k in kws}


FILTRO = {"type": "object", "properties": {"manter": {"type": "array", "items": {"type": "integer"}}},
          "required": ["manter"], "additionalProperties": False}


def _temas_txt(blog: Blog) -> str:
    try:
        from .temas import texto_para_filtro
        return texto_para_filtro(blog)
    except Exception:  # noqa: BLE001
        return ""


def _filtrar_nicho(blog: Blog, cands: list[dict], seo: dict) -> list[dict]:
    """Haiku tira palavras de marca, navegacao, fora do nicho ou que um blog de saude nao deve atacar."""
    if not cands:
        return cands
    temas = [(v or {}).get("kw") for v in (seo.get("kw_principal") or {}).values()][:40]
    prods = [p.get("name") for p in read_json(blog.data_dir / "produtos.json", [])][:20]
    lista = "\n".join(f"{i}. {c['keyword']}" for i, c in enumerate(cands))
    try:
        r = llm.structured(
            f"Blog de saude em {blog.language_code} ({blog.url}). Temas atuais: {', '.join(t for t in temas if t)}.\n"
            f"Produtos de afiliado: {', '.join(p for p in prods if p)}.\n"
            f"{_temas_txt(blog)}\n\n"
            "Palavras-chave em que concorrentes ranqueiam. Devolva em 'manter' os numeros das que dariam um bom ARTIGO "
            "informativo ou comparativo NESTE blog (mesmo nicho ou um dos temas vizinhos aceitos; nunca um tema proibido). Tire: nomes de marcas/lojas/"
            "sites, buscas de navegacao (login, telefone, endereco), medicamentos com receita para compra, temas sem "
            "relacao com o blog, e palavras repetidas com sentido igual (fique com a de mais busca).\n\n" + lista,
            FILTRO, max_tokens=12000, tag="concorrencia-filtro")
        ok = {i for i in r.get("manter", []) if 0 <= i < len(cands)}
        return [c for i, c in enumerate(cands) if i in ok]
    except Exception as e:  # noqa: BLE001
        log(blog.data_dir, f"concorrencia filtro: {e}")
        return cands


def _produto(blog: Blog, kw: str) -> str | None:
    n = _norm(kw)
    melhor, pts = None, 0
    for p in read_json(blog.data_dir / "produtos.json", []):
        for t in p.get("topics") or []:
            tt = _norm(t)
            if tt and (tt in n or n in tt) and len(tt) > pts:
                melhor, pts = p.get("id"), len(tt)
    return melhor


def run(blog: Blog, n_concorrentes: int = 5) -> dict:
    from . import google_ads
    if not dataforseo.enabled() and not google_ads.enabled():
        raise RuntimeError("Nem DataForSEO nem Google Ads configurados")
    seo = read_json(blog.data_dir / "seo.json", {})
    concs = descobrir_concorrentes(blog, seo, n_concorrentes) if dataforseo.enabled() and _df_ok() else descobrir_concorrentes_google(blog, seo, n_concorrentes)
    if not concs:
        raise RuntimeError("Sem concorrentes conhecidos: sem saldo no DataForSEO o Google nao descobre concorrentes. "
                           "Coloque 'concorrentes: [site1.com, site2.com]' no blog (config/blogs.yaml) ou recarregue o DataForSEO.")
    tenho, tenho_tok = _ja_tenho(blog, seo)
    gap: dict[str, dict] = {}
    for c in concs:
        try:
            itens = ranked(c["dominio"], blog)
        except Exception as e:  # noqa: BLE001
            log(blog.data_dir, f"concorrencia ranked {c['dominio']}: {e}")
            c["erro"] = str(e)[:150]
            continue
        c["palavras_top20"] = len(itens)
        c["trafego_estimado"] = round(sum(i["etv"] for i in itens))
        for it in itens:
            n = _norm(it["keyword"])
            if n in tenho or _tokens(it["keyword"]) in tenho_tok:
                continue
            g = gap.setdefault(n, {**it, "concorrentes": []})
            g["concorrentes"].append({"dominio": c["dominio"], "posicao": it["posicao"], "url": it["url"]})
    cands = sorted(gap.values(), key=lambda g: -g["volume"])[:300]
    cands = _filtrar_nicho(blog, cands, seo)
    for g in cands:
        kd = g["kd"] if g["kd"] is not None else 40
        g["score"] = round(math.log10(max(g["volume"], 10)) * ((100 - min(kd, 100)) / 100) ** 2
                           * (1 + 0.3 * (len(g["concorrentes"]) - 1)), 3)
        g["produto"] = _produto(blog, g["keyword"])
        g["melhor_posicao"] = min(x["posicao"] or 99 for x in g["concorrentes"])
        for k in ("posicao", "url", "etv"):
            g.pop(k, None)
    cands.sort(key=lambda g: -g["score"])
    out = {"atualizado": datetime.now().isoformat(timespec="seconds"), "concorrentes": concs, "lacunas": cands[:200]}
    write_json(blog.data_dir / "concorrencia.json", out)
    registrar(blog.data_dir, "palavras dos concorrentes",
              f"{len(cands)} palavras que {len(concs)} concorrentes tem e o blog nao", blog.url,
              [f"{c['dominio']}: {c.get('palavras_top20', 0)} palavras no top 20" for c in concs] +
              [f"{g['keyword']} ({g['volume']} buscas, dificuldade {g['kd']})" for g in cands[:10]])
    return out
