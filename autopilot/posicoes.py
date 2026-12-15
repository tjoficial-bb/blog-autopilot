"""Posicao de cada artigo no Google (DataForSEO), todo dia, para os artigos que o Search Console ainda nao mostra.
Cada leitura confere a palavra principal do artigo no topo 30 do pais do site (ou da cidade, nos sites de aluguel).
Guarda o historico em data/<site>/posicoes.json: {url: {kw, pos, data, hist:[[data,pos],...]}}. pos = None -> fora do top 30."""
from __future__ import annotations

from datetime import date, timedelta
from urllib.parse import urlparse

from . import dataforseo
from .storage import read_json, write_json


def _n(u: str) -> str:
    return (u or "").split("#")[0].split("?")[0].rstrip("/").lower()


def _loc(blog) -> dict:
    from .pipeline import preferencias
    lead = (preferencias(blog).get("lead") or {})
    if lead.get("cidade"):
        from .aluguel import _local
        return _local(lead["cidade"], (lead.get("uf") or "").upper())
    return {"location_code": dataforseo.LOCATIONS.get(str(blog.get("country", "US")).upper(), 2840),
            "language_code": blog.language_code}


INTERVALO_DIAS = 4  # cada artigo e conferido a cada 4 dias (custa pouco; todo dia gastaria 4x mais)


def _do_gsc(blog, alvos, est, hoje) -> int:
    """Posicao media vinda do Search Console (gratis): linha da palavra principal do artigo, ou a de mais impressoes."""
    seo = read_json(blog.data_dir / "seo.json", {})
    if seo.get("fonte") != "search_console":
        return 0
    por_url = {}
    for w in seo.get("palavras") or []:
        por_url.setdefault(_n(w.get("url")), []).append(w)
    n = 0
    for u, a in alvos.items():
        rows = por_url.get(u)
        if not rows:
            continue
        kw = (a.get("kw") or "").lower()
        r = next((x for x in rows if (x.get("keyword") or "").lower() == kw), None) or max(rows, key=lambda x: x.get("impressoes") or 0)
        pos = round(r["posicao"]) if r.get("posicao") else None
        ant = est.get(u) or {}
        if ant.get("data") == hoje and ant.get("fonte") != "search_console":
            continue
        est[u] = {"kw": r.get("keyword") or a.get("kw"), "pos": pos if pos and pos <= 30 else None, "pos_gsc": r.get("posicao"),
                  "outra_pagina": None, "data": hoje, "fonte": "search_console",
                  "hist": (ant.get("hist") or [])[-60:] + [[hoje, pos]]}
        n += 1
    return n


def rodar(blog, max_por_dia: int = 15) -> list[str]:
    r = _rodar(blog, max_por_dia)
    try:
        from . import quedas
        r = list(r) + quedas.analisar(blog)
    except Exception as e:  # noqa: BLE001
        r = list(r) + [f"quedas: {str(e)[:100]}"]
    return r


def _rodar(blog, max_por_dia: int = 15) -> list[str]:
    arq = blog.data_dir / "posicoes.json"
    est = read_json(arq, {})
    hist = read_json(blog.data_dir / "history.json", [])
    seo = read_json(blog.data_dir / "seo.json", {})
    kwp = {_n(u): v.get("kw") for u, v in (seo.get("kw_principal") or {}).items()}
    alvos = {}
    for h in hist:
        u = _n(h.get("url") or "")
        if u and not h.get("refreshed_post") and (h.get("keyword") or kwp.get(u)):
            alvos[u] = {"url": h["url"], "kw": h.get("keyword") or kwp.get(u)}
    for u, kw in kwp.items():
        if kw and u not in alvos:
            alvos[u] = {"url": u, "kw": kw}
    hoje = date.today().isoformat()
    ng = _do_gsc(blog, alvos, est, hoje)
    if ng:
        write_json(arq, est)
    if not dataforseo.enabled():
        return [f"posicoes: {ng} lidas do Search Console"]
    limite = (date.today() - timedelta(days=INTERVALO_DIAS - 1)).isoformat()
    fila = sorted((a for u, a in alvos.items() if ((est.get(u) or {}).get("data") or "") < limite and (est.get(u) or {}).get("fonte") != "search_console"),
                  key=lambda a: (est.get(_n(a["url"])) or {}).get("data") or "")[:max_por_dia]
    meu = urlparse(blog.url).netloc.lower().replace("www.", "")
    loc, feitas = _loc(blog), 0
    for a in fila:
        try:
            rows = dataforseo._post("serp/google/organic/live/regular", [{"keyword": a["kw"], **loc, "depth": 30}])
            org = [x for x in (rows[0].get("items") or []) if x.get("type") == "organic"] if rows else []
            pos = next((x.get("rank_group") for x in org if dataforseo.dominio_real(x).endswith(meu)
                        and _n(x.get("url") or "").split("?")[0] == _n(a["url"])), None)
            if pos is None:  # outra pagina do mesmo site aparece (canibalizacao): guarda a posicao dela como aviso
                outra = next((x.get("rank_group") for x in org if dataforseo.dominio_real(x).endswith(meu)), None)
            else:
                outra = None
            u = _n(a["url"])
            ant = est.get(u) or {}
            h = (ant.get("hist") or [])[-60:] + [[hoje, pos]]
            est[u] = {"kw": a["kw"], "pos": pos, "outra_pagina": outra, "data": hoje, "hist": h}
            feitas += 1
        except Exception as e:  # noqa: BLE001
            if feitas:
                write_json(arq, est)  # guarda o que ja foi lido
            return [f"posicoes: {ng} do Search Console, {feitas} do DataForSEO; parou: {str(e)[:100]}"]
    write_json(arq, est)
    return [f"posicoes: {ng} do Search Console + {feitas} conferidos no Google"]
