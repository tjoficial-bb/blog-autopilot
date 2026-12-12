"""Aparencia nos resultados do Google/Bing: titulo e descricao da home, miniatura (imagem de compartilhamento), icone do site.
O Google mostra: icone do site (favicon, multiplo de 48px), titulo da pagina, descricao e uma miniatura (imagem principal da pagina).
`aplicar` define tudo isso pelo plugin (/serp) e `auditar` confere o HTML publicado."""
from __future__ import annotations

import io
import re
from pathlib import Path
from typing import Any

from PIL import Image, ImageDraw

from . import llm
from .config import Blog
from .imagens_produto import _f, _quebra
from .storage import read_json, registrar, write_json
from .wordpress import WordPress


def _nome(blog: Blog, wp: WordPress, prefs: dict) -> str:
    from .marca import _nome_do_site
    return _nome_do_site(blog, wp, prefs)


def _textos(blog: Blog, nome: str, prefs: dict) -> tuple[str, str]:
    """Titulo (ate ~60 caracteres) e descricao (ate ~155) da home, no idioma do site."""
    cfg = prefs.get("serp") or {}
    if cfg.get("titulo") and cfg.get("descricao"):
        return cfg["titulo"], cfg["descricao"]
    perfil = read_json(blog.data_dir / "profile.json", {})
    base = " ".join(str(perfil.get(k, "")) for k in ("niche_summary", "audience")) + " " + str(blog.get("niche") or "")
    esq = {"type": "object", "properties": {"titulo": {"type": "string"}, "descricao": {"type": "string"}}, "required": ["titulo", "descricao"]}
    try:
        d = llm.structured(f"Site '{nome}' ({blog.url}), idioma {blog.language_code}. Nicho: {base[:600]}.\n"
                           f"Escreva no idioma do site: 'titulo' = '{nome} | <promessa curta com a palavra-chave principal>' com NO MAXIMO 60 caracteres; "
                           "'descricao' = 135 a 155 caracteres, comeca pela palavra-chave, diz o que a pessoa encontra e termina com um convite a ler. "
                           "Sem aspas, sem emoji, sem exagero.", esq, model=blog.model, max_tokens=500, tag="serp-textos")
        t, ds = str(d["titulo"]).strip()[:62], str(d["descricao"]).strip()[:158]
        if t and ds:
            return t, ds
    except Exception:  # noqa: BLE001
        pass
    raise RuntimeError("sem IA agora (credito?) e sem titulo/descricao em preferencias.serp: nada foi alterado")


def cartao_social(blog: Blog, nome: str, slogan: str, destino: Path) -> Path:
    """Imagem 1200x630 da marca (logo + nome + slogan) para links e para posts sem foto de capa."""
    marca = read_json(blog.data_dir / "marca.json", {})
    from .marca import PALETAS
    cor = marca.get("cor") or PALETAS["mono"][0]
    cor2 = marca.get("cor2") or PALETAS["mono"][1]
    hexa = lambda h: tuple(int(h.lstrip("#")[i:i + 2], 16) for i in (0, 2, 4))  # noqa: E731
    base = hexa(cor)
    img = Image.new("RGB", (1200, 630), base)
    d = ImageDraw.Draw(img, "RGBA")
    for i in range(630):
        k = i / 630
        d.line([(0, i), (1200, i)], fill=tuple(int(c * (1 - .3 * k)) for c in base) + (255,))
    d.ellipse([820, -180, 1380, 380], fill=(255, 255, 255, 26))
    d.ellipse([-160, 420, 340, 820], fill=(255, 255, 255, 20))
    ic = blog.data_dir / "logo_marca-icone.png"
    x = 90
    if ic.exists():
        im = Image.open(ic).convert("RGBA").resize((220, 220), Image.LANCZOS)
        img.paste(im, (x, 205), im)
        x += 260
    fn, fs = _f("Poppins-Bold.ttf", 72), _f("Poppins-Medium.ttf", 34)
    y = 215
    for ln in _quebra(d, nome, fn, 1200 - x - 80, 2):
        d.text((x, y), ln, font=fn, fill="white")
        y += 86
    d.rounded_rectangle([x, y + 8, x + 90, y + 14], radius=3, fill=hexa(cor2))
    for ln in _quebra(d, slogan, fs, 1200 - x - 80, 3):
        d.text((x, y + 34), ln, font=fs, fill=(255, 255, 255, 230))
        y += 44
    destino.parent.mkdir(parents=True, exist_ok=True)
    img.save(destino, "JPEG", quality=90)
    return destino


def aplicar(blog: Blog) -> list[str]:
    prefs = read_json(blog.data_dir / "preferencias.json", {})
    wp = WordPress(blog)
    nome = _nome(blog, wp, prefs)
    titulo, desc = _textos(blog, nome, prefs)
    arq = cartao_social(blog, nome, desc.split(".")[0][:110], blog.data_dir / "og_marca.jpg")
    m = wp.upload_media(arq.read_bytes(), f"{blog.key.replace('_', '-')}-og.jpg", alt=nome)
    r = wp.session.post(f"{blog.url}/wp-json/autopilot/v1/serp",
                        json={"titulo": titulo, "descricao": desc, "og_id": m["id"], "nome": nome}, timeout=120)
    if r.status_code == 404:
        return ["plugin antigo (sem /serp): rode a acao 'plugin' e tente de novo"]
    r.raise_for_status()
    prefs["serp"] = {**(prefs.get("serp") or {}), "titulo": titulo, "descricao": desc}
    write_json(blog.data_dir / "preferencias.json", prefs)
    out = [f"titulo: {titulo}", f"descricao: {desc}"] + list(r.json().get("passos", []))
    registrar(blog.data_dir, "serp aplicado", titulo, blog.url, out)
    return out


def auditar(blog: Blog) -> list[str]:
    """Confere o HTML da home e de um post: icone, titulo, descricao, og:image, twitter, schema."""
    wp = WordPress(blog)
    out: list[str] = []
    def conf(url: str, rot: str) -> None:
        import time as _t
        h = wp.session.get(url + ("&" if "?" in url else "?") + f"bap={int(_t.time())}", timeout=60, headers={"Cache-Control": "no-cache"}).text
        tag = re.search(r'<meta name="generator" content="([^"]*)"', h)
        out.append(f"{rot}: seo={'RankMath' if 'rank-math' in h.lower() or 'Rank Math' in h else 'Yoast' if 'Yoast' in h else 'AIOSEO' if 'All in One SEO' in h else 'nenhum'}")
        t = re.search(r"<title>(.*?)</title>", h, re.S)
        d = re.search(r'<meta[^>]+name="description"[^>]+content="([^"]*)"', h) or re.search(r'<meta[^>]+content="([^"]*)"[^>]+name="description"', h)
        og = re.search(r'<meta[^>]+property="og:image"[^>]+content="([^"]*)"', h)
        ic = re.search(r'<link[^>]+rel="(?:shortcut )?icon"[^>]+href="([^"]*)"', h)
        _im = re.search(r'"image":\s*\[([^\]]*)\]', h)
        out.append(f"{rot}: imagens_no_schema={_im.group(1).count('http') if _im else 0}")
        out.append(f"{rot}: titulo={len((t.group(1) if t else '').strip())}c descricao={len(d.group(1)) if d else 0}c "
                   f"og:image={'sim' if og else 'NAO'} icone={'sim' if ic else 'NAO'} twitter={'sim' if 'twitter:card' in h else 'NAO'} "
                   f"barra_topo={'sim' if 'bap-tb' in h else 'nao'} schema={'sim' if 'application/ld+json' in h else 'NAO'} max-image-preview={'sim' if 'max-image-preview' in h else 'NAO'}")
    conf(blog.url + "/", "home")
    try:
        r = wp.session.get(blog.url + "/crm/", timeout=30, allow_redirects=True)
        out.append(f"/crm: final={r.url.split('?')[0][-40:]} status={r.status_code} login={'sim' if 'wp-login' in r.url else 'nao'}")
    except Exception as e:  # noqa: BLE001
        out.append(f"/crm: {str(e)[:80]}")
    try:
        p = wp.session.get(f"{blog.url}/wp-json/wp/v2/posts", params={"per_page": 1, "_fields": "link"}, timeout=30).json()
        if p:
            conf(p[0]["link"], "post")
    except Exception as e:  # noqa: BLE001
        out.append(f"post: {str(e)[:80]}")
    return out
