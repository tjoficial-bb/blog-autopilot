"""Rascunhos esperando aprovacao: listar para o painel e aprovar (publicar ou aplicar a versao melhorada)."""
from __future__ import annotations

from datetime import datetime

from .config import Blog
from .storage import read_json, registrar, write_json
from .wordpress import WordPress

SEO_KEYS = ("rank_math_title", "rank_math_description", "rank_math_focus_keyword",
            "_yoast_wpseo_title", "_yoast_wpseo_metadesc", "_yoast_wpseo_focuskw")


def _replaces_map(blog: Blog) -> dict[int, dict]:
    """wp_id do rascunho -> item do historico (sabe qual post antigo ele substitui)."""
    return {h["wp_id"]: h for h in read_json(blog.data_dir / "history.json", []) if h.get("wp_id")}


def listar(blog: Blog) -> list[dict]:
    wp = WordPress(blog)
    hist = _replaces_map(blog)
    out = []
    for d in wp.drafts():
        h = hist.get(d["id"], {})
        rep = h.get("refreshed_post") or (d.get("meta") or {}).get("_bap_replaces") or None
        out.append({
            "id": d["id"],
            "titulo": (d.get("title") or {}).get("raw") or (d.get("title") or {}).get("rendered", ""),
            "preview": f"{blog.url}/?p={d['id']}&preview=true",
            "editar": f"{blog.url}/wp-admin/post.php?post={d['id']}&action=edit",
            "modificado": d.get("modified"),
            "substitui": rep,
            "keyword": h.get("keyword"),
            "nota": h.get("neuron_score"),
            "palavras": h.get("words"),
            "do_sistema": bool(h),
        })
    write_json(blog.data_dir / "rascunhos.json", {"atualizado": datetime.now().isoformat(timespec="seconds"), "itens": out})
    return out


def aprovar(blog: Blog, ids: list[int], registrar_feito: bool = True) -> list[str]:
    wp = WordPress(blog)
    hist = _replaces_map(blog)
    feitos = []
    for pid in ids:
        d = wp.get_post(pid)
        rep = (hist.get(pid) or {}).get("refreshed_post") or (d.get("meta") or {}).get("_bap_replaces")
        if rep:
            # versao melhorada: copia para o post original (mantem o endereco/URL e o historico de SEO)
            data = {"title": d["title"]["raw"].replace("🔄", "").strip(), "content": d["content"]["raw"], "excerpt": d["excerpt"]["raw"],
                    "categories": d.get("categories") or [], "comment_status": "closed", "ping_status": "closed"}
            if d.get("featured_media"):
                data["featured_media"] = d["featured_media"]
            meta = {k: v for k, v in (d.get("meta") or {}).items() if k in SEO_KEYS and v}
            if meta:
                data["meta"] = meta
            orig = wp.update_post(int(rep), data)
            wp.trash(pid)
            feitos.append(f"Post {rep} atualizado com a versao nova ({orig.get('link')}); rascunho {pid} foi para a lixeira")
            if registrar_feito:
                registrar(blog.data_dir, "melhoria aprovada e no ar", data["title"], orig.get("link"),
                          (hist.get(pid) or {}).get("mudancas") or [])
        else:
            post = wp.update_post(pid, {"status": "publish"})
            feitos.append(f"Publicado: {post.get('link')}")
            if registrar_feito:
                registrar(blog.data_dir, "artigo aprovado e publicado", (post.get("title") or {}).get("raw") or str(pid),
                          post.get("link"), (hist.get(pid) or {}).get("mudancas") or [])
    hs = read_json(blog.data_dir / "history.json", [])
    for h in hs:
        if h.get("wp_id") in ids:
            h["status"] = "publish"
            h["aprovado_em"] = datetime.now().isoformat(timespec="seconds")
    write_json(blog.data_dir / "history.json", hs)
    listar(blog)
    try:  # avisa o Google que ha conteudo novo (Bing/ChatGPT sao avisados pelo plugin ao publicar)
        from .seo_data import enviar_sitemap
        feitos += enviar_sitemap(blog)
    except Exception:  # noqa: BLE001
        pass
    return feitos


def limpar_titulos(blog: Blog) -> list[str]:
    """Tira o simbolo 🔄 (marca de rascunho de melhoria) de posts que ja estao no ar."""
    wp = WordPress(blog)
    feitos = []
    for p in wp.all_posts():
        t = (p.get("title") or {}).get("rendered", "")
        if "🔄" in t or "&#x1f504;" in t.lower():
            r = wp.session.get(f"{wp.base}/posts/{p['id']}", params={"context": "edit", "_fields": "title"}, timeout=60).json()
            novo = (r.get("title") or {}).get("raw", "").replace("🔄", "").strip()
            if novo:
                wp.update_post(p["id"], {"title": novo})
                feitos.append(f"Titulo corrigido: {novo}")
    if feitos:
        registrar(blog.data_dir, "site ajustado", f"{len(feitos)} titulos sem o simbolo 🔄", blog.url, feitos)
    return feitos


def aprovar_todos(blog: Blog) -> list[str]:
    """Aprova tudo de uma vez. Quando ha varias versoes melhoradas do MESMO post, aplica so a melhor
    (do sistema, maior nota, mais nova) e manda as outras para a lixeira, para nao sobrescrever uma com a outra."""
    itens = listar(blog)
    wp = WordPress(blog)
    grupos: dict = {}
    novos = []
    for it in itens:
        if it.get("substitui"):
            grupos.setdefault(str(it["substitui"]), []).append(it)
        else:
            novos.append(it["id"])
    aplicar, sobras = [], []
    for lst in grupos.values():
        lst.sort(key=lambda x: (x.get("do_sistema"), x.get("nota") or 0, x["id"]), reverse=True)
        aplicar.append(lst[0]["id"])
        sobras += [x["id"] for x in lst[1:]]
    feitos = []
    for pid in sobras:
        try:
            wp.trash(pid)
            feitos.append(f"Rascunho {pid} era outra versao do mesmo post: foi para a lixeira")
        except Exception as e:  # noqa: BLE001
            feitos.append(f"Rascunho {pid}: nao consegui apagar ({e})")
    if aplicar or novos:
        feitos += aprovar(blog, aplicar + novos)
    else:
        listar(blog)
    return feitos
