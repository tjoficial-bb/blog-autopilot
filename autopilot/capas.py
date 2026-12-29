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


def _tem_caixa_no_circulo(data: bytes) -> bool:
    """Capa no formato antigo: caixa do produto num circulo claro no centro (aparece igual em varios artigos)."""
    import io
    from PIL import Image
    try:
        im = Image.open(io.BytesIO(data)).convert("RGB").resize((images.W, images.H))
    except Exception:  # noqa: BLE001
        return False
    cx, cy = images.W // 2, 300
    pts = [im.getpixel(q) for q in ((cx - 165, cy), (cx + 165, cy), (cx, cy - 165), (cx - 115, cy - 115), (cx + 115, cy - 115), (cx - 115, cy + 115), (cx + 115, cy + 115))]
    for _, cream in images.PALETAS:
        if all(max(abs(a - b) for a, b in zip(px, cream)) <= 24 for px in pts):
            fora = im.getpixel((cx + 262, cy))  # logo fora do circulo: precisa ser diferente do creme (senao e foto clara)
            return max(abs(a - b) for a, b in zip(fora, cream)) > 20
    return False


def repetidas(blog: Blog, limite: int = 60) -> list[str]:
    """Acha capas com a mesma caixa de produto no circulo (formato antigo) em posts que NAO sao resenha do produto
    e troca por capa nova com foto + assunto, como os artigos novos."""
    import requests
    from .pipeline import tr
    wp = WordPress(blog)
    posts = []
    for pg in range(1, 30):
        r = wp.session.get(f"{wp.base}/posts", params={"per_page": 100, "page": pg, "status": "publish",
                           "_fields": "id,slug,title,featured_media"}, timeout=60)
        if not r.ok:
            break
        posts += r.json()
        if len(r.json()) < 100:
            break
    midia: dict[int, str] = {}
    for pg in range(1, 30):
        r = wp.session.get(f"{wp.base}/media", params={"per_page": 100, "page": pg, "_fields": "id,source_url"}, timeout=60)
        if r.status_code == 400 or not r.ok:
            break
        lote = r.json()
        midia.update({m["id"]: m["source_url"] for m in lote})
        if len(lote) < 100:
            break
    nomes = [p.name.lower().split(" (")[0].strip() for p in blog.products if len(p.name) > 3]
    achados = []
    amostras: list = []
    for p in posts:
        titulo = p["title"]["rendered"]
        url = midia.get(p.get("featured_media") or 0)
        if not url:
            continue
        try:
            data = requests.get(url, timeout=40).content
        except Exception:  # noqa: BLE001
            continue
        if _tem_caixa_no_circulo(data) or ("-capa" in url.rsplit("/", 1)[-1] and "-capa-foto" not in url):
            achados.append(p)
        elif len(amostras) < 6:
            import io as _io
            from PIL import Image as _I
            _im = _I.open(_io.BytesIO(data)).convert("RGB")
            amostras.append((p["slug"][:30], url.rsplit("/", 1)[-1], _im.size, _im.getpixel((_im.width // 2 - 190 * _im.width // 1200, 300 * _im.height // 675)), _im.getpixel((_im.width // 2, 40))))
    # a caixa so fica na capa mais antiga de cada produto (a resenha principal); as outras ganham foto + assunto
    vistos: set[str] = set()
    manter = []
    for p in sorted(achados, key=lambda x: x["id"]):
        tl = p["title"]["rendered"].lower()
        prod = next((n for n in nomes if n in tl), "")
        if prod and prod not in vistos:
            vistos.add(prod)
            manter.append(p["id"])
    achados = [p for p in achados if p["id"] not in manter]
    if not achados:
        return [f"nenhuma capa com caixa de produto repetida (posts {len(posts)}, midias {len(midia)}, "
                f"amostras {amostras})"]
    import html as _h
    lote = achados[:limite]
    tits = [_h.unescape(p["title"]["rendered"]) for p in lote]
    tema = blog.get("niche") or ("servico local" if blog.get("tipo") == "local" else "saude")
    queries = [photo_queries([t], tema)[0] for t in tits]  # um por vez: evita foto trocada entre artigos
    feitos = [f"{len(achados)} capas com caixa repetida; refazendo {len(lote)}"]
    for p, t, q in zip(lote, tits, queries):
        try:
            _, foto = images.escolher_foto(blog.data_dir, q, "large2x")
            data = images.make_cover(t, blog.url, foto, label=tr("label", blog.language_code))
            m = wp.upload_media(data, f"{p['slug']}-capa-foto.jpg", alt=t)
            wp.update_post(p["id"], {"featured_media": m["id"]})
            feitos.append(f"{p['slug']}: capa nova ({q})")
        except Exception as e:  # noqa: BLE001
            feitos.append(f"{p['slug']}: ERRO {str(e)[:100]}")
    try:
        wp.session.post(f"{blog.url}/wp-json/autopilot/v1/purge", timeout=60)
    except Exception:  # noqa: BLE001
        pass
    from .storage import registrar
    registrar(blog.data_dir, "capas repetidas", f"{len(lote)} capas trocadas (caixa de produto repetida)", blog.url, feitos[:12])
    return feitos


def run(blog: Blog, so: str = "") -> list[str]:
    if so == "repetidas":
        return repetidas(blog)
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
