"""Refaz as capas dos posts do sistema no novo formato (a prova de corte) e troca a imagem destacada."""
from __future__ import annotations

from . import images, llm
from .config import Blog
from .storage import log, read_json
from .wordpress import WordPress

QUERY_SCHEMA = {"type": "object", "properties": {"queries": {"type": "array", "items": {"type": "string"}}},
                "required": ["queries"], "additionalProperties": False}


def photo_queries(titles: list[str], tema: str = "saude") -> list[str]:
    """Uma busca de foto em ingles por titulo (Haiku, custo quase zero); em lotes de 20."""
    if len(titles) > 20:
        return [q for i in range(0, len(titles), 20) for q in photo_queries(titles[i:i + 20], tema)]
    res = llm.structured(
        f"Para cada titulo de artigo (tema do site: {tema}) abaixo, escreva UMA busca curta em ingles (2 a 4 palavras) para achar "
        "uma foto de banco de imagens que REMETA ao assunto e ao benefício do artigo com uma cena concreta: a situacao de vida que o tema resolve "
        "(dor nas articulacoes -> senior couple walking park; sono -> woman sleeping peacefully bed; hemorroidas -> man relaxing sofa comfortable), "
        "o ingrediente/alimento ou o objeto do guia. Nao precisa mostrar a doenca. A foto precisa ser VIVA e chamativa: cores fortes, luz natural, pessoa com expressao clara ou objeto bem visivel de perto; evite fundos escuros, pretos, cinzas, texturas, paredes e cenas vazias. Nunca paisagem aleatoria ou pasto vazio, partes do corpo clinicas, texto, "
        "diagramas ou remedios de farmacia; animais so em sites de pets (e o animal certo na atividade do tema). Mesma ordem dos titulos.\n\n"
        + "\n".join(f"{i+1}. {t}" for i, t in enumerate(titles)),
        QUERY_SCHEMA, max_tokens=2500, tag="capas")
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
            is_review = product is not None and product.name.lower() in (h.get("h1") or "").lower()
            # a caixa do produto so vai na capa de resenha/comparacao daquele produto; nos demais artigos a capa e so a foto
            # (antes todas as capas mostravam a mesma caixa e a lista de artigos parecia repetida)
            pack = product_media.get_packshot(blog, product, force=True) if (product and is_review) else None
            _, photo = images.escolher_foto(blog.data_dir, q, "large2x")  # foto que o site ainda nao usou
            data = images.make_cover(h.get("h1") or h["keyword"], blog.url, photo, packshot=pack,
                                     label=tr("review" if is_review else "label", blog.language_code))
            m = wp.upload_media(data, f"{h.get('slug') or h['wp_id']}-capa.jpg", alt=h.get("h1") or h["keyword"])
            wp.update_post(h["wp_id"], {"featured_media": m["id"]})
            feitos.append(f"post {h['wp_id']}: capa nova ({q}{', com produto' if pack else ''})")
        except Exception as e:  # noqa: BLE001
            log(blog.data_dir, f"capa {h['wp_id']}: {e}")
            feitos.append(f"post {h['wp_id']}: ERRO {str(e)[:120]}")
    try:  # limpa o cache do site para as listas e a home mostrarem as capas novas
        wp.session.post(f"{blog.url}/wp-json/autopilot/v1/purge", timeout=60)
    except Exception:  # noqa: BLE001
        pass
    from .storage import registrar
    registrar(blog.data_dir, "capas refeitas", f"{len([f for f in feitos if 'ERRO' not in f])} capas no formato novo", blog.url, feitos)
    return feitos


def _sem_capa(wp: WordPress) -> list[dict]:
    """Posts (no ar, rascunho, agendados) que estao sem imagem destacada."""
    out: list[dict] = []
    for page in range(1, 11):
        r = wp.session.get(f"{wp.base}/posts", timeout=60, params={
            "per_page": 100, "page": page, "status": "publish,draft,future,pending", "context": "edit",
            "_fields": "id,slug,title,featured_media,status"})
        if r.status_code == 400:
            break
        r.raise_for_status()
        lote = r.json()
        out += [p for p in lote if not p.get("featured_media")]
        if len(lote) < 100:
            break
    return out


def garantir(blog: Blog) -> list[str]:
    """Todo post precisa de imagem destacada: cria a capa dos que estao sem."""
    from . import product_media  # noqa: F401
    wp = WordPress(blog)
    faltam = _sem_capa(wp)
    if not faltam:
        return ["todos os posts ja tem imagem destacada"]
    titulos = [((p.get("title") or {}).get("raw") or p["slug"].replace("-", " ")) for p in faltam]
    try:
        queries = photo_queries(titulos, blog.get("niche") or ("servico local" if blog.get("tipo") == "local" else "saude"))
    except Exception:  # noqa: BLE001
        queries = [t for t in titulos]
    feitos = []
    for p, t, q in zip(faltam, titulos, queries):
        try:
            _, foto = images.escolher_foto(blog.data_dir, q, "large2x")
            data = images.make_cover(t, blog.url, foto, label="")
            m = wp.upload_media(data, f"{p['slug']}-capa.jpg", alt=t)
            wp.update_post(p["id"], {"featured_media": m["id"]})
            feitos.append(f"post {p['id']}: capa criada")
        except Exception as e:  # noqa: BLE001
            log(blog.data_dir, f"capa faltando {p['id']}: {e}")
            feitos.append(f"post {p['id']}: ERRO {str(e)[:120]}")
    return feitos
