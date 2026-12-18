"""Pesquisa automatica por DOR e PRAZER (marketing): descobre assuntos novos que o leitor busca, no idioma/pais de cada blog,
e poe as melhores buscas na FRENTE da fila (origem: dor-prazer), ligadas a um produto do blog. O diario escreve a fila.
DOR = o problema que incomoda (dor nas costas, sono ruim). PRAZER = o desejo/beneficio (acordar disposto, pele bonita).
Acao `dor-prazer [blog]`; roda sozinho 1x por semana por blog no `diario`."""
from __future__ import annotations

from datetime import datetime, timedelta

from . import google_ads, keywords, llm
from .config import Blog
from .funil import MIX, VOLUME_MIN, _angulo, _classificar
from .mercados import PAISES
from .planner import PROIBIDOS, _tokens
from .storage import read_json, write_json
from .videos import LANG

SCHEMA = {"type": "object", "properties": {"temas": {"type": "array", "items": {"type": "object", "properties": {
    "tema": {"type": "string"}, "tipo": {"type": "string", "enum": ["dor", "prazer"]}}, "required": ["tema", "tipo"]}}},
    "required": ["temas"], "additionalProperties": False}
POR_RODADA = 4          # temas novos por blog e por rodada
PAUTAS_TEMA = {"topo": 3, "meio": 2, "fundo": 1}


def _produto(blog: Blog, kw: str, rod: int):
    prods = blog.products
    if not prods:
        return None
    tk = _tokens(kw)
    melhor = max(prods, key=lambda p: len(tk & _tokens(" ".join([p.name] + list(p.topics[:5])))))
    return melhor if tk & _tokens(" ".join([melhor.name] + list(melhor.topics[:5]))) else prods[rod % len(prods)]


def rodar(blog: Blog, forcar: bool = False) -> list[str]:
    log: list[str] = []
    if blog.get("tipo") == "local":
        return ["site local: nao se aplica"]
    arq = blog.data_dir / "dor_prazer.json"
    est = read_json(arq, {"temas": {}, "ultima": None})
    try:
        if not forcar and est.get("ultima") and datetime.now() - datetime.fromisoformat(est["ultima"]) < timedelta(days=7):
            return [f"ja rodou em {est['ultima'][:10]}"]
    except ValueError:
        pass
    idioma = LANG.get(blog.language_code, blog.language_code)
    lang = PAISES.get(blog.country, blog.language_code)
    fila = [q for q in read_json(blog.data_dir / "queue.json", []) if isinstance(q, dict)]
    hist = read_json(blog.data_dir / "history.json", [])
    ja = {keywords._norm(q.get("keyword", "")) for q in fila + hist if isinstance(q, dict)}
    toks_ja = [_tokens(q.get("keyword", "")) for q in fila + hist if isinstance(q, dict)]
    prods = blog.products
    perfil = "; ".join(f"{p.name} ({', '.join(p.topics[:3])})" for p in prods[:25]) or "sem produtos cadastrados"
    feitos = list(est.get("temas", {}))
    r = llm.structured(
        f"Site de {blog.country} em {idioma}. Produtos/assuntos do site: {perfil}.\n"
        f"Temas ja pesquisados (nao repetir): {', '.join(feitos[-60:]) or 'nenhum'}.\n"
        f"Sugira {POR_RODADA} temas NOVOS, no idioma {idioma}, em dois tipos: DOR (problema que incomoda o leitor e que um dos produtos "
        "ajuda a resolver) e PRAZER (desejo ou beneficio que ele quer: bem-estar, energia, beleza, conforto). Misture os dois tipos. "
        "Frases curtas como a pessoa digitaria no Google. Sem remedios de prescricao, sem CBD e sem promessa de cura.",
        SCHEMA, max_tokens=500, tag="dor-prazer")
    novas: list[dict] = []
    agora = datetime.now().isoformat(timespec="seconds")
    rod = 0
    for t in r.get("temas", [])[:POR_RODADA]:
        tema, tipo = t["tema"].strip(), t["tipo"]
        if not tema or PROIBIDOS.search(tema):
            continue
        try:
            ideias = google_ads.keyword_ideas([tema] + keywords.autocomplete(tema, blog.language_code, blog.country)[:10],
                                               blog.country, lang, limit=250)
        except Exception as e:  # noqa: BLE001
            log.append(f"{tema}: sem dados de demanda ({str(e)[:70]})")
            continue
        cand = [i for i in ideias if i["volume"] >= VOLUME_MIN and not PROIBIDOS.search(i["keyword"])
                and keywords._norm(i["keyword"]) not in ja and not keywords.local_excluido(blog, i["keyword"])][:100]
        est["temas"][tema] = agora
        if not cand:
            log.append(f"{tema} ({tipo}): nenhuma busca nova com volume")
            continue
        cont = {"topo": 0, "meio": 0, "fundo": 0}
        usados: list[set] = []
        for c in sorted(_classificar(blog, tema, cand), key=lambda c: -c["volume"]):
            e = c["etapa"]
            if cont[e] >= PAUTAS_TEMA[e]:
                continue
            tk = _tokens(c["keyword"])
            if any(len(tk & u) / max(1, len(tk | u)) >= 0.5 for u in usados + toks_ja):
                continue
            usados.append(tk)
            cont[e] += 1
            p = _produto(blog, c["keyword"], rod)
            rod += 1
            novas.append({"keyword": c["keyword"], "secondary": [], "intent": "commercial" if e == "fundo" else "informational",
                          "article_type": "review" if e == "fundo" else "guia", "layout": "",
                          "angle": _angulo(e, tema, p.name if p else tema, c["keyword"]),
                          "why": f"{tipo.upper()} ({e}): {c['volume']} buscas/mes; tema {tema}", "priority": 88,
                          "product_id": p.id if p else "", "category": "", "volume": c["volume"], "difficulty": None,
                          "cpc": c.get("cpc"), "funil": e, "assunto": tema, "tipo_marketing": tipo,
                          "origem": "dor-prazer", "added_at": agora})
        log.append(f"{tema} ({tipo}): {sum(cont.values())} pautas ({cont['topo']} topo, {cont['meio']} meio, {cont['fundo']} fundo)")
    if novas:
        write_json(blog.data_dir / "queue.json", novas + fila)
    est["ultima"] = agora
    est["ultimas_pautas"] = len(novas)
    write_json(arq, est)
    log.append(f"[{blog.key}] {len(novas)} pautas de dor/prazer na frente da fila")
    return log
