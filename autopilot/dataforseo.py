"""DataForSEO: volume de buscas (dados do Google Ads / Planejador) e dificuldade.

Configuracao: secrets DATAFORSEO_LOGIN (e-mail da conta) e DATAFORSEO_PASSWORD
(a "API password" do painel, nao a senha de login).
Custo aproximado: ideias/volume ~US$ 0,075-0,09 por consulta; dificuldade ~US$ 0,01 + 0,0001/palavra.
"""
from __future__ import annotations

import math
from typing import Any

import requests

from .config import env

API = "https://api.dataforseo.com/v3"

LOCATIONS = {"DE": 2276, "FR": 2250, "MX": 2484, "US": 2840, "BR": 2076, "ES": 2724, "GB": 2826}


def enabled() -> bool:
    return bool(env("DATAFORSEO_LOGIN", False) and env("DATAFORSEO_PASSWORD", False))


def _post(path: str, payload: list[dict[str, Any]]) -> list[dict[str, Any]]:
    r = requests.post(f"{API}/{path}", json=payload, timeout=120,
                      auth=(env("DATAFORSEO_LOGIN"), env("DATAFORSEO_PASSWORD")))
    if not r.ok:
        raise RuntimeError(f"DataForSEO {path}: HTTP {r.status_code} {r.text[:400]}")
    data = r.json()
    task = (data.get("tasks") or [{}])[0]
    if task.get("status_code") not in (20000, None):
        raise RuntimeError(f"DataForSEO: {task.get('status_code')} {task.get('status_message')}")
    return task.get("result") or []


def keyword_ideas(seeds: list[str], country: str, lang: str, limit: int = 300) -> list[dict[str, Any]]:
    """Ideias de palavras-chave a partir de ate 20 sementes (como o Planejador do Google)."""
    rows = _post("keywords_data/google_ads/keywords_for_keywords/live", [{
        "keywords": [s[:80] for s in seeds[:20]],
        "location_code": LOCATIONS.get(country.upper(), 2840),
        "language_code": lang,
        "sort_by": "search_volume",
    }])
    out = []
    for r in rows:
        if not r.get("keyword"):
            continue
        out.append({
            "keyword": r["keyword"],
            "volume": r.get("search_volume") or 0,
            "competition": r.get("competition"),            # LOW / MEDIUM / HIGH (anuncios)
            "cpc": r.get("cpc"),
        })
    out.sort(key=lambda x: x["volume"], reverse=True)
    return out[:limit]


def _limpa_kw(k: str) -> str:
    """O Google Ads recusa ? ! , etc. e frases com mais de 10 palavras."""
    import re as _re
    return " ".join(_re.sub(r"[^\w\s\-]", " ", k, flags=_re.UNICODE).split()[:10])[:80]


def search_volume(keywords: list[str], country: str, lang: str) -> dict[str, int]:
    limpos = {}
    for k in keywords[:1000]:
        c = _limpa_kw(k)
        if c:
            limpos.setdefault(c.lower(), []).append(k)
    rows = _post("keywords_data/google_ads/search_volume/live", [{
        "keywords": list(limpos)[:1000],
        "location_code": LOCATIONS.get(country.upper(), 2840),
        "language_code": lang,
    }])
    out = {}
    for r in rows:
        for orig in limpos.get(str(r.get("keyword", "")).lower(), [r.get("keyword")]):
            if orig:
                out[orig] = r.get("search_volume") or 0
    return out


def difficulty(keywords: list[str], country: str, lang: str) -> dict[str, int]:
    """Dificuldade organica 0-100 (quanto menor, mais facil ranquear)."""
    if not keywords:
        return {}
    result = _post("dataforseo_labs/google/bulk_keyword_difficulty/live", [{
        "keywords": keywords[:1000],
        "location_code": LOCATIONS.get(country.upper(), 2840),
        "language_code": lang,
    }])
    items = (result[0].get("items") if result else None) or []
    return {i["keyword"]: i.get("keyword_difficulty") for i in items if i.get("keyword")}


def labs_ideas(seeds: list[str], country: str, lang: str, limit: int = 300) -> list[dict[str, Any]]:
    """DataForSEO Labs: ideias ja com volume e dificuldade numa chamada so."""
    result = _post("dataforseo_labs/google/keyword_ideas/live", [{
        "keywords": [s[:80] for s in seeds[:20]],
        "location_code": LOCATIONS.get(country.upper(), 2840),
        "language_code": lang, "limit": limit,
        "order_by": ["keyword_info.search_volume,desc"],
    }])
    items = (result[0].get("items") if result else None) or []
    out = []
    for it in items:
        info = it.get("keyword_info") or {}
        props = it.get("keyword_properties") or {}
        out.append({"keyword": it.get("keyword"), "volume": info.get("search_volume") or 0,
                    "competition": info.get("competition_level"), "cpc": info.get("cpc"),
                    "difficulty": props.get("keyword_difficulty")})
    return [o for o in out if o["keyword"]]


def opportunities(seeds: list[str], country: str, lang: str, top: int = 60) -> list[dict[str, Any]]:
    """Ideias + volume + dificuldade, ordenadas por oportunidade (volume alto, dificuldade baixa)."""
    try:
        ideas = keyword_ideas(seeds, country, lang)
        kd = difficulty([i["keyword"] for i in ideas[:300]], country, lang)
        for i in ideas:
            i["difficulty"] = kd.get(i["keyword"])
    except RuntimeError as e:
        print(f"Google Ads endpoint indisponivel ({str(e)[:200]}); usando DataForSEO Labs")
        ideas = labs_ideas(seeds, country, lang)
    for i in ideas:
        d = i["difficulty"] if i["difficulty"] is not None else 50
        # sites pequenos: dificuldade pesa muito mais que volume
        i["score"] = round(math.log10(max(i["volume"], 1)) * ((100 - min(d, 100)) / 100) ** 2, 3)
    ideas = [i for i in ideas if i["volume"] >= 30]
    return sorted(ideas, key=lambda x: x["score"], reverse=True)[:top]


def dominio_real(it: dict[str, Any]) -> str:
    """Dominio de um resultado organico. O Google agora devolve links /goto: ai pega o site real pelo breadcrumb."""
    import re as _re
    from urllib.parse import urlparse as _up
    dom = (it.get("domain") or _up(it.get("url") or "").netloc or "").lower().replace("www.", "")
    if dom.startswith("google."):
        m = _re.match(r"https?://([^/\s›]+)", it.get("breadcrumb") or "")
        dom = (m.group(1) if m else it.get("website_name") or dom).lower().replace("www.", "")
    return dom
