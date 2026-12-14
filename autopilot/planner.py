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


PROIBIDOS = re.compile(r"abnehmspritze|ozempic|wegovy|mounjaro|semaglut|glp[- ]?1|spritze|rezeptfrei|medikament|viagra|steroid|anabol|"
                       r"inyecci|receta|sin receta|injection|prescription|\bdrug|cbd|cannab|hanf|tobacco|vape", re.I)


def _tokens(k: str) -> set:
    return {w for w in keywords._norm(k).split() if len(w) > 2 and w not in ("best", "the", "for", "with", "and", "mejor", "beste", "und", "con")}


def enfileirar(blog: Blog, n: int = 15, minimo: int = 150) -> list[str]:
    """Poe na FRENTE da fila as melhores buscas de compra do planner.json (sem repetir a mesma busca com palavras trocadas)."""
    from datetime import datetime
    base = read_json(blog.data_dir / "planner.json", {}).get("itens", [])
    escolhidos: list[dict] = []
    for x in sorted([i for i in base if i["compra"] and i["volume"] >= minimo and not PROIBIDOS.search(i["keyword"])], key=lambda i: -i["volume"]):
        tk = _tokens(x["keyword"])
        if any(len(tk & _tokens(y["keyword"])) / max(1, len(tk | _tokens(y["keyword"]))) >= 0.6 for y in escolhidos):
            continue
        escolhidos.append(x)
        if len(escolhidos) >= n:
            break
    fila = read_json(blog.data_dir / "queue.json", [])
    ja = {keywords._norm(q.get("keyword", "")) for q in fila}
    agora = datetime.now().isoformat(timespec="seconds")
    novas = []
    for x in escolhidos:
        if keywords._norm(x["keyword"]) in ja:
            continue
        rel = [y["keyword"] for y in base if y["keyword"] != x["keyword"] and _tokens(y["keyword"]) & _tokens(x["keyword"])][:4]
        novas.append({"keyword": x["keyword"], "secondary": rel, "intent": "commercial", "article_type": "guia de compra",
                      "layout": "ranking" if re.search(r"best|top|test|beste|mejor|mejores|meilleur", x["keyword"], re.I) else "loja",
                      "angle": f"Guia de compra independente: {x['keyword']}", "why": f"Planejador: {x['volume']} buscas/mes, CPC {x['cpc'] or '-'}",
                      "priority": 100, "product_id": "", "category": "", "volume": x["volume"], "difficulty": None, "cpc": x["cpc"],
                      "origem": "amazon", "added_at": agora})
    write_json(blog.data_dir / "queue.json", novas + fila)
    return [f"{blog.key}: {len(novas)} guias de compra na frente da fila"] + [f"  {q['volume']:>6}/mes  {q['keyword']}" for q in novas]
