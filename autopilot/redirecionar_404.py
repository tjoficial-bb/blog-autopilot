"""Enderecos antigos que o Google/visitantes ainda pedem e dao 404: redireciona (301) para o artigo vivo mais parecido."""
from __future__ import annotations

import re

from .storage import read_json, write_json
from .wordpress import WordPress

_STOP = {"der", "die", "das", "und", "was", "wie", "the", "and", "for", "les", "des", "pour", "los", "las", "para", "que", "com", "uma", "de", "em", "do", "da"}


def _tk(s: str) -> set[str]:
    return {w[:6] for w in re.findall(r"[^\W_]+", s.lower()) if len(w) > 2 and w not in _STOP}


def rodar(blog, aplicar: bool = True, minimo_n: int = 2) -> str:
    saude = read_json(blog.data_dir / "seo_saude.json", {})
    top = saude.get("top_404") or {}
    wp = WordPress(blog)
    posts = wp.all_posts()
    vivos = [(p["link"], _tk((p.get("slug") or "").replace("-", " "))) for p in posts]
    slugs_vivos = {p.get("slug") for p in posts}
    add, sem = {}, []
    base = blog.url.rstrip("/")
    for path, v in top.items():
        if v.get("n", 0) < minimo_n:
            continue
        m = re.fullmatch(r"/([a-z0-9\u00c0-\u017f%-]{12,})/?", path.lower())
        if not m or m.group(1) in slugs_vivos or "sitemap" in path or path.startswith("/ig_") or "feed" in path:
            continue
        tk = _tk(m.group(1).replace("-", " "))
        if not tk:
            continue
        melhor = max(vivos, key=lambda x: len(tk & x[1]) / max(1, len(tk | x[1])), default=None)
        sc = len(tk & melhor[1]) / max(1, len(tk | melhor[1])) if melhor else 0
        if melhor and sc >= (0.2 if "fr" in blog.key.split("_")[-1:] else 0.34):
            add[base + path] = melhor[0]
        else:
            sem.append(path)
    if aplicar and add:
        r = wp.session.post(f"{base}/wp-json/autopilot/v1/redirects", json={"add": add}, timeout=60)
        if not r.ok:
            return f"erro {r.status_code} ao gravar redirecionamentos"
    write_json(blog.data_dir / "redirects_404.json", {"redirecionados": add, "sem_destino": sem})
    return f"{len(add)} redirecionados" + (" | sem destino: " + ", ".join(sem[:6]) if sem else "") + (" | " + "; ".join(f"{k.replace(base,'')} -> {v.replace(base,'')}" for k, v in list(add.items())[:6]) if add else "")
