"""Pesquisa de palavras-chave: Search Console + autocomplete do Google + planejamento com Claude."""
from __future__ import annotations

import os
import re
import time
from datetime import date, timedelta
from typing import Any

import requests

from . import llm
from .config import ROOT, Blog
from .site_profile import load_profile
from .storage import log, now, read_json, write_json


# ---------------- Google Search Console ----------------
def gsc_queries(blog: Blog, days: int = 90) -> list[dict[str, Any]]:
    """Consultas com impressoes nos ultimos X dias (precisa de conta de servico)."""
    key_path = os.getenv("GSC_SERVICE_ACCOUNT_JSON", "")
    if not key_path or not blog.get("gsc_property"):
        return []
    path = (ROOT / key_path) if not os.path.isabs(key_path) else key_path
    if not os.path.exists(path):
        log(blog.data_dir, f"Search Console: arquivo {path} nao encontrado, pulando")
        return []
    from google.oauth2 import service_account
    from googleapiclient.discovery import build

    creds = service_account.Credentials.from_service_account_file(
        str(path), scopes=["https://www.googleapis.com/auth/webmasters.readonly"])
    svc = build("searchconsole", "v1", credentials=creds, cache_discovery=False)
    end = date.today() - timedelta(days=3)
    body = {
        "startDate": str(end - timedelta(days=days)),
        "endDate": str(end),
        "dimensions": ["query", "page"],
        "rowLimit": 5000,
    }
    try:
        resp = svc.searchanalytics().query(siteUrl=blog.gsc_property, body=body).execute()
    except Exception as e:  # noqa: BLE001
        log(blog.data_dir, f"Search Console falhou: {e}")
        return []
    rows = []
    for r in resp.get("rows", []):
        rows.append({
            "query": r["keys"][0], "page": r["keys"][1],
            "clicks": r["clicks"], "impressions": r["impressions"],
            "ctr": round(r["ctr"], 4), "position": round(r["position"], 1),
        })
    return rows


def striking_distance(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Termos entre a posicao 8 e 30 com impressoes: os mais rapidos de subir."""
    out = [r for r in rows if 8 <= r["position"] <= 30 and r["impressions"] >= 20]
    return sorted(out, key=lambda r: r["impressions"], reverse=True)[:80]


# ---------------- Autocomplete do Google ----------------
def autocomplete(seed: str, lang: str, country: str, expand: bool = True) -> list[str]:
    url = "https://suggestqueries.google.com/complete/search"
    seeds = [seed]
    if expand:
        mods = {"de": ["was", "wie", "erfahrungen", "kaufen", "test", "wirkung", "vs"],
                "fr": ["comment", "pourquoi", "avis", "acheter", "effets", "vs"],
                "en": ["how", "why", "review", "buy", "best", "vs", "side effects"],
                "es": ["como", "para que sirve", "opiniones", "comprar", "mejor", "vs"]}
        seeds += [f"{seed} {m}" for m in mods.get(lang, [])]
    found: list[str] = []
    for s in seeds:
        try:
            r = requests.get(url, params={"client": "firefox", "hl": lang, "gl": country.lower(), "q": s},
                             timeout=15, headers={"User-Agent": "Mozilla/5.0"})
            found += r.json()[1]
        except Exception:  # noqa: BLE001
            pass
        time.sleep(0.7)
    seen, out = set(), []
    for f in found:
        if f.lower() not in seen:
            seen.add(f.lower())
            out.append(f)
    return out


# ---------------- Planejamento ----------------
PLAN_SCHEMA = {
    "type": "object",
    "properties": {
        "items": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "keyword": {"type": "string", "description": "palavra-chave principal, no idioma do blog"},
                    "secondary": {"type": "array", "items": {"type": "string"}},
                    "intent": {"type": "string", "enum": ["informational", "commercial", "transactional",
                                                          "comparison", "review"]},
                    "article_type": {"type": "string",
                                     "description": "guia, review, comparativo, lista, how-to..."},
                    "angle": {"type": "string", "description": "angulo unico do artigo (em portugues)"},
                    "product_id": {"type": ["string", "null"]},
                    "category": {"type": "string", "description": "categoria WP no idioma do blog"},
                    "priority": {"type": "integer", "description": "1 = mais urgente"},
                    "why": {"type": "string", "description": "por que esse tema (em portugues)"},
                },
                "required": ["keyword", "secondary", "intent", "article_type", "angle",
                             "product_id", "category", "priority", "why"],
            },
        }
    },
    "required": ["items"],
}


def plan(blog: Blog, n: int = 30, seeds: list[str] | None = None) -> list[dict[str, Any]]:
    profile = load_profile(blog)
    gsc = striking_distance(gsc_queries(blog))
    seeds = seeds or [t for p in blog.products for t in p.topics[:3]]
    suggestions = {s: autocomplete(s, blog.language_code, blog.country) for s in seeds[:8]}
    volume_data: list[dict[str, Any]] = []
    from . import dataforseo
    if dataforseo.enabled():
        try:
            dfs_seeds = list(dict.fromkeys(seeds + [x for v in suggestions.values() for x in v[:3]]))[:20]
            volume_data = dataforseo.opportunities(dfs_seeds, blog.country, blog.language_code, top=80)
            write_json(blog.data_dir / "dataforseo_oportunidades.json", volume_data)
            log(blog.data_dir, f"DataForSEO: {len(volume_data)} palavras com volume e dificuldade")
        except Exception as e:  # noqa: BLE001
            log(blog.data_dir, f"DataForSEO falhou: {e}")
    queue = read_json(blog.data_dir / "queue.json", [])
    history = read_json(blog.data_dir / "history.json", [])
    taken = [q["keyword"] for q in queue] + [h["keyword"] for h in history] + \
            [p["title"] for p in profile.get("posts", [])]

    products = [{"id": p.id, "name": p.name, "topics": p.topics} for p in blog.products]
    prompt = f"""Monte uma fila de {n} artigos para o blog {blog.url}
(idioma {blog.language_code}, pais {blog.country}).

Perfil do site: {profile.get('niche_summary')}
Clusters e lacunas: {profile.get('topic_clusters')}
Produtos de afiliado: {products}

Search Console - termos em 'distancia de ataque' (posicao 8-30): {gsc[:60]}
Autocomplete do Google: {suggestions}
Volume mensal e dificuldade (0-100, DataForSEO/Google Ads; score = oportunidade): {volume_data or 'indisponivel'}

Ja existe / ja na fila (NAO repetir nem canibalizar): {taken}

Regras:
- Misture ~60% artigos de fundo de funil (review, 'Erfahrungen', comparativo, 'kaufen',
  'Wirkung' do produto/ingrediente) e ~40% topo de funil que leve ao produto.
- Cada artigo precisa de um angulo proprio; nada de variacoes da mesma palavra.
- Se um termo do Search Console ja tem pagina, so sugira se for outra intencao.
- Toda palavra-chave deve soar natural para um nativo de {blog.country}.
- Se houver dados de volume/dificuldade, priorize volume >= 100 e dificuldade <= 30
  (long-tail com intencao de solucao/compra), e evite termos com dificuldade > 50.
"""
    result = llm.structured(prompt, PLAN_SCHEMA, model=blog.model, max_tokens=24000)
    items = sorted(result["items"], key=lambda x: x["priority"])
    for it in items:
        it["added_at"] = now()
    queue.extend(items)
    write_json(blog.data_dir / "queue.json", queue)
    if gsc:
        write_json(blog.data_dir / "gsc_striking_distance.json", gsc)
    log(blog.data_dir, f"{len(items)} pautas novas adicionadas em queue.json")
    return items


def _norm(t: str) -> str:
    import unicodedata
    t = unicodedata.normalize("NFD", str(t).lower())
    return " " + re.sub(r"[^a-z0-9]+", " ", "".join(c for c in t if unicodedata.category(c) != "Mn")).strip() + " "


def local_excluido(blog: Blog, keyword: str) -> bool:
    """Regra do dono: lugares fora do perimetro (preferencias `excluir_locais`) nunca viram pauta."""
    termos = (read_json(blog.data_dir / "preferencias.json", {}) or {}).get("excluir_locais") or []
    k = _norm(keyword)
    return any(_norm(t) in k for t in termos if str(t).strip())


def next_item(blog: Blog) -> dict[str, Any] | None:
    queue = read_json(blog.data_dir / "queue.json", [])
    if any(local_excluido(blog, q.get("keyword", "")) for q in queue):
        queue = [q for q in queue if not local_excluido(blog, q.get("keyword", ""))]
        write_json(blog.data_dir / "queue.json", queue)
    if not queue:
        plan(blog)
        queue = read_json(blog.data_dir / "queue.json", [])
    if queue:
        ordem = sorted(queue, key=ordem_pauta)  # estavel: empates mantem a ordem da fila
        if [q.get("keyword") for q in ordem] != [q.get("keyword") for q in queue]:
            write_json(blog.data_dir / "queue.json", ordem)
        queue = ordem
    return queue[0] if queue else None


def ordem_pauta(q: dict[str, Any]) -> tuple:
    """Quem vai primeiro: 1) tem produto para vender (catalogo ou guia Amazon); 2) mais buscas por mes; 3) prioridade manual."""
    amazon = str(q.get("origem", "")).startswith("amazon")  # guias de compra ja escolhidos por volume
    tem_produto = bool(q.get("product_id")) or amazon
    try:
        vol = int(q.get("volume") or 0)
    except (TypeError, ValueError):
        vol = 0
    return (0 if amazon else 1 if tem_produto else 2, -vol, q.get("priority", 5) if isinstance(q.get("priority"), int) else 5)


def pop_item(blog: Blog, keyword: str) -> None:
    queue = read_json(blog.data_dir / "queue.json", [])
    queue = [q for q in queue if q["keyword"].strip().lower() != keyword.strip().lower()]
    write_json(blog.data_dir / "queue.json", queue)


def traduzir_tema(blog: Blog, tema: str) -> list[str]:
    """Tema digitado em portugues -> como as pessoas buscam isso no idioma/pais do blog (1 a 3 termos; o 1o e o principal)."""
    if blog.language_code.startswith("pt") or not tema.strip():
        return [tema]
    from . import llm
    from .videos import LANG
    idioma = LANG.get(blog.language_code, blog.language_code)
    try:
        r = llm.structured(
            f"Tema digitado pelo dono do site (provavelmente em portugues): \"{tema}\".\n"
            f"Dê de 1 a 3 termos de busca que as pessoas REALMENTE digitam no Google em {idioma} ({blog.country}) sobre esse assunto, "
            "o mais natural/popular primeiro. Se o tema ja estiver em " + idioma + ", mantenha-o. So os termos, sem explicar.",
            {"type": "object", "properties": {"termos": {"type": "array", "items": {"type": "string"}}},
             "required": ["termos"], "additionalProperties": False}, max_tokens=200, tag="nicho-traducao")
        t = [x.strip() for x in r.get("termos", []) if x and x.strip()]
        return t[:3] or [tema]
    except Exception as e:  # noqa: BLE001
        print(f"traducao do tema falhou: {str(e)[:100]}")
        return [tema]


def niche_research(blog: Blog, theme: str) -> dict[str, Any]:
    """Pesquisa de nicho: tema amplo -> palavras com volume e pouca concorrencia (DataForSEO)."""
    from . import dataforseo
    # historico: nao repete a mesma pesquisa (30 dias); devolve o resultado salvo
    hist_arq = blog.data_dir / "nicho_historico.json"
    hist = read_json(hist_arq, {})
    chave = _norm(theme)
    h0 = hist.get(chave)
    if h0 and h0.get("arquivo") and (blog.data_dir / h0["arquivo"]).exists():
        try:
            if (date.today() - date.fromisoformat(h0["data"][:10])).days < 30:
                print(f"Tema ja pesquisado em {h0['data'][:10]}: usando o resultado salvo (sem gastar de novo)")
                res = read_json(blog.data_dir / h0["arquivo"], {})
                res["cache"] = True
                return res
        except ValueError:
            pass
    termos = traduzir_tema(blog, theme)
    seeds = list(termos)
    for t in termos[:2]:
        seeds += autocomplete(t, blog.language_code, blog.country)[:12]
    seeds = list(dict.fromkeys(seeds))[:25]
    theme_orig, theme = theme, termos[0]
    opps = None
    if dataforseo.enabled():
        try:
            opps = dataforseo.opportunities(seeds, blog.country, blog.language_code, top=40)
        except Exception as e:  # noqa: BLE001
            print(f"DataForSEO indisponivel: {str(e)[:200]}")
    if opps is None:
        # sem volume: autocomplete expandido (o que as pessoas realmente digitam)
        extra = []
        for s2 in seeds[1:8]:
            extra += autocomplete(s2, blog.language_code, blog.country, expand=False)
        ideias = list(dict.fromkeys(seeds + extra))
        for i in ideias:
            print(f"autocomplete: {i}")
        return {"tema": theme, "aviso": "sem volume (DataForSEO indisponivel)", "ideias": ideias}
    result = {"tema": theme, "tema_original": theme_orig, "termos": termos, "blog": blog.key, "pais": blog.country, "criado": now(), "ideias": opps}
    safe = "".join(ch if ch.isalnum() else "-" for ch in theme.lower())[:40]
    write_json(blog.data_dir / f"nicho-{safe}.json", result)
    hist[chave] = {"tema": theme_orig, "termos": termos, "data": now(), "arquivo": f"nicho-{safe}.json", "ideias": len(opps)}
    write_json(hist_arq, hist)
    return result


# ---------------- Buscas do Google -> produto ----------------
MAP_SCHEMA = {
    "type": "object",
    "properties": {
        "pautas": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "keyword": {"type": "string"},
                    "product_id": {"type": "string"},
                    "volume": {"type": ["integer", "null"]},
                    "difficulty": {"type": ["integer", "null"]},
                    "intent": {"type": "string", "enum": ["informational", "commercial", "transactional",
                                                          "comparison", "review"]},
                    "article_type": {"type": "string"},
                    "angle": {"type": "string", "description": "angulo do artigo (em portugues)"},
                    "category": {"type": "string", "description": "categoria WP no idioma do blog"},
                    "why": {"type": "string", "description": "por que essa busca leva ao produto (em portugues)"},
                },
                "required": ["keyword", "product_id", "volume", "difficulty", "intent", "article_type",
                             "angle", "category", "why"],
            },
        }
    },
    "required": ["pautas"],
}


def product_keywords(blog: Blog, per_product: int = 3, add_to_queue: bool = True) -> list[dict[str, Any]]:
    """Para cada produto do blog: buscas reais do Google com volume e pouca concorrencia que levam a ele."""
    from . import dataforseo
    products = blog.products
    if not products:
        return []
    seeds_by_product = {p.id: [t for t in p.topics[:5]] for p in products}
    all_seeds = list(dict.fromkeys(t for ts in seeds_by_product.values() for t in ts))
    data: list[dict[str, Any]] = []
    source = "autocomplete"
    if dataforseo.enabled():
        try:
            for i in range(0, len(all_seeds), 20):
                data += dataforseo.opportunities(all_seeds[i:i + 20], blog.country, blog.language_code, top=150)
            source = "dataforseo"
        except Exception as e:  # noqa: BLE001
            log(blog.data_dir, f"DataForSEO falhou ({e}); usando autocomplete")
            data = []
    if not data:
        for s in all_seeds[:25]:
            data += [{"keyword": k, "volume": None, "difficulty": None} for k in autocomplete(s, blog.language_code, blog.country, expand=False)]
    # remove duplicadas
    seen, uniq = set(), []
    for d in data:
        if d["keyword"].lower() not in seen:
            seen.add(d["keyword"].lower())
            uniq.append(d)
    history = read_json(blog.data_dir / "history.json", [])
    queue = read_json(blog.data_dir / "queue.json", [])
    taken = [h.get("keyword") for h in history] + [q.get("keyword") for q in queue]
    prods = [{"id": p.id, "name": p.name, "topics": p.topics} for p in products]
    prompt = f"""Blog {blog.url} (idioma {blog.language_code}, pais {blog.country}).
Produtos de afiliado: {prods}

Buscas reais do Google (fonte: {source}; volume mensal e dificuldade 0-100 quando houver):
{uniq[:400]}

Ja publicadas ou na fila (NAO repetir): {taken}

Para CADA produto, escolha ate {per_product} buscas desta lista (use o texto exato da busca) que:
- tenham ligacao natural com o produto (o leitor que busca isso tem o problema que o produto atende);
- tenham volume bom e dificuldade baixa (priorize dificuldade <= 30);
- tenham intencao de solucao/compra ou duvida que leve a uma recomendacao.
Nao invente buscas fora da lista. Nao use a mesma busca para dois produtos.
Inclua volume e dificuldade exatamente como vieram (ou null)."""
    result = llm.structured(prompt, MAP_SCHEMA, model=blog.model, max_tokens=12000)
    pautas = result["pautas"]
    write_json(blog.data_dir / "buscas_por_produto.json", {"fonte": source, "criado": now(), "pautas": pautas})
    if add_to_queue:
        for p in pautas:
            p.update({"secondary": [], "priority": 1, "added_at": now(), "origem": "buscas_por_produto"})
        # pautas de produto entram na frente da fila
        write_json(blog.data_dir / "queue.json", pautas + [q for q in queue if q.get("keyword") not in {x["keyword"] for x in pautas}])
    log(blog.data_dir, f"Buscas por produto: {len(pautas)} pautas ({source})")
    return pautas


# ---------------- Nichos vizinhos (expansao do blog) ----------------
NICHO_SCHEMA = {"type": "object", "properties": {"items": {"type": "array", "items": {"type": "object", "properties": {
    "keyword": {"type": "string"}, "secondary": {"type": "array", "items": {"type": "string"}},
    "intent": {"type": "string", "enum": ["informational", "commercial", "transactional", "comparison", "review"]},
    "article_type": {"type": "string"}, "angle": {"type": "string"}, "why": {"type": "string"},
    "priority": {"type": "integer"}},
    "required": ["keyword", "secondary", "intent", "article_type", "angle", "why", "priority"]}}}, "required": ["items"]}


def expandir_nicho(blog: Blog, categoria: str, seeds: list[str], n: int = 8, descricao: str = "") -> list[dict[str, Any]]:
    """Abre um nicho vizinho: pesquisa as buscas reais das sementes e poe n pautas na fila, ja com a categoria nova."""
    from . import dataforseo
    vol: list[dict[str, Any]] = []
    if dataforseo.enabled():
        try:
            vol = dataforseo.opportunities(seeds, blog.country, blog.language_code, top=60)
        except Exception as e:  # noqa: BLE001
            log(blog.data_dir, f"expandir {categoria}: DataForSEO {e}")
    queue = read_json(blog.data_dir / "queue.json", [])
    history = read_json(blog.data_dir / "history.json", [])
    taken = [q.get("keyword") for q in queue] + [h.get("keyword") for h in history]
    produtos = [{"id": p.id, "name": p.name, "topics": p.topics[:5]} for p in blog.products]
    res = llm.structured(
        f"""Blog {blog.url} (idioma {blog.language_code}, pais {blog.country}) vai abrir a categoria nova "{categoria}".
{descricao}
Palavras reais com buscas/mes, dificuldade (0-100) e CPC em US$ (DataForSEO): {vol or 'indisponivel; use as sementes ' + str(seeds)}

Escolha {n} pautas para essa categoria:
- Comece pelas de dificuldade baixa (<= 25) com bom volume; CPC alto e bonus (AdSense).
- Misture guias completos ('was ist', 'kosten', 'beantragen', 'tipps'), comparativos e listas.
- Cada pauta com angulo proprio; nada de variacoes da mesma palavra; nada parecido com: {taken[-150:]}
- Palavra-chave natural para um nativo de {blog.country}, no idioma do blog.
- Tema sensivel (saude, seguro, dinheiro): angulo informativo e honesto, nada de promessa.
- angle e why em portugues.""", NICHO_SCHEMA, model=blog.model, max_tokens=8000, tag="expandir-nicho")
    info = {v["keyword"].lower(): v for v in vol}
    itens = []
    for it in sorted(res["items"], key=lambda x: x["priority"])[:n]:
        v = info.get(it["keyword"].lower(), {})
        prod = None
        for p in produtos:
            if any(t.lower() in it["keyword"].lower() for t in p["topics"]):
                prod = p["id"]
        itens.append({**it, "category": categoria, "product_id": prod, "volume": v.get("volume"),
                      "difficulty": v.get("difficulty"), "cpc": v.get("cpc"), "origem": "nicho-novo", "added_at": now()})
    # intercala com a fila atual (1 nova a cada 2 itens) para os nichos andarem juntos
    nova, i = [], 0
    for q in queue:
        nova.append(q)
        if i < len(itens) and len(nova) % 2 == 0:
            nova.append(itens[i]); i += 1
    nova += itens[i:]
    write_json(blog.data_dir / "queue.json", nova)
    # categoria nova no WordPress e na lista que o sistema usa para escolher categoria
    try:
        from .wordpress import WordPress
        WordPress(blog).ensure_term("categories", categoria)
    except Exception as e:  # noqa: BLE001
        log(blog.data_dir, f"expandir {categoria}: categoria no WP {e}")
    setup = read_json(blog.data_dir / "wp_setup.json", {})
    if setup.get("categorias") is not None and not any(c["name"] == categoria for c in setup["categorias"]):
        setup["categorias"].append({"name": categoria, "slug": "", "description": descricao or categoria})
        write_json(blog.data_dir / "wp_setup.json", setup)
    log(blog.data_dir, f"nicho novo '{categoria}': {len(itens)} pautas na fila")
    return itens
