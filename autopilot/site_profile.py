"""Le o blog inteiro pela API do WordPress e gera um 'perfil' do site com o Claude."""
from __future__ import annotations

import html
from typing import Any

from . import llm
from .config import Blog
from .storage import log, now, read_json, write_json
from .wordpress import WordPress, strip_html

PROFILE_SCHEMA = {
    "type": "object",
    "properties": {
        "niche_summary": {"type": "string", "description": "Resumo do nicho e do publico (em portugues)"},
        "audience": {"type": "string"},
        "topic_clusters": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "name": {"type": "string"},
                    "existing_urls": {"type": "array", "items": {"type": "string"}},
                    "product_id": {"type": ["string", "null"],
                                   "description": "id do produto de afiliado que combina, ou null"},
                    "content_gaps": {"type": "array", "items": {"type": "string"},
                                     "description": "Assuntos que faltam neste cluster (no idioma do blog)"},
                },
                "required": ["name", "existing_urls", "product_id", "content_gaps"],
            },
        },
        "style_notes": {"type": "string", "description": "Tom, tamanho, estrutura dos artigos atuais"},
        "issues": {"type": "array", "items": {"type": "string"},
                   "description": "Problemas encontrados (em portugues)"},
        "category_suggestions": {"type": "array", "items": {"type": "string"},
                                 "description": "Categorias recomendadas no idioma do blog"},
    },
    "required": ["niche_summary", "audience", "topic_clusters", "style_notes", "issues",
                 "category_suggestions"],
}


def build_profile(blog: Blog) -> dict[str, Any]:
    wp = WordPress(blog, auth=False)
    posts = wp.all_posts()
    log(blog.data_dir, f"{len(posts)} posts lidos de {blog.url}")

    inventory = []
    for p in posts:
        text = strip_html(p.get("content", {}).get("rendered", ""))
        inventory.append({
            "url": p["link"],
            "title": html.unescape(p["title"]["rendered"]),
            "date": p.get("date"),
            "words": len(text.split()),
            "has_affiliate_link": any(s in p.get("content", {}).get("rendered", "")
                                      for s in ("hop.clickbank", "buygoods", "/go/", "/recommends/")),
            "start": text[:400],
        })

    products = [{"id": pr.id, "name": pr.name, "topics": pr.topics} for pr in blog.products]
    prompt = f"""Analise este blog de afiliados e devolva o perfil.

Blog: {blog.url} | idioma: {blog.language_code} | pais: {blog.country}
Produtos de afiliado configurados: {products}

Inventario dos posts publicados:
{inventory}

Regras:
- Agrupe os posts em clusters de assunto e diga qual produto combina com cada cluster.
- Em content_gaps, sugira de 5 a 10 assuntos que faltam por cluster, com intencao comercial
  ou informacional que leve ao produto (ex.: "X Erfahrungen", "X vs Y", "X Wirkung").
- Em issues, aponte problemas de SEO/conversao/confianca (falta de categorias, de autor,
  de aviso medico, de links de afiliado, canibalizacao, artigos curtos etc.).
"""
    profile = llm.structured(prompt, PROFILE_SCHEMA, model=blog.model, max_tokens=24000)
    profile["generated_at"] = now()
    profile["posts"] = [{"url": i["url"], "title": i["title"]} for i in inventory]
    write_json(blog.data_dir / "profile.json", profile)
    log(blog.data_dir, "Perfil do site salvo em profile.json")
    return profile


def load_profile(blog: Blog) -> dict[str, Any]:
    profile = read_json(blog.data_dir / "profile.json", None)
    if profile is None:
        profile = build_profile(blog)
    return profile
