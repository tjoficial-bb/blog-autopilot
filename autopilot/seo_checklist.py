"""Checklist de SEO (inspirado nos checklists do claude-seo, MIT) aplicado a uma amostra de paginas ao vivo de cada site."""
from __future__ import annotations

import json
import re

import requests

from .wordpress import WordPress

UA = {"User-Agent": "Mozilla/5.0 (compatible; BlogAutopilotAudit/1.0)"}


def _tipos(html: str) -> set[str]:
    out: set[str] = set()
    for m in re.finditer(r'<script[^>]+application/ld\+json[^>]*>(.*?)</script>', html, re.S | re.I):
        try:
            d = json.loads(m.group(1))
        except Exception:  # noqa: BLE001
            out.add("JSON-INVALIDO")
            continue
        for n in (d if isinstance(d, list) else d.get("@graph", [d]) if isinstance(d, dict) else []):
            t = n.get("@type") if isinstance(n, dict) else None
            for x in (t if isinstance(t, list) else [t]):
                if x:
                    out.add(str(x))
    return out


def checar(url: str) -> dict:
    r = requests.get(url, timeout=40, headers=UA)
    h = r.text
    g = lambda p, f=re.I | re.S: (re.search(p, h, f) or [None, ""])[1]  # noqa: E731
    title = re.sub(r"\s+", " ", g(r"<title[^>]*>(.*?)</title>")).strip()
    desc = g(r'<meta[^>]+name=["\']description["\'][^>]+content=["\'](.*?)["\']') or g(r'<meta[^>]+content=["\'](.*?)["\'][^>]+name=["\']description["\']')
    imgs = re.findall(r"<img\b[^>]*>", h, re.I)
    sem_alt = [i for i in imgs if not re.search(r'\balt=["\'][^"\']+["\']', i, re.I)]
    p: list[str] = []
    if r.status_code != 200:
        p.append(f"HTTP {r.status_code}")
    if not (20 <= len(title) <= 65):
        p.append(f"title {len(title)} car.")
    if not desc:
        p.append("sem meta description")
    elif not (70 <= len(desc) <= 165):
        p.append(f"meta description {len(desc)} car.")
    nh1 = len(re.findall(r"<h1\b", h, re.I))
    if nh1 != 1:
        p.append(f"{nh1} H1")
    if not re.search(r'rel=["\']canonical["\']', h, re.I):
        p.append("sem canonical")
    if re.search(r'name=["\']robots["\'][^>]*noindex', h, re.I) or "noindex" in r.headers.get("X-Robots-Tag", ""):
        p.append("NOINDEX")
    if not re.search(r"<html[^>]+lang=", h, re.I):
        p.append("sem lang")
    if "viewport" not in h:
        p.append("sem viewport")
    if not re.search(r'property=["\']og:title["\']', h, re.I):
        p.append("sem Open Graph")
    if imgs and len(sem_alt) / len(imgs) > 0.2:
        p.append(f"{len(sem_alt)}/{len(imgs)} imagens sem alt")
    tp = _tipos(h)
    if "JSON-INVALIDO" in tp:
        p.append("JSON-LD invalido")
    return {"url": url, "problemas": p, "schema": sorted(tp), "palavras": len(re.sub(r"<[^>]+>", " ", h).split())}


def rodar(blogs, so: str = "") -> list[str]:
    out = []
    for key, b in blogs.items():
        if key == "desentupebh" or (so and key != so):
            continue
        try:
            posts = WordPress(b).all_posts()[:6]
            urls = [b.url.rstrip("/") + "/"] + [p["link"] for p in posts[:5]]
            cont: dict[str, int] = {}
            for u in urls:
                try:
                    c = checar(u)
                except Exception as e:  # noqa: BLE001
                    out.append(f"[{key}] {u} ERRO {str(e)[:80]}")
                    continue
                for x in c["problemas"]:
                    cont[x.split(" ")[0] + " " + (x.split(" ")[1] if len(x.split(" ")) > 1 else "")] = cont.get(x.split(" ")[0] + " " + (x.split(" ")[1] if len(x.split(" ")) > 1 else ""), 0) + 1
                out.append(f"[{key}] {u.replace(b.url.rstrip('/'), '') or '/'} | {'; '.join(c['problemas']) or 'ok'} | schema={','.join(c['schema'])}")
            out.append(f"[{key}] RESUMO: {cont or 'sem problemas na amostra'}")
        except Exception as e:  # noqa: BLE001
            out.append(f"[{key}] erro: {str(e)[:120]}")
    return out
