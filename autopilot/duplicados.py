"""Junta posts duplicados: mantem o endereco mais antigo com o melhor conteudo, manda as copias
para a lixeira e redireciona (301) os enderecos das copias para o post que ficou."""
from __future__ import annotations

import html
import re
import unicodedata
from typing import Any

from .config import Blog
from .storage import read_json, registrar, write_json
from .wordpress import WordPress

STOP = {"und", "die", "der", "das", "was", "wie", "im", "in", "ihr", "and", "the", "y", "el", "la", "de", "que"}


def _norm(t: str) -> str:
    t = html.unescape(t or "").replace("🔄", "").lower()
    t = unicodedata.normalize("NFKD", t)
    words = [w for w in re.findall(r"[a-z0-9]+", t) if w not in STOP]
    return " ".join(words[:6])  # comeco do titulo identifica o tema


def plano(blog: Blog) -> list[dict[str, Any]]:
    wp = WordPress(blog)
    posts = {p["id"]: p for p in wp.all_posts()}
    pai = {i: i for i in posts}

    def raiz(i):
        while pai[i] != i:
            pai[i] = pai[pai[i]]
            i = pai[i]
        return i

    def unir(a, b):
        if a in pai and b in pai:
            pai[raiz(a)] = raiz(b)
    for h in read_json(blog.data_dir / "history.json", []):  # versao melhorada publicada como post novo
        if h.get("refreshed_post") and h.get("wp_id"):
            unir(h["wp_id"], h["refreshed_post"])
    por_slug: dict[str, int] = {}
    for i, p in posts.items():  # mesmo endereco com -2, -3... = mesmo tema
        base = re.sub(r"-\d+$", "", p.get("slug") or "")
        if base in por_slug:
            unir(i, por_slug[base])
        else:
            por_slug[base] = i
    por_titulo: dict[str, int] = {}
    for i, p in posts.items():
        k = _norm(p["title"]["rendered"])
        if k in por_titulo:
            unir(i, por_titulo[k])
        else:
            por_titulo[k] = i
    grupos: dict[int, list[int]] = {}
    for i in posts:
        grupos.setdefault(raiz(i), []).append(i)
    criado = {h.get("wp_id"): (h.get("created_at") or "", h.get("neuron_score") or 0)
              for h in read_json(blog.data_dir / "history.json", []) if h.get("wp_id")}
    out = []
    for ids in grupos.values():
        if len(ids) < 2:
            continue
        # fica o endereco mais limpo (sem -2, -3...), depois o mais curto e o mais antigo
        manter = min(ids, key=lambda i: (bool(re.search(r"-\d+$", posts[i]["slug"])), len(posts[i]["slug"]), posts[i]["date"]))
        # conteudo: a versao mais nova feita pelo sistema (melhorada), senao a mais recente
        melhor = max(ids, key=lambda i: (criado.get(i, ("", 0))[0], posts[i].get("date", "")))
        ordem = [manter] + [i for i in ids if i != manter]
        out.append({"manter": manter, "manter_url": posts[manter]["link"], "conteudo_de": melhor,
                    "titulo": html.unescape(posts[melhor]["title"]["rendered"]).replace("🔄", "").strip(),
                    "remover": [{"id": i, "url": posts[i]["link"]} for i in ordem[1:]]})
    write_json(blog.data_dir / "duplicados.json", out)
    return out


def aplicar(blog: Blog) -> list[str]:
    wp = WordPress(blog)
    feitos = []
    for g in plano(blog):
        if g["conteudo_de"] != g["manter"]:
            d = wp.get_post(g["conteudo_de"])
            data = {"title": g["titulo"], "content": d["content"]["raw"], "excerpt": d["excerpt"]["raw"],
                    "categories": d.get("categories") or []}
            if d.get("featured_media"):
                data["featured_media"] = d["featured_media"]
            meta = {k: v for k, v in (d.get("meta") or {}).items() if k.startswith(("rank_math_", "_yoast_")) and v}
            if meta:
                data["meta"] = meta
            wp.update_post(g["manter"], data)
        redir = {r["url"]: g["manter_url"] for r in g["remover"]}
        rr = wp.session.post(f"{blog.url}/wp-json/autopilot/v1/redirects", json={"add": redir}, timeout=60)
        if not rr.ok:
            feitos.append(f"PULADO (plugin sem redirecionamento, precisa da 1.8): {g['titulo']}")
            continue
        for r in g["remover"]:
            wp.trash(r["id"])
        feitos.append(f"{g['titulo']}: ficou {g['manter_url']} ; {len(g['remover'])} copia(s) na lixeira com redirecionamento")
    if feitos:
        registrar(blog.data_dir, "duplicados juntados", f"{len(feitos)} grupos de posts repetidos", blog.url, feitos)
    return feitos


def juntar(blog: Blog, pares: list[tuple[int, int]]) -> list[str]:
    """Junta posts escolhidos a dedo: (remover, manter). O que sai vai para a lixeira e redireciona (301) para o que fica."""
    wp = WordPress(blog)
    feitos = []
    for rem, man in pares:
        r, m = wp.get_post(rem), wp.get_post(man)
        rr = wp.session.post(f"{blog.url}/wp-json/autopilot/v1/redirects", json={"add": {r["link"]: m["link"]}}, timeout=60)
        if not rr.ok:
            feitos.append(f"PULADO (redirecionamento falhou {rr.status_code}): {r['link']}")
            continue
        wp.trash(rem)
        feitos.append(f"{html.unescape(m['title']['raw'])}: ficou {m['link']} ; {r['link']} foi para a lixeira e redireciona")
    try:
        wp.session.post(f"{blog.url}/wp-json/autopilot/v1/purge", timeout=60)
    except Exception:  # noqa: BLE001
        pass
    if feitos:
        registrar(blog.data_dir, "duplicados juntados", f"{len(feitos)} posts repetidos juntados", blog.url, feitos)
    return feitos


# ---- mesmo assunto com palavras trocadas ("abnehmen essen" x "essen zum abnehmen") ----
_STOP2 = {"und", "die", "der", "das", "was", "wie", "im", "in", "ihr", "zum", "zur", "mit", "bei", "fur", "fuer", "von", "ein", "eine", "den",
          "dem", "es", "ist", "sind", "oder", "tipps", "ratgeber", "test", "the", "and", "for", "with", "para", "con", "los", "las", "del",
          "que", "una", "por", "les", "des", "pour", "dans", "avec", "jak", "dla", "oraz", "com", "uma", "como", "guide", "best"}


def _toks(t: str) -> set[str]:
    t = unicodedata.normalize("NFKD", html.unescape(t or "").lower())
    return {w[:7] for w in re.findall(r"[a-z0-9]+", t) if w not in _STOP2 and (len(w) > 2 or any(c.isdigit() for c in w))}


def plano_semantico(blog: Blog, limiar: float = 0.6) -> list[dict[str, Any]]:
    """Grupos de artigos publicados sobre a MESMA busca. Fica o que mais aparece/clica no Google (empate: o mais antigo)."""
    if blog.get("tipo") == "local":  # site de servico local: "desentupidora" (servico) e "como desentupir" (passo a passo) sao buscas diferentes
        return []
    wp = WordPress(blog)
    posts = {p["id"]: p for p in wp.all_posts()}
    kw = {h["wp_id"]: h.get("keyword") for h in read_json(blog.data_dir / "history.json", []) if h.get("wp_id")}
    T = {i: _toks(kw.get(i) or html.unescape(p["title"]["rendered"])) for i, p in posts.items()}
    pai = {i: i for i in posts}

    def raiz(i):
        while pai[i] != i:
            pai[i] = pai[pai[i]]
            i = pai[i]
        return i
    ids = sorted(posts)
    for n, a in enumerate(ids):
        for b in ids[n + 1:]:
            A, B = T[a], T[b]
            if not A or not B:
                continue
            if {x for x in A if x.isdigit() or any(c.isdigit() for c in x)} != {x for x in B if x.isdigit() or any(c.isdigit() for c in x)}:
                continue  # modelos/numeros diferentes (BM 27 x HK 55)
            if len(A & B) / len(A | B) >= limiar and len(A & B) >= 1 and (len(A) > 1 or A == B):
                pai[raiz(a)] = raiz(b)
    grupos: dict[int, list[int]] = {}
    for i in posts:
        grupos.setdefault(raiz(i), []).append(i)
    metr: dict[str, tuple[int, int]] = {}
    try:
        from . import seo_data
        svc, prop = seo_data._gsc(), blog.get("gsc_property")
        if svc and prop:
            for r in seo_data._gsc_query(svc, prop, ["page"], days=90, limit=5000, fresco=False):
                metr[r["page"].rstrip("/")] = (r["cliques"], r["impressoes"])
    except Exception:  # noqa: BLE001
        pass
    out = []
    for g in grupos.values():
        if len(g) < 2:
            continue
        def chave(i):
            c, im = metr.get(posts[i]["link"].rstrip("/"), (0, 0))
            return (-c, -im, i)
        g.sort(key=chave)
        man = g[0]
        out.append({"manter": man, "manter_url": posts[man]["link"], "titulo": html.unescape(posts[man]["title"]["rendered"]),
                    "remover": [{"id": i, "url": posts[i]["link"], "titulo": html.unescape(posts[i]["title"]["rendered"]),
                                 "gsc": metr.get(posts[i]["link"].rstrip("/"), (0, 0))} for i in g[1:]],
                    "gsc_manter": metr.get(posts[man]["link"].rstrip("/"), (0, 0))})
    return out


def aplicar_semantico(blog: Blog) -> list[str]:
    pares = [(r["id"], g["manter"]) for g in plano_semantico(blog) for r in g["remover"]]
    return juntar(blog, pares) if pares else ["nada para juntar"]
