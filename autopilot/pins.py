"""Imagem vertical 2:3 (1000x1500) de cada artigo, no formato que rende mais no Pinterest.
A imagem fica anexada ao post com o nome <slug>-pin.jpg; o plugin poe ela no feed RSS no lugar da capa horizontal."""
from __future__ import annotations

import html as _h
import io
import textwrap

import requests
from PIL import Image, ImageDraw, ImageFilter, ImageFont

from .config import Blog
from .images import FONT_BOLD, FONT_REG
from .storage import log, read_json, registrar, write_json
from .wordpress import WordPress

W, H = 1000, 1500


def _fonte(tam: int, bold: bool = True):
    return ImageFont.truetype(FONT_BOLD if bold else FONT_REG, tam)


def _linhas(draw: ImageDraw.ImageDraw, texto: str, tam: int, largura: int, max_linhas: int) -> list[str]:
    f = _fonte(tam)
    palavras, linhas, atual = texto.split(), [], ""
    for p in palavras:
        t = f"{atual} {p}".strip()
        if draw.textlength(t, font=f) <= largura:
            atual = t
        else:
            if atual:
                linhas.append(atual)
            atual = p
    if atual:
        linhas.append(atual)
    if len(linhas) > max_linhas:
        linhas = linhas[:max_linhas]
        linhas[-1] = linhas[-1].rstrip(".,;: ") + "…"
    return linhas


def fazer_pin(titulo: str, site: str, capa: bytes | None) -> bytes:
    """Fundo desfocado da capa, a capa nitida no topo, titulo grande embaixo e o site no rodape."""
    if capa:
        try:
            base = Image.open(io.BytesIO(capa)).convert("RGB")
        except Exception:  # noqa: BLE001
            base = None
    else:
        base = None
    bg = Image.new("RGB", (W, H), (24, 22, 20))
    if base is not None:
        esc = max(W / base.width, H / base.height)
        grande = base.resize((int(base.width * esc) + 1, int(base.height * esc) + 1))
        x, y = (grande.width - W) // 2, (grande.height - H) // 2
        bg = grande.crop((x, y, x + W, y + H)).filter(ImageFilter.GaussianBlur(28))
        bg = Image.blend(bg, Image.new("RGB", (W, H), (20, 18, 16)), 0.55)
        nit = base.resize((W - 80, int((W - 80) * base.height / base.width)))
        bg.paste(nit, (40, 60))
    d = ImageDraw.Draw(bg)
    # faixa de cor
    d.rectangle((0, 0, W, 14), fill=(232, 89, 12))
    titulo = _h.unescape(titulo).strip()
    for tam in (74, 66, 58, 52):
        linhas = _linhas(d, titulo, tam, W - 120, 6)
        if len(linhas) <= 5:
            break
    y0 = 760 if base is not None else 420
    f = _fonte(tam)
    alt = int(tam * 1.28)
    # sombra suave + texto
    for i, l in enumerate(linhas):
        d.text((62, y0 + i * alt + 3), l, font=f, fill=(0, 0, 0))
        d.text((60, y0 + i * alt), l, font=f, fill=(255, 247, 237))
    yb = y0 + len(linhas) * alt + 30
    d.rectangle((60, yb, 220, yb + 8), fill=(232, 89, 12))
    d.text((60, H - 120), site.replace("https://", "").replace("http://", "").strip("/"), font=_fonte(40), fill=(255, 237, 213))
    out = io.BytesIO()
    bg.save(out, "JPEG", quality=88)
    return out.getvalue()


def garantir(blog: Blog, limite: int = 40) -> list[str]:
    """Cria o pin vertical dos artigos publicados que ainda nao tem (ate `limite` por rodada)."""
    wp = WordPress(blog)
    arq = blog.data_dir / "pins.json"
    est = read_json(arq, {})
    feitos: list[str] = []
    for page in range(1, 11):
        r = wp.session.get(f"{wp.base}/posts", timeout=60, params={
            "per_page": 100, "page": page, "status": "publish", "_fields": "id,slug,title,featured_media"})
        if r.status_code == 400:
            break
        r.raise_for_status()
        lote = r.json()
        for p in lote:
            if str(p["id"]) in est or not p.get("featured_media"):
                continue
            if len(feitos) >= limite:
                break
            try:
                titulo = _h.unescape((p.get("title") or {}).get("rendered") or p["slug"])
                capa = None
                m = wp.session.get(f"{wp.base}/media/{p['featured_media']}", timeout=40)
                if m.ok:
                    capa = requests.get(m.json().get("source_url", ""), timeout=60).content
                img = fazer_pin(titulo, blog.url, capa)
                up = wp.upload_media(img, f"{p['slug']}-pin.jpg", alt=titulo)
                wp.session.post(f"{wp.base}/media/{up['id']}", json={"post": p["id"]}, timeout=60)
                est[str(p["id"])] = up["id"]
                write_json(arq, est)
                feitos.append(f"post {p['id']}: pin criado")
            except Exception as e:  # noqa: BLE001
                log(blog.data_dir, f"pin {p['id']}: {e}")
                feitos.append(f"post {p['id']}: ERRO {str(e)[:100]}")
        if len(lote) < 100 or len(feitos) >= limite:
            break
    if feitos:
        registrar(blog.data_dir, "pins do pinterest", f"{sum('ERRO' not in f for f in feitos)} pins verticais criados", blog.url, feitos[:8])
    return feitos or ["todos os artigos ja tem pin vertical"]
