"""Auditoria dos 'destaques' que o artigo pode ter no Google: logo, imagem, titulo/descricao, FAQ, video, estrelas.

Abre cada artigo publicado (a pagina real, como o Google ve) e confere o que existe. Grava data/<blog>/destaques.json.
Estrelas so valem com avaliacao real (o Google pune estrela inventada): aqui so conta se ja existir no site.
"""
from __future__ import annotations

import json
import re
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime

import requests

from .config import Blog
from .storage import read_json, write_json

UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0 Safari/537.36", "Accept-Language": "de,en;q=0.8,pt;q=0.6"}


def _extras(node, ex: dict) -> None:
    """Pega o que a prévia precisa: nota das estrelas, perguntas do FAQ e miniatura do video."""
    if isinstance(node, dict):
        t = node.get("@type")
        ts = t if isinstance(t, list) else [t]
        if "Rating" in ts or "AggregateRating" in ts:
            v = node.get("ratingValue")
            if v and "nota" not in ex:
                ex["nota"] = str(v)
                ex["notas_n"] = str(node.get("ratingCount") or node.get("reviewCount") or "")
        if "Question" in ts and node.get("name") and len(ex.setdefault("faqs", [])) < 3:
            ex["faqs"].append(str(node["name"])[:110])
        if "VideoObject" in ts and "video_thumb" not in ex:
            th = node.get("thumbnailUrl")
            ex["video_thumb"] = (th[0] if isinstance(th, list) and th else th) or ""
            ex["video_nome"] = str(node.get("name") or "")[:90]
        for v in node.values():
            _extras(v, ex)
    elif isinstance(node, list):
        for v in node:
            _extras(v, ex)


def _tipos(node, out: set) -> None:
    if isinstance(node, dict):
        t = node.get("@type")
        for x in (t if isinstance(t, list) else [t]):
            if x:
                out.add(str(x))
        for v in node.values():
            _tipos(v, out)
    elif isinstance(node, list):
        for v in node:
            _tipos(v, out)


def _um(url: str) -> dict:
    r = {"url": url}
    try:
        resp = requests.get(url, headers=UA, timeout=25)
        html = resp.text
    except Exception as e:  # noqa: BLE001
        return {**r, "erro": str(e)[:80]}
    tipos: set = set()
    ex: dict = {}
    for m in re.finditer(r'<script[^>]*application/ld\+json[^>]*>(.*?)</script>', html, re.S | re.I):
        try:
            _j = json.loads(m.group(1))
            _tipos(_j, tipos)
            _extras(_j, ex)
        except Exception:  # noqa: BLE001
            r["json_ld_invalido"] = True
    meta = lambda rx: (re.search(rx, html, re.I | re.S) or [None, ""])[1]
    titulo = meta(r"<title[^>]*>(.*?)</title>").strip()
    desc = meta(r'<meta[^>]+name=["\']description["\'][^>]+content=["\'](.*?)["\']')
    imgs = set()
    for m in re.finditer(r'(?:src|data-src|srcset)=["\']([^"\']*wp-content/uploads/[^"\']+)', html):
        for u in m.group(1).split(","):
            u = u.strip().split(" ")[0]
            if re.search(r"\.(jpe?g|png|webp)$", u, re.I) and not re.search(r"logo|icon|favicon|avatar", u, re.I):
                imgs.add(re.sub(r"-\d+x\d+(?=\.)", "", u).split("?")[0])
    r.update({
        "imgs": sorted(imgs),
        **ex,
        "img": meta(r'<meta[^>]+property=["\']og:image["\'][^>]+content=["\'](.*?)["\']'),
        "ico": meta(r'<link[^>]+rel=["\'](?:shortcut )?icon["\'][^>]+href=["\'](.*?)["\']'),
        "site": meta(r'<meta[^>]+property=["\']og:site_name["\'][^>]+content=["\'](.*?)["\']'),
        "data": meta(r'<meta[^>]+property=["\']article:published_time["\'][^>]+content=["\'](.*?)["\']')[:10],
        "titulo_txt": re.sub(r"\s+", " ", titulo)[:160],
        "desc_txt": desc[:300],
        "tipos": sorted(tipos),
        "titulo": len(re.sub(r"&[a-z#0-9]+;", "x", titulo)),
        "descricao": len(desc),
        "og_image": bool(meta(r'<meta[^>]+property=["\']og:image["\'][^>]+content=["\'](.*?)["\']')),
        "imagem_grande": "max-image-preview:large" in html,
        "favicon": bool(re.search(r'rel=["\'](shortcut )?icon["\']', html, re.I)),
        "video": bool(re.search(r"<iframe[^>]+(youtube|youtu\.be|vimeo)|<video[ >]", html, re.I)),
        "estrelas_visiveis": bool(re.search(r"aggregateRating|ratingValue", html)),
        "faq_visivel": bool(re.search(r"<h[23][^>]*>[^<]*(FAQ|Häufige Fragen|Preguntas frecuentes|Questions fréquentes|Perguntas frequentes|Często zadawane|Frequently asked)", html, re.I)),
    })
    return r


def rodar(blog: Blog, limite: int = 400) -> str:
    seo = read_json(blog.data_dir / "seo.json", {})
    urls = [p["url"] for p in (seo.get("posts") or []) if p.get("url")]
    for r in read_json(blog.data_dir / "posicoes_gsc.json", {}).get("palavras", []):  # paginas que aparecem no Google
        if r.get("pagina") and r["pagina"] not in urls:
            urls.append(r["pagina"])
    urls = urls[:limite]
    if not urls:
        return "sem artigos"
    with ThreadPoolExecutor(8) as ex:
        res = list(ex.map(_um, urls))
    ok = [x for x in res if "erro" not in x]
    cont = lambda f: sum(1 for x in ok if f(x))
    resumo = {
        "artigos": len(ok),
        "article": cont(lambda x: "Article" in x["tipos"] or "BlogPosting" in x["tipos"]),
        "faq": cont(lambda x: "FAQPage" in x["tipos"]),
        "faq_no_texto_sem_schema": cont(lambda x: x["faq_visivel"] and "FAQPage" not in x["tipos"]),
        "breadcrumb": cont(lambda x: "BreadcrumbList" in x["tipos"]),
        "organizacao_logo": cont(lambda x: "Organization" in x["tipos"]),
        "video_na_pagina": cont(lambda x: x["video"]),
        "video_com_schema": cont(lambda x: x["video"] and "VideoObject" in x["tipos"]),
        "estrelas": cont(lambda x: x["estrelas_visiveis"]),
        "og_image": cont(lambda x: x["og_image"]),
        "imagem_grande": cont(lambda x: x["imagem_grande"]),
        "favicon": cont(lambda x: x["favicon"]),
        "titulo_ok": cont(lambda x: 30 <= x["titulo"] <= 60),
        "descricao_ok": cont(lambda x: 70 <= x["descricao"] <= 160),
    }
    uso: dict = {}
    for x in ok:
        for u in x.get("imgs", []):
            uso.setdefault(u, []).append(x["url"])
    rep = {u: v for u, v in uso.items() if len(v) > 1}
    resumo["imagens_repetidas"] = len(rep)
    resumo["artigos_com_imagem_repetida"] = len({p for v in rep.values() for p in v})
    write_json(blog.data_dir / "destaques.json", {"repetidas": [{"img": u, "n": len(v), "em": v[:6]} for u, v in sorted(rep.items(), key=lambda kv: -len(kv[1]))[:40]],"atualizado": datetime.now().isoformat(timespec="seconds"), "resumo": resumo, "paginas": res})
    return json.dumps(resumo)
