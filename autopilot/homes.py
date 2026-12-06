"""Pagina principal (home) de cada area: 'portal' (infoprodutos), 'vitrine' (marketplace) e 'landing' (aluguel).
Monta a home com os posts publicados do site e define como pagina inicial do WordPress."""
from __future__ import annotations

import html as _h
import re

from . import layouts, llm
from .areas import AREAS, area
from .config import Blog
from .storage import log, read_json, registrar, write_json
from .wordpress import WordPress

ESQ = {"type": "object", "additionalProperties": False,
       "properties": {"kicker": {"type": "string"}, "titulo": {"type": "string"}, "subtitulo": {"type": "string"},
                      "selos": {"type": "array", "items": {"type": "string"}}, "passos": {"type": "array", "items": {"type": "string"}},
                      "seo_titulo": {"type": "string"}, "seo_descricao": {"type": "string"}},
       "required": ["kicker", "titulo", "subtitulo", "selos", "passos", "seo_titulo", "seo_descricao"]}


def _limpa(t: str) -> str:
    return _h.unescape(re.sub(r"<[^>]+>", "", t or "")).strip()


def _posts(wp: WordPress, blog: Blog, n: int = 13) -> list[dict]:
    r = wp.session.get(f"{blog.url}/wp-json/wp/v2/posts", params={"per_page": n, "_embed": "wp:featuredmedia,wp:term", "status": "publish"}, timeout=90)
    r.raise_for_status()
    out = []
    for p in r.json():
        emb = p.get("_embedded") or {}
        img = ""
        fm = emb.get("wp:featuredmedia") or []
        if fm and isinstance(fm[0], dict):
            tam = (fm[0].get("media_details") or {}).get("sizes") or {}
            img = (tam.get("medium_large") or tam.get("large") or {}).get("source_url") or fm[0].get("source_url") or ""
        cats = [t for grupo in (emb.get("wp:term") or []) for t in grupo if isinstance(t, dict) and t.get("taxonomy") == "category"]
        cat = next((c.get("name") for c in cats if (c.get("slug") or "") not in ("uncategorized", "sem-categoria", "allgemein", "sin-categoria")), "")
        resumo = _limpa((p.get("excerpt") or {}).get("rendered", ""))
        out.append({"titulo": _limpa(p["title"]["rendered"]), "resumo": resumo[:180], "link": p["link"], "img": img, "categoria": _h.unescape(cat or "")})
    return out


def _temas(wp: WordPress, blog: Blog) -> list[dict]:
    r = wp.session.get(f"{blog.url}/wp-json/wp/v2/categories", params={"per_page": 30, "orderby": "count", "order": "desc", "hide_empty": True}, timeout=60)
    if not r.ok:
        return []
    return [{"nome": _h.unescape(c["name"]), "link": c["link"]} for c in r.json()
            if c.get("count") and c.get("slug") not in ("uncategorized", "sem-categoria", "allgemein", "sin-categoria")][:12]


def criar_home(blog: Blog, modelo: str = "") -> str:
    ar = area(blog)
    if ar == "aluguel":
        from .aluguel import criar_landing
        criar_landing(blog)
        return "Página principal (landing) do site de aluguel atualizada"
    modelo = modelo or AREAS[ar]["modelos"]["home"][0]
    if modelo not in AREAS[ar]["modelos"]["home"]:
        raise RuntimeError(f"O modelo '{modelo}' não é de {AREAS[ar]['nome']}")
    wp = WordPress(blog)
    posts, temas = _posts(wp, blog), _temas(wp, blog)
    if not posts:
        raise RuntimeError("O site ainda não tem posts publicados para montar a home")
    tipo = "guias de compra de produtos (marketplace)" if modelo == "vitrine" else "conteúdo e reviews honestas de infoprodutos"
    d = llm.structured(
        f"Site {blog.url} ({blog.get('niche') or ''}), idioma {blog.language_code}, pais {blog.country}. Tipo: {tipo}.\n"
        f"Titulos dos artigos: {[p['titulo'] for p in posts]}\nTemas: {[t['nome'] for t in temas]}\n"
        "Escreva no idioma do site os textos da pagina inicial: kicker (2-4 palavras), titulo forte (ate 70 caracteres) que diga "
        "o que o leitor encontra, subtitulo (1 frase), 3 selos de confianca curtos (ex.: independente, fontes citadas, atualizado), "
        "3 passos de como o site trabalha/escolhe, seo_titulo (ate 60) e seo_descricao (ate 155). Nada de promessa exagerada.",
        ESQ, model=blog.model, max_tokens=1500, tag="home")
    d.update({"posts": posts, "temas": temas})
    conteudo = "<!-- wp:html -->" + layouts.home(modelo, blog.language_code, d) + "<!-- /wp:html -->"
    pref_path = blog.data_dir / "preferencias.json"
    pref = read_json(pref_path, {})
    corpo = {"title": d["seo_titulo"] or blog.get("site_name") or "Home", "content": conteudo, "status": "publish",
             "meta": {"rank_math_title": d["seo_titulo"], "rank_math_description": d["seo_descricao"]}}
    pid = pref.get("home_page_id")
    r = None
    if pid:
        r = wp.session.post(f"{blog.url}/wp-json/wp/v2/pages/{pid}", json=corpo, timeout=90)
    if not pid or not r.ok:
        r = wp.session.post(f"{blog.url}/wp-json/wp/v2/pages", json={**corpo, "slug": "home"}, timeout=90)
        r.raise_for_status()
        pid = r.json()["id"]
    # posts continuam com lista propria em /blog (se o tema precisar)
    s = wp.session.post(f"{blog.url}/wp-json/wp/v2/settings", json={"show_on_front": "page", "page_on_front": pid}, timeout=60)
    if not s.ok:
        log(blog.data_dir, f"home: nao consegui definir a pagina inicial: {s.text[:200]}")
    pref.update({"home_page_id": pid, "layout_home": modelo})
    # landing de aluguel esquecida num site que nao e de aluguel (aconteceu no brasmed.de): tira do ar
    velha = pref.pop("landing_page_id", None)
    if velha and int(velha) != int(pid):
        try:
            wp.session.post(f"{blog.url}/wp-json/wp/v2/pages/{velha}", json={"status": "draft"}, timeout=60)
        except Exception:  # noqa: BLE001
            pass
    write_json(pref_path, pref)
    try:
        wp.session.post(f"{blog.url}/wp-json/autopilot/v1/purge", timeout=60)
    except Exception:  # noqa: BLE001
        pass
    registrar(blog.data_dir, "site ajustado", f"Página principal no modelo {layouts.MODELOS[modelo]['nome']}", blog.url,
              [f"Home nova com {len(posts)} artigos e {len(temas)} temas"])
    return f"Home '{layouts.MODELOS[modelo]['nome']}' publicada com {len(posts)} artigos (página {pid})"
