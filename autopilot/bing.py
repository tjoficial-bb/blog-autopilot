"""Bing Webmaster Tools: cliques, impressoes, posicoes, rastreamento e envio de URLs.

O Bing alimenta o ChatGPT Search e o Copilot, por isso vale acompanhar.
Configuracao: secret BING_API_KEY (Bing Webmaster > Configuracoes > Acesso a API > Chave de API).
"""
from __future__ import annotations

import re
from datetime import datetime, timezone
from typing import Any
from urllib.parse import urlparse

import requests

from .config import Blog, env
from .storage import now, registrar, write_json

API = "https://ssl.bing.com/webmaster/api.svc/json"


def enabled() -> bool:
    return bool(env("BING_API_KEY", False))


def _get(method: str, **params) -> Any:
    r = requests.get(f"{API}/{method}", params={**params, "apikey": env("BING_API_KEY")}, timeout=60)
    if not r.ok:
        raise RuntimeError(f"Bing {method}: HTTP {r.status_code} {r.text[:300]}")
    return r.json().get("d")


def _post(method: str, body: dict) -> Any:
    r = requests.post(f"{API}/{method}", params={"apikey": env("BING_API_KEY")}, json=body, timeout=60)
    if not r.ok:
        raise RuntimeError(f"Bing {method}: HTTP {r.status_code} {r.text[:300]}")
    return r.json().get("d")


def _date(v: Any) -> str:
    m = re.search(r"(\d{10,13})", str(v or ""))
    if not m:
        return str(v or "")[:10]
    ts = int(m.group(1)) / (1000 if len(m.group(1)) == 13 else 1)
    return datetime.fromtimestamp(ts, tz=timezone.utc).strftime("%Y-%m-%d")


def site_url(blog: Blog) -> str:
    """O endereco exatamente como o site esta cadastrado no Bing."""
    host = urlparse(blog.url).netloc.replace("www.", "")
    for s in _get("GetUserSites") or []:
        u = s.get("Url") or ""
        if urlparse(u).netloc.replace("www.", "") == host:
            return u
    raise RuntimeError(f"{host} nao esta no Bing Webmaster desta chave (importe do Search Console)")


def run(blog: Blog) -> dict:
    site = site_url(blog)
    out: dict[str, Any] = {"atualizado": now(), "site": site}
    trafego = _get("GetRankAndTrafficStats", siteUrl=site) or []
    serie = sorted(({"data": _date(x.get("Date")), "cliques": x.get("Clicks", 0), "impressoes": x.get("Impressions", 0)}
                    for x in trafego), key=lambda x: x["data"])[-90:]
    out["serie"] = serie
    ult = serie[-28:]
    out["totais"] = {"cliques": sum(x["cliques"] for x in ult), "impressoes": sum(x["impressoes"] for x in ult),
                     "periodo": "ultimos 28 dias com dados"}
    q_raw = _get("GetQueryStats", siteUrl=site) or []
    _aq: dict[str, dict] = {}
    for x in q_raw:  # soma as semanas de cada busca
        a = _aq.setdefault(x.get("Query"), {"Query": x.get("Query"), "Clicks": 0, "Impressions": 0, "_pp": 0.0})
        a["Clicks"] += x.get("Clicks", 0)
        a["Impressions"] += x.get("Impressions", 0)
        a["_pp"] += (x.get("AvgImpressionPosition") or 0) * x.get("Impressions", 0)
    q = [{**a, "AvgImpressionPosition": (a["_pp"] / a["Impressions"]) if a["Impressions"] else None} for a in _aq.values()]
    out["palavras"] = sorted(({"keyword": x.get("Query"), "cliques": x.get("Clicks", 0), "impressoes": x.get("Impressions", 0),
                               "posicao": round(x.get("AvgImpressionPosition") or 0, 1) or None,
                               "ctr": round(100 * x.get("Clicks", 0) / x["Impressions"], 2) if x.get("Impressions") else 0}
                              for x in q), key=lambda x: -x["impressoes"])[:300]
    # dia a dia (o Bing manda por semana) para o relatorio filtrar por periodo
    out["palavras_dia"] = [{"data": _date(x.get("Date")), "keyword": x.get("Query"), "cliques": x.get("Clicks", 0),
                            "impressoes": x.get("Impressions", 0), "posicao": x.get("AvgImpressionPosition")} for x in q_raw][:4000]
    p = _get("GetPageStats", siteUrl=site) or []
    out["paginas_dia"] = [{"data": _date(x.get("Date")), "url": x.get("Query"), "cliques": x.get("Clicks", 0),
                           "impressoes": x.get("Impressions", 0), "posicao": x.get("AvgImpressionPosition")} for x in p][:4000]
    # a lista de paginas juntava a mesma pagina varias vezes (uma por semana): soma por endereco
    _ag: dict[str, dict] = {}
    for x in p:
        a = _ag.setdefault(x.get("Query"), {"url": x.get("Query"), "cliques": 0, "impressoes": 0, "_pp": 0.0})
        a["cliques"] += x.get("Clicks", 0)
        a["impressoes"] += x.get("Impressions", 0)
        a["_pp"] += (x.get("AvgImpressionPosition") or 0) * x.get("Impressions", 0)
    p = [{"Query": a["url"], "Clicks": a["cliques"], "Impressions": a["impressoes"],
          "AvgImpressionPosition": (a["_pp"] / a["impressoes"]) if a["impressoes"] else None} for a in _ag.values()]
    out["paginas"] = sorted(({"url": x.get("Query"), "cliques": x.get("Clicks", 0), "impressoes": x.get("Impressions", 0),
                              "posicao": round(x.get("AvgImpressionPosition") or 0, 1) or None} for x in p),
                            key=lambda x: -x["impressoes"])[:200]
    try:
        crawl = _get("GetCrawlStats", siteUrl=site) or []
        c = sorted(crawl, key=lambda x: _date(x.get("Date")))[-1] if crawl else {}
        out["rastreamento"] = {"data": _date(c.get("Date")), "paginas_no_indice": c.get("InIndex"),
                               "rastreadas": c.get("CrawledPages"), "erros": c.get("CrawlErrors"),
                               "bloqueadas_robots": c.get("BlockedByRobotsTxt"), "links_recebidos": c.get("InLinks")}
    except Exception as e:  # noqa: BLE001
        out["rastreamento"] = {"erro": str(e)[:150]}
    try:
        out["cota_envio"] = _get("GetUrlSubmissionQuota", siteUrl=site)
    except Exception:  # noqa: BLE001
        pass
    write_json(blog.data_dir / "bing.json", out)
    return out


def enviar_urls(blog: Blog, urls: list[str]) -> str:
    site = site_url(blog)
    quota = (_get("GetUrlSubmissionQuota", siteUrl=site) or {}).get("DailyQuota") or 10
    lote = urls[: int(quota)]
    if lote:
        _post("SubmitUrlBatch", {"siteUrl": site, "urlList": lote})
    registrar(blog.data_dir, "indexacao pedida", f"{len(lote)} enderecos enviados ao Bing", blog.url, lote[:20])
    return f"Bing: {len(lote)} enderecos enviados (cota do dia: {quota})"
