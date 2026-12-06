"""Fotos repetidas: acha a mesma imagem em posts diferentes (hash do arquivo) e troca as repetidas por fotos novas."""
from __future__ import annotations

import hashlib
import html as h
import re
from typing import Any

from . import images
from .config import Blog
from .storage import read_json, registrar, write_json
from .wordpress import WordPress

FIG = re.compile(r'<img[^>]+src="([^"]+)"[^>]*?alt="([^"]*)"', re.I)


def _posts(wp: WordPress) -> list[dict[str, Any]]:
    out, pag = [], 1
    while True:
        r = wp.session.get(f"{wp.base}/posts", params={"per_page": 50, "page": pag, "status": "publish", "context": "edit",
                                                        "orderby": "date", "order": "asc", "_fields": "id,slug,content"}, timeout=90)
        if not r.ok or not r.json():
            break
        out += r.json()
        if len(r.json()) < 50:
            break
        pag += 1
    return out


def reparar(blog: Blog, trocar: bool = True) -> list[str]:
    wp = WordPress(blog)
    posts = _posts(wp)
    vistos: dict[str, tuple[int, str]] = {}
    dups: list[tuple[dict[str, Any], str, str, str]] = []
    cache: dict[str, str] = {}
    for p in posts:
        raw = (p.get("content") or {}).get("raw") or ""
        for url, alt in FIG.findall(raw):
            if "-cover" in url or not re.search(r"-\d\.(jpe?g|png|webp)", url):
                continue  # so as fotos do corpo (a capa leva o titulo por cima)
            if url not in cache:
                d = images.download(url)
                cache[url] = hashlib.md5(d).hexdigest() if d else ""
            md = cache[url]
            if not md:
                continue
            if md in vistos and vistos[md][0] != p["id"] or (md in vistos and vistos[md][1] != url):
                dups.append((p, url, h.unescape(alt), md))
            else:
                vistos[md] = (p["id"], url)
    # registra tudo o que ja esta em uso para as proximas escolhas nao repetirem
    arq = blog.data_dir / "fotos_usadas.json"
    reg = read_json(arq, {"ids": [], "md5": []})
    reg["md5"] = sorted(set(reg.get("md5", [])) | {m for m in cache.values() if m})
    write_json(arq, reg)
    out = [f"{len(posts)} posts, {len(cache)} fotos no corpo, {len(dups)} repetidas"]
    if not trocar:
        return out + [f"repetida em post {p['slug']}: {u.split('/')[-1]}" for p, u, _, _ in dups]
    por_post: dict[int, dict[str, Any]] = {}
    for p, url, alt, md in dups:
        novo, data = images.escolher_foto(blog.data_dir, alt or p["slug"].replace("-", " "))
        if not data:
            out.append(f"sem foto nova para {p['slug']} ({alt[:40]})")
            continue
        nome = f"{p['slug']}-r{abs(hash(url)) % 1000}.jpg"
        m = wp.upload_media(data, nome, alt=alt, caption="")
        e = por_post.setdefault(p["id"], {"slug": p["slug"], "raw": (p["content"] or {}).get("raw", ""), "n": 0})
        e["raw"] = e["raw"].replace(url, m.get("source_url", url))
        e["n"] += 1
    for pid, e in por_post.items():
        r = wp.session.post(f"{wp.base}/posts/{pid}", json={"content": e["raw"]}, timeout=120)
        out.append(f"{e['slug']}: {e['n']} foto(s) trocada(s)" if r.ok else f"{e['slug']}: falhou {r.status_code}")
    if por_post:
        registrar(blog.data_dir, "fotos repetidas trocadas", f"{sum(e['n'] for e in por_post.values())} fotos", blog.url, out)
    return out
