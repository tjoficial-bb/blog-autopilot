"""Atualiza artigos ja publicados.

Escolhe o post com mais potencial (Search Console: muitas impressoes e posicao 5-30;
sem Search Console: os mais curtos/antigos), reescreve com o mesmo fluxo dos artigos
novos (NeuronWriter, pesquisa, 2.000+ palavras, imagens, CTAs, SEO para IAs) e salva
como RASCUNHO "🔄 ..." ligado ao post original. No WordPress, o botao
"Aplicar atualizacao" (plugin helper) troca o conteudo do post original sem mudar a URL.
"""
from __future__ import annotations

import html
from typing import Any

from . import llm
from .config import Blog
from .keywords import gsc_queries
from .pipeline import run_one
from .storage import log, read_json
from .wordpress import WordPress, strip_html

KW_SCHEMA = {
    "type": "object",
    "properties": {
        "keyword": {"type": "string", "description": "palavra-chave principal do artigo, no idioma do blog"},
        "product_id": {"type": ["string", "null"]},
    },
    "required": ["keyword", "product_id"],
}


def _norm(url: str) -> str:
    return url.split("#")[0].split("?")[0].rstrip("/").lower()


def candidates(blog: Blog, ignorar_recentes: bool = False) -> list[dict[str, Any]]:
    posts = WordPress(blog, auth=False).all_posts()
    hist = read_json(blog.data_dir / "history.json", [])
    done = {h.get("refreshed_post") for h in hist}
    # artigos que o proprio sistema escreveu nos ultimos 30 dias ja seguem as regras: nao reescreve
    from datetime import datetime, timedelta
    limite = (datetime.now() - timedelta(days=30)).isoformat()
    done |= {h.get("wp_id") for h in hist if not h.get("refreshed_post") and str(h.get("created_at", "")) >= limite}
    recentes = {_norm(h.get("url") or "") for h in hist if not h.get("refreshed_post") and str(h.get("created_at", "")) >= limite}
    gsc = gsc_queries(blog)
    by_page: dict[str, dict[str, Any]] = {}
    for r in gsc:
        d = by_page.setdefault(_norm(r["page"]), {"impressions": 0, "best_query": None, "best_imp": 0, "pos": 0})
        d["impressions"] += r["impressions"]
        if r["impressions"] > d["best_imp"] and 4 <= r["position"] <= 30:
            d.update(best_query=r["query"], best_imp=r["impressions"], pos=r["position"])
    out = []
    for p in posts:
        if not ignorar_recentes and (p["id"] in done or _norm(p["link"]) in recentes or p.get("slug", "") in {
                h.get("slug") for h in hist if str(h.get("created_at", "")) >= limite}):
            continue
        text = strip_html(p.get("content", {}).get("rendered", ""))
        g = by_page.get(_norm(p["link"]), {})
        out.append({
            "id": p["id"], "url": p["link"], "slug": p["slug"],
            "title": html.unescape(p["title"]["rendered"]), "words": len(text.split()),
            "date": p.get("date"), "impressions": g.get("impressions", 0),
            "gsc_keyword": g.get("best_query"),
        })
    # prioridade: artigos que cairam de posicao, depois os que estao na posicao 4-15, depois impressoes no Google e os mais curtos
    try:
        from .quedas import prioridade
        pr = prioridade(blog)
    except Exception:  # noqa: BLE001
        pr = {}
    return sorted(out, key=lambda c: (-pr.get(_norm(c["url"]), 0), -c["impressions"], c["words"]))


def refresh_one(blog: Blog, post_url: str | None = None, dry_run: bool = False,
                publicar: bool | None = None, usar_analise: bool = True,
                palavra: str | None = None, plano_extra: str | None = None) -> dict[str, Any]:
    cands = candidates(blog, ignorar_recentes=bool(post_url))  # pedido a mao: vale mesmo para post recente
    if post_url:
        cands = [c for c in cands if _norm(c["url"]) == _norm(post_url)] or cands[:0]
        if not cands:
            raise RuntimeError(f"Post nao encontrado (ou ja atualizado): {post_url}")
    if not cands:
        raise RuntimeError("Nenhum post para atualizar")
    c = cands[0]
    wp = WordPress(blog, auth=not dry_run)
    raw = wp.get_post(c["id"]) if not dry_run else None
    existing = {
        "id": c["id"], "url": c["url"], "slug": c["slug"], "title": c["title"],
        "html": (raw or {}).get("content", {}).get("raw") or "",
    }
    if not existing["html"]:
        pub = [p for p in WordPress(blog, auth=False).all_posts() if p["id"] == c["id"]]
        existing["html"] = pub[0]["content"]["rendered"] if pub else ""

    keyword, product_id = c.get("gsc_keyword"), None
    products = [{"id": p.id, "name": p.name, "topics": p.topics} for p in blog.products]
    guess = llm.structured(
        f"Artigo: {c['title']} ({c['url']})\nInicio: {strip_html(existing['html'])[:1500]}\n"
        f"Termo do Search Console: {keyword}\nProdutos: {products}\n"
        f"Diga a palavra-chave principal (no idioma {blog.language_code}) e o produto que combina (ou null).",
        KW_SCHEMA, model=blog.model, max_tokens=2000)
    keyword = palavra or keyword or guess["keyword"]
    product_id = guess.get("product_id")
    log(blog.data_dir, f"Atualizando {c['url']} (keyword: {keyword}, {c['words']} palavras hoje)")
    from . import analise
    plano = analise.instrucoes(blog, c["url"]) if usar_analise else None
    if plano_extra:
        plano = (plano + "\n\n" if plano else "") + plano_extra
    if plano:
        log(blog.data_dir, "Usando o plano da analise de concorrentes")
    rep = run_one(blog, keyword=keyword, dry_run=dry_run, product_id=product_id, existing=existing,
                  publicar=publicar, instrucoes=plano)
    if plano and usar_analise and analise.instrucoes(blog, c["url"]):
        analise.marcar_aplicada(blog, c["url"])
    return rep
