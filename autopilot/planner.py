"""Planejador de Palavras-chave do Google (Google Ads API) como bussola de TODOS os projetos.

  pesquisar(blog, seeds)  -> ideias com volume mensal, CPC e concorrencia, ordenadas por INTENCAO DE COMPRA
  volume(blog, keyword)   -> volume mensal de uma palavra (usado para anotar os pedidos de artigos)
Sem sementes, usa os temas dos produtos do catalogo do proprio site. O resultado fica em data/<site>/planner.json.
"""
from __future__ import annotations

import math
import re

from . import dataforseo, keywords
from .config import Blog
from .storage import now, read_json, write_json

COMPRA = re.compile(
    r"\b(best|top|review|reviews|vs|versus|for|buy|price|cheap|deal|worth|alternative|kit|set|course|program|"
    r"kaufen|test|testsieger|vergleich|beste|erfahrungen|empfehlung|preis|günstig|"
    r"comprar|mejor|mejores|opiniones|precio|barato|"
    r"acheter|meilleur|avis|prix|"
    r"melhor|melhores|preço|comprar)\b", re.I)


def volume(blog: Blog, keyword: str) -> int | None:
    try:
        return dataforseo.search_volume([keyword], blog.country, blog.language_code).get(keyword)
    except Exception:  # noqa: BLE001
        return None


def _sementes(blog: Blog) -> list[str]:
    out = []
    for p in blog.products:
        out += [t for t in (p.topics or [])[:2]]
    seen, res = set(), []
    for s in out:
        if s.lower() not in seen:
            seen.add(s.lower())
            res.append(s)
    return res[:20]


def pesquisar(blog: Blog, seeds: list[str] | None = None, n: int = 40, minimo: int = 30) -> list[str]:
    seeds = [s.strip() for s in (seeds or []) if s.strip()] or _sementes(blog)
    if not seeds:
        return [f"{blog.key}: sem sementes"]
    ideias = dataforseo.keyword_ideas(seeds[:20], blog.country, blog.language_code, 700)
    existentes = {keywords._norm(x.get("keyword", "")) for x in read_json(blog.data_dir / "queue.json", []) + read_json(blog.data_dir / "history.json", []) if isinstance(x, dict)}
    itens = []
    for i in ideias:
        k, v = i["keyword"], int(i.get("volume") or 0)
        if v < minimo or keywords.local_excluido(blog, k) or keywords._norm(k) in existentes:
            continue
        compra = bool(COMPRA.search(k))
        cpc = float(i.get("cpc") or 0)
        score = math.log10(v + 10) * (2.0 if compra else 1.0) + min(cpc, 5) * 0.3
        itens.append({"keyword": k, "volume": v, "cpc": cpc or None, "concorrencia": i.get("competition"), "compra": compra, "score": round(score, 2)})
    itens.sort(key=lambda x: -x["score"])
    itens = itens[:n]
    write_json(blog.data_dir / "planner.json", {"atualizado": now(), "sementes": seeds, "itens": itens})
    return [f"{blog.key}: {len(ideias)} ideias do Planejador; {len(itens)} com volume >= {minimo}"] + \
           [f"{'$' if x['compra'] else ' '} {x['volume']:>6}/mes  cpc {x['cpc'] or '-'}  {x['keyword']}" for x in itens]
