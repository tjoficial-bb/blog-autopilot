"""Arruma o WordPress do blog (o que da para fazer pela API, com acesso de administrador):

- comentarios e pings (pingbacks/trackbacks) desligados por padrao e em todos os posts/paginas
- categorias certas no idioma do blog, e cada post publicado na categoria correta
- categoria padrao deixa de ser "Uncategorized"
- relatorio do que precisa ser feito a mao (o que a API nao alcanca)
Nada e apagado.
"""
from __future__ import annotations

import html
from typing import Any

from . import llm
from .config import Blog
from .storage import log, now, write_json
from .wordpress import WordPress, strip_html

CAT_SCHEMA = {
    "type": "object",
    "properties": {
        "categorias": {"type": "array", "items": {"type": "object", "properties": {
            "name": {"type": "string", "description": "nome curto no idioma do blog"},
            "slug": {"type": "string"},
            "description": {"type": "string", "description": "1 frase no idioma do blog (aparece no SEO da categoria)"}},
            "required": ["name", "slug", "description"]},
            "description": "6 a 10 categorias tematicas de saude"},
        "posts": {"type": "array", "items": {"type": "object", "properties": {
            "id": {"type": "integer"}, "categoria": {"type": "string", "description": "name exato de uma das categorias"}},
            "required": ["id", "categoria"]}},
        "padrao": {"type": "string", "description": "categoria padrao para posts novos (name)"},
    },
    "required": ["categorias", "posts", "padrao"],
}


def _all(wp: WordPress, kind: str, status: str = "publish,draft,pending,future,private") -> list[dict[str, Any]]:
    out, page = [], 1
    while True:
        r = wp.session.get(f"{wp.base}/{kind}", params={"per_page": 100, "page": page, "status": status,
                                                       "context": "edit", "_fields": "id,title,content,categories,"
                                                       "comment_status,ping_status,status,link"}, timeout=60)
        if r.status_code == 400:
            break
        r.raise_for_status()
        batch = r.json()
        out += batch
        if len(batch) < 100:
            break
        page += 1
    return out


def run(blog: Blog, apply: bool = True) -> dict[str, Any]:
    wp = WordPress(blog)
    report: dict[str, Any] = {"blog": blog.key, "quando": now(), "feito": [], "manual": []}

    # 1. padroes do site
    s = wp.session.get(f"{wp.base}/settings", timeout=30).json()
    want = {"default_comment_status": "closed", "default_ping_status": "closed"}
    diff = {k: v for k, v in want.items() if s.get(k) != v}
    if diff and apply:
        wp.session.post(f"{wp.base}/settings", json=diff, timeout=30).raise_for_status()
    report["feito"].append(f"Comentarios e pings desligados por padrao ({'ja estava' if not diff else 'alterado'})")

    # 2. comentarios/pings em posts e paginas existentes
    posts = _all(wp, "posts")
    pages = _all(wp, "pages")
    n = 0
    for kind, items in (("posts", posts), ("pages", pages)):
        for p in items:
            if p.get("comment_status") != "closed" or p.get("ping_status") != "closed":
                if apply:
                    wp.session.post(f"{wp.base}/{kind}/{p['id']}", json={"comment_status": "closed",
                                                                          "ping_status": "closed"}, timeout=60)
                n += 1
    report["feito"].append(f"Comentarios/pings fechados em {n} posts e paginas")

    # 3. categorias
    published = [p for p in posts if p.get("status") == "publish"]
    cats = wp.categories()
    inv = [{"id": p["id"], "title": html.unescape(p["title"]["raw"] if isinstance(p["title"], dict) and "raw" in p["title"]
                                                 else p["title"].get("rendered", "")),
            "inicio": strip_html(p["content"].get("raw") or p["content"].get("rendered", ""))[:300]}
           for p in published]
    products = [{"name": p.name, "nicho": getattr(p, "topics", [])[:3]} for p in blog.products]
    plan = llm.structured(
        f"Blog de saude {blog.url} (idioma {blog.language_code}, pais {blog.country}).\n"
        f"Categorias atuais: {[c['name'] for c in cats]}\nPosts publicados: {inv}\nProdutos/nichos que vamos cobrir: {products}\n"
        "Defina 6-10 categorias tematicas claras (boas para SEO e navegacao), atribua cada post a UMA categoria "
        "e escolha a categoria padrao. Nao use 'Uncategorized'/'Allgemein'.",
        CAT_SCHEMA, model=blog.model, max_tokens=6000)
    name_to_id: dict[str, int] = {}
    for c in plan["categorias"]:
        if apply:
            cid = wp.ensure_term("categories", c["name"])
            wp.session.post(f"{wp.base}/categories/{cid}", json={"description": c["description"], "slug": c["slug"]},
                            timeout=30)
            name_to_id[c["name"]] = cid
    report["categorias"] = plan["categorias"]
    moved = 0
    for a in plan["posts"]:
        cid = name_to_id.get(a["categoria"])
        if cid and apply:
            wp.session.post(f"{wp.base}/posts/{a['id']}", json={"categories": [cid]}, timeout=60)
            moved += 1
    report["feito"].append(f"{len(plan['categorias'])} categorias criadas/atualizadas; {moved} posts organizados")
    if apply and plan["padrao"] in name_to_id:
        wp.session.post(f"{wp.base}/settings", json={"default_category": name_to_id[plan["padrao"]]}, timeout=30)
        report["feito"].append(f"Categoria padrao: {plan['padrao']}")
    blog.raw["wp_category_map"] = name_to_id

    # 4. o que a API nao alcanca: verificar e listar
    titles = " ".join(html.unescape(p["title"].get("rendered", "")).lower() for p in pages)
    if blog.language_code == "de" and "impressum" not in titles:
        report["manual"].append("Criar a pagina IMPRESSUM (obrigatoria na Alemanha) e linkar no rodape")
    if not any(w in titles for w in ("datenschutz", "privacy", "confidentialit", "privacidad")):
        report["manual"].append("Criar/linkar a pagina de Politica de Privacidade (Datenschutz/Privacy)")
    sample = [p for p in posts if html.unescape(p["title"].get("rendered", "")).lower() in
              ("hello world!", "hallo welt!", "bonjour tout le monde !", "¡hola, mundo!", "olá, mundo!")]
    if sample:
        report["manual"].append(f"Apagar o post de exemplo 'Hello World' (id {sample[0]['id']})")
    report["manual"] += [
        "Configuracoes > Leitura: DESMARCAR 'Evitar que mecanismos de busca indexem este site'",
        "Configuracoes > Links permanentes: usar 'Nome do post' (/%postname%/)",
        "Configuracoes > Discussao: desmarcar 'Tentar notificar blogs vinculados' (pings de saida)",
    ]
    write_json(blog.data_dir / "wp_setup.json", report)
    log(blog.data_dir, "WordPress arrumado: " + " | ".join(report["feito"]))
    from .storage import registrar
    registrar(blog.data_dir, "site arrumado", "WordPress: categorias, comentarios e pings", blog.url,
              report["feito"] + ["Categorias: " + ", ".join(c["name"] for c in report.get("categorias", []))])
    return report
