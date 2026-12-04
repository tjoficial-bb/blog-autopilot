"""Leva o Google dos posts que ele ja indexou para os posts novos: bloco 'Mehr zum Thema' com links relacionados."""
from __future__ import annotations

import html
import re

from . import llm
from .config import Blog
from .storage import read_json, registrar
from .wordpress import WordPress

TITULO = {"de": "Mehr zum Thema", "en": "Related articles", "es": "Más sobre el tema", "fr": "À lire aussi"}
SCHEMA = {"type": "object", "properties": {"escolhas": {"type": "array", "items": {"type": "object", "properties": {
    "origem": {"type": "integer"}, "destinos": {"type": "array", "items": {"type": "integer"}}},
    "required": ["origem", "destinos"], "additionalProperties": False}}}, "required": ["escolhas"], "additionalProperties": False}


def run(blog: Blog, max_links: int = 5) -> list[str]:
    wp = WordPress(blog)
    posts = wp.all_posts()
    seo = read_json(blog.data_dir / "seo.json", {})
    indexados = {i["url"].rstrip("/") for i in (seo.get("indexacao") or {}).get("inspecao", []) if i.get("veredito") == "PASS"}
    origens = [p for p in posts if p["link"].rstrip("/") in indexados]
    if not origens:
        return ["Nenhum post indexado pelo Google ainda (rode 'Atualizar dados do Google')"]
    lista = [{"i": i, "t": html.unescape(p["title"]["rendered"])} for i, p in enumerate(posts)]
    res = llm.structured(
        "Posts de um site:\n" + "\n".join(f"{x['i']}. {x['t']}" for x in lista) +
        "\n\nPara cada post de ORIGEM abaixo, escolha ate " + str(max_links) + " outros posts da lista sobre temas "
        "relacionados (que um leitor desse post gostaria de ler). Nunca o proprio post.\nORIGENS: " +
        ", ".join(str(posts.index(o)) for o in origens), SCHEMA, max_tokens=2000, tag="links-internos")
    feitos = []
    tit = TITULO.get(blog.language_code, "Mehr zum Thema")
    for e in res.get("escolhas", []):
        if not 0 <= e["origem"] < len(posts):
            continue
        o = posts[e["origem"]]
        dest = [posts[d] for d in e["destinos"] if 0 <= d < len(posts) and d != e["origem"]][:max_links]
        if not dest:
            continue
        raw = wp.get_post(o["id"])["content"]["raw"]
        raw = re.sub(r'<div class="bap-related".*?</div>\s*', "", raw, flags=re.S)  # troca o bloco antigo
        bloco = (f'<div class="bap-related" style="background:#f5f5f4;border-radius:12px;padding:16px 20px;margin:28px 0">'
                 f'<p style="font-weight:700;margin:0 0 8px">{tit}</p><ul style="margin:0;padding-left:20px">' +
                 "".join(f'<li><a href="{d["link"]}">{html.escape(html.unescape(d["title"]["rendered"]))}</a></li>' for d in dest) +
                 "</ul></div>")
        # antes do FAQ/fontes se houver, senao no fim
        m = re.search(r'<(?:h2|div)[^>]*>(?:\s*)(?:Häufige Fragen|FAQ|Quellen|Preguntas frecuentes|Sources|Perguntas frequentes|Fontes|Fuentes)', raw)
        novo = raw[:m.start()] + bloco + raw[m.start():] if m else raw + bloco
        wp.update_post(o["id"], {"content": novo})
        feitos.append(f"{html.unescape(o['title']['rendered'])}: {len(dest)} links para posts relacionados")
    registrar(blog.data_dir, "links internos", f"{len(feitos)} posts indexados agora levam aos posts novos", blog.url, feitos)
    return feitos
