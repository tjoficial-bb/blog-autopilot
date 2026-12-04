"""Refaz as capas dos posts do sistema no novo formato (a prova de corte) e troca a imagem destacada."""
from __future__ import annotations

from . import images, llm
from .config import Blog
from .storage import log, read_json
from .wordpress import WordPress

QUERY_SCHEMA = {"type": "object", "properties": {"queries": {"type": "array", "items": {"type": "string"}}},
                "required": ["queries"], "additionalProperties": False}


def photo_queries(titles: list[str], tema: str = "saude") -> list[str]:
    """Uma busca de foto em ingles por titulo (Haiku, custo quase zero)."""
    res = llm.structured(
        f"Para cada titulo de artigo (tema do site: {tema}) abaixo, escreva UMA busca curta em ingles (2 a 4 palavras) para achar "
        "uma foto de banco de imagens bonita e que mostre exatamente o assunto do titulo: pessoas trabalhando, objetos concretos, o lugar certo da casa. "
        "Nunca animais. Nada de texto, diagramas ou remedios de farmacia. Mesma ordem dos titulos.\n\n"
        + "\n".join(f"{i+1}. {t}" for i, t in enumerate(titles)),
        QUERY_SCHEMA, max_tokens=1000, tag="capas")
    q = res.get("queries") or []
    return [q[i] if i < len(q) else titles[i] for i in range(len(titles))]


def run(blog: Blog, so: str = "") -> list[str]:
    from .pipeline import tr
    from . import product_media
    wp = WordPress(blog)
    hist = [h for h in read_json(blog.data_dir / "history.json", []) if h.get("wp_id")]
    if so:  # so alguns posts: slugs ou urls separados por ;
        alvo = {x.strip().rstrip("/").split("/")[-1] for x in so.split(";") if x.strip()}
        hist = [h for h in hist if (h.get("slug") or "") in alvo]
    if not hist:
        return ["Nenhum post do sistema"]
    prods = {p.id: p for p in blog.products}
    queries = photo_queries([h.get("h1") or h["keyword"] for h in hist], blog.get("niche") or ("servico local" if blog.get("tipo") == "local" else "saude"))
    feitos = []
    for h, q in zip(hist, queries):
        try:
            product = prods.get(h.get("product"))
            pack = product_media.get_packshot(blog, product, force=True) if product else None
            fotos = images.pexels_search(q, 1)
            photo = images.download(fotos[0]["src"]["large2x"]) if fotos else None
            is_review = product is not None and product.name.lower() in (h.get("h1") or "").lower()
            data = images.make_cover(h.get("h1") or h["keyword"], blog.url, photo, packshot=pack,
                                     label=tr("review" if is_review else "label", blog.language_code))
            m = wp.upload_media(data, f"{h.get('slug') or h['wp_id']}-capa.jpg", alt=h.get("h1") or h["keyword"])
            wp.update_post(h["wp_id"], {"featured_media": m["id"]})
            feitos.append(f"post {h['wp_id']}: capa nova ({q}{', com produto' if pack else ''})")
        except Exception as e:  # noqa: BLE001
            log(blog.data_dir, f"capa {h['wp_id']}: {e}")
            feitos.append(f"post {h['wp_id']}: ERRO {str(e)[:120]}")
    from .storage import registrar
    registrar(blog.data_dir, "capas refeitas", f"{len([f for f in feitos if 'ERRO' not in f])} capas no formato novo", blog.url, feitos)
    return feitos
