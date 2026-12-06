"""Blog AdSense/venda: monetiza dos dois jeitos por padrao (anuncios + produto de afiliado do ClickBank) e escreve um lote
de artigos de uma vez, a partir do nicho pesquisado (DataForSEO, ja salvo em data/adsense) e do produto achado no ClickBank.

O layout do artigo e o mesmo dos blogs de infoproduto: o pipeline injeta CTA no topo, no meio, caixa de produto, final e
barra fixa no celular, desde que o blog tenha um produto em data/<blog>/produtos.json."""
from __future__ import annotations

import re
from typing import Any

from . import llm
from .config import DATA_DIR, Blog
from .storage import now, read_json, write_json

DISCLOSURE = {
    "en": "Disclosure: This article contains affiliate links. If you buy through them, we may earn a commission at no extra cost to you.",
    "de": "Hinweis: Dieser Artikel enthaelt Affiliate-Links. Wenn du darueber kaufst, erhalten wir eventuell eine Provision, ohne Mehrkosten fuer dich.",
    "es": "Aviso: este articulo contiene enlaces de afiliado. Si compras a traves de ellos, podemos recibir una comision sin costo extra para ti.",
    "pt": "Aviso: este artigo contem links de afiliado. Se voce comprar por eles, podemos receber uma comissao, sem custo extra para voce.",
    "fr": "Avis : cet article contient des liens d'affiliation. Si vous achetez via ces liens, nous pouvons percevoir une commission sans frais supplementaires pour vous.",
}


def disclosure(lang: str) -> str:
    return DISCLOSURE.get(lang, DISCLOSURE["en"])


def _toks(s: str) -> set[str]:
    return {t[:6] for t in re.findall(r"[a-zà-ÿ]{3,}", (s or "").lower())}


def _acha(nicho: str, nomes: list[str]) -> str | None:
    """Acha, entre os nomes pesquisados, o que corresponde ao nicho do site (igual ou com palavras em comum)."""
    alvo = (nicho or "").strip().lower()
    for n in nomes:
        if n.lower() == alvo:
            return n
    a = _toks(alvo)
    melhor, pontos = None, 0
    for n in nomes:
        p = len(a & _toks(n))
        if p > pontos:
            melhor, pontos = n, p
    return melhor


def dados_do_nicho(blog: Blog) -> dict[str, Any] | None:
    d = read_json(DATA_DIR / "adsense" / f"nichos-{blog.country}.json", {})
    nichos = {n["nicho"]: n for n in d.get("nichos", [])}
    chave = _acha(str(blog.get("niche") or ""), list(nichos))
    return nichos.get(chave) if chave else None


def produtos_clickbank(blog: Blog) -> list[dict[str, Any]]:
    d = read_json(DATA_DIR / "adsense" / f"clickbank-{blog.country}.json", {})
    nichos = d.get("nichos", {})
    chave = _acha(str(blog.get("niche") or ""), [k for k, v in nichos.items() if isinstance(v, list)])
    return list(nichos.get(chave) or []) if chave else []


def produtos_maxweb(blog: Blog) -> list[dict[str, Any]]:
    d = read_json(DATA_DIR / "adsense" / f"maxweb-{blog.country}.json", {})
    nichos = d.get("nichos", {})
    chave = _acha(str(blog.get("niche") or ""), [k for k, v in nichos.items() if isinstance(v, list)])
    return list(nichos.get(chave) or []) if chave else []


def ligar(blog: Blog) -> dict[str, Any]:
    """Liga o afiliado no site: grava data/<blog>/produtos.json com os produtos do ClickBank do nicho (so os que tem link)."""
    prods = [p for p in produtos_clickbank(blog) if p.get("hoplink") and not p.get("aprovacao")]
    nicho = str(blog.get("niche") or "")
    saida = []
    for i, p in enumerate(sorted(prods, key=lambda x: -float(x.get("gravity") or 0))[:3]):
        slug = re.sub(r"[^a-z0-9]+", "-", p["nome"].lower()).strip("-")[:40]
        saida.append({"id": f"cb-{slug}", "name": p["nome"], "hoplink": p["hoplink"], "tracking_param": "tid",
                      "topics": sorted({t for t in re.findall(r"[a-z]{4,}", nicho.lower())} | {t for t in re.findall(r"[a-z]{4,}", p["nome"].lower())})[:8],
                      "selling_points": p.get("pontos") or [], "guarantee": p.get("garantia", ""), "offer": p.get("oferta", ""),
                      "network": "clickbank", "sales_page": p.get("pagina", ""), "image_url": ""})
    for p in produtos_maxweb(blog):  # MaxWeb: suplementos e afins, para os artigos de saude/alimentacao do nicho
        if not p.get("hoplink") or not p.get("liberado", True):
            continue
        slug = re.sub(r"[^a-z0-9]+", "-", p["nome"].lower()).strip("-")[:40]
        saida.append({"id": f"mw-{slug}", "name": p["nome"], "hoplink": p["hoplink"], "tracking_param": p.get("parametro_subid", "subid"),
                      "topics": sorted({t for t in re.findall(r"[a-z]{4,}", p["nome"].lower())} | {"supplement", "probiotic", "health", "digestion", "gut", "joint", "vitamin", "nutrition", "food", "diet"})[:12],
                      "selling_points": p.get("pontos") or [], "guarantee": "", "offer": "", "network": "maxweb", "sales_page": "", "image_url": ""})
    pasta = blog.data_dir
    pasta.mkdir(parents=True, exist_ok=True)
    atual = read_json(pasta / "produtos.json", [])
    manter = [p for p in atual if not str(p.get("id", "")).startswith(("cb-", "mw-"))]
    write_json(pasta / "produtos.json", manter + saida)
    pref = read_json(pasta / "preferencias.json", {})
    pref.update({"monetizacao": "adsense+afiliado", "layout_digital": pref.get("layout_digital", "auto")})
    write_json(pasta / "preferencias.json", pref)
    return {"produtos": len(saida), "sem_link": len(produtos_clickbank(blog)) - len(prods) if produtos_clickbank(blog) else 0}


SCHEMA = {"type": "object", "properties": {"items": {"type": "array", "items": {"type": "object", "properties": {
    "keyword": {"type": "string"}, "secondary": {"type": "array", "items": {"type": "string"}},
    "intent": {"type": "string", "enum": ["informational", "commercial", "transactional", "comparison", "review"]},
    "article_type": {"type": "string"}, "angle": {"type": "string"}, "why": {"type": "string"}, "priority": {"type": "integer"},
    "product_id": {"type": "string"}},
    "required": ["keyword", "secondary", "intent", "article_type", "angle", "why", "priority", "product_id"]}}}, "required": ["items"]}


def planejar(blog: Blog, n: int = 30) -> int:
    """Poe na fila n pautas do nicho, usando as buscas reais ja pesquisadas e distribuindo o produto do ClickBank."""
    dados = dados_do_nicho(blog) or {}
    produtos = read_json(blog.data_dir / "produtos.json", [])
    cb = [p for p in produtos if str(p.get("id", "")).startswith("cb-")]  # principal (curso/guia)
    mw = [p for p in produtos if str(p.get("id", "")).startswith("mw-")]  # complementares (saude, alimentacao, bem-estar)
    todos = cb + mw
    ids = {p["id"] for p in todos}
    fila = read_json(blog.data_dir / "queue.json", [])
    hist = read_json(blog.data_dir / "history.json", [])
    usadas = [q.get("keyword") for q in fila] + [h.get("keyword") for h in hist]
    falta = n - len(fila)
    if falta <= 0:
        return len(fila)
    ex = [{"keyword": e["keyword"], "volume": e.get("volume"), "kd": e.get("kd"), "cpc": e.get("cpc")} for e in dados.get("exemplos", [])]
    extras = dados.get("extras") or {}
    res = llm.structured(
        f"""Blog {blog.url} (idioma {blog.language_code}, pais {blog.country}), nicho "{blog.get('niche')}". Meta: {n} artigos para pedir o AdSense,
que tambem vendem produtos de afiliado.
PRODUTOS (escolha um product_id por pauta): {[{"id": p["id"], "nome": p["name"], "tipo": "principal (curso/guia)" if p["id"].startswith("cb-") else "complementar (suplemento/saude)"} for p in todos] or 'nenhum'}
Regra: use o produto principal na maioria das pautas; use o complementar so nas pautas de saude, alimentacao, digestao, articulacoes, pele ou bem-estar do animal; deixe vazio se nada combinar.
Buscas reais do nicho (volume/mes, dificuldade 0-100, CPC US$; DataForSEO): {ex}
Primeiras pautas sugeridas na pesquisa: {extras.get('primeiros_artigos', [])}
Sazonalidade: {extras.get('sazonal', '')}. Concorrencia: {extras.get('concorrencia_marcas', '')}

Escolha {falta} pautas DIFERENTES entre si (nada de variacoes da mesma palavra, nada parecido com: {usadas[-100:]}):
- ignore buscas que nao sao sobre o nicho (memes, nomes de pessoas/series, assuntos adultos);
- prefira dificuldade baixa e CPC alto; mistura de guias completos, passo a passo, comparativos e listas;
- cerca de 25% com intent review/commercial (comparativos e analises que levam ao produto), o resto informational; todo artigo tera um CTA para o produto, entao ligue o tema ao produto quando fizer sentido;
- palavra-chave natural para um nativo de {blog.country}, no idioma do blog; angle e why em portugues.""",
        SCHEMA, model=blog.model, max_tokens=12000, tag="ativo-lote")
    info = {e["keyword"].lower(): e for e in dados.get("exemplos", [])}
    itens = []
    for it in sorted(res["items"], key=lambda x: x["priority"])[:falta]:
        v = info.get(it["keyword"].lower(), {})
        prod = it.get("product_id") if it.get("product_id") in ids else (cb[0]["id"] if cb else (todos[0]["id"] if todos else None))  # todo artigo leva CTA
        itens.append({**it, "category": blog.get("wp_category") or "", "product_id": prod, "volume": v.get("volume"),
                      "difficulty": v.get("kd"), "cpc": v.get("cpc"), "origem": "ativo-lote", "added_at": now()})
    write_json(blog.data_dir / "queue.json", fila + itens)
    return len(fila) + len(itens)
