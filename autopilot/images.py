"""Imagens dos artigos.

- Capa (imagem destacada): gerada automaticamente com o titulo do artigo,
  sobre uma foto do Pexels (se houver chave) ou sobre um degrade.
- Imagens no corpo: fotos do Pexels (gratis, uso comercial permitido) com
  alt text no idioma do blog. Sem chave do Pexels, gera cartoes com a dica principal.
"""
from __future__ import annotations

import io
from typing import Any

import requests
from PIL import Image, ImageDraw, ImageEnhance, ImageFilter, ImageFont

from .config import ROOT, env

FONT_BOLD = str(ROOT / "assets/fonts/DejaVuSans-Bold.ttf")
FONT_REG = str(ROOT / "assets/fonts/DejaVuSans.ttf")
W, H = 1200, 675


def pixabay_search(query: str, n: int = 3) -> list[dict[str, Any]]:
    """Pixabay: gratis, uso comercial, sem atribuicao obrigatoria. Normaliza para o formato do Pexels."""
    key = env("PIXABAY_API_KEY", False)
    if not key:
        return []
    try:
        r = requests.get("https://pixabay.com/api/", params={
            "key": key, "q": query[:100], "image_type": "photo", "orientation": "horizontal",
            "per_page": max(3, n), "safesearch": "true", "min_width": 1200}, timeout=30)
        r.raise_for_status()
        return [{"src": {"large": h["largeImageURL"], "large2x": h["largeImageURL"]},
                 "photographer": h.get("user", ""), "source": "Pixabay"} for h in r.json().get("hits", [])][:n]
    except Exception:  # noqa: BLE001
        return []


def pexels_search(query: str, n: int = 3, orientation: str = "landscape") -> list[dict[str, Any]]:
    """Busca fotos: Pexels se houver chave, senao Pixabay."""
    key = env("PEXELS_API_KEY", False)
    if not key:
        return pixabay_search(query, n)
    try:
        r = requests.get("https://api.pexels.com/v1/search", headers={"Authorization": key},
                         params={"query": query, "per_page": n, "orientation": orientation}, timeout=30)
        r.raise_for_status()
        return r.json().get("photos", [])
    except Exception:  # noqa: BLE001
        return []


def download(url: str) -> bytes | None:
    try:
        r = requests.get(url, timeout=60)
        r.raise_for_status()
        return r.content
    except Exception:  # noqa: BLE001
        return None


def _fit_cover(img: Image.Image) -> Image.Image:
    ratio = max(W / img.width, H / img.height)
    img = img.resize((int(img.width * ratio) + 1, int(img.height * ratio) + 1))
    left, top = (img.width - W) // 2, (img.height - H) // 2
    return img.crop((left, top, left + W, top + H))


def _gradient(c1=(28, 25, 23), c2=(194, 65, 12)) -> Image.Image:
    img = Image.new("RGB", (W, H), c1)
    d = ImageDraw.Draw(img)
    for x in range(W):
        t = x / W
        d.line([(x, 0), (x, H)], fill=tuple(int(c1[i] * (1 - t) + c2[i] * t) for i in range(3)))
    return img


def _wrap(text: str, font: ImageFont.FreeTypeFont, max_w: int) -> list[str]:
    lines, cur = [], ""
    for word in text.split():
        test = f"{cur} {word}".strip()
        if font.getlength(test) <= max_w or not cur:
            cur = test
        else:
            lines.append(cur)
            cur = word
    if cur:
        lines.append(cur)
    return lines


def _shadow(img: Image.Image, radius: int = 28, offset: tuple[int, int] = (0, 18), alpha: int = 110) -> Image.Image:
    a = img.split()[-1]
    sh = Image.new("RGBA", (img.width + radius * 4, img.height + radius * 4), (0, 0, 0, 0))
    mask = Image.new("L", sh.size, 0)
    mask.paste(a.point(lambda v: min(alpha, v)), (radius * 2 + offset[0], radius * 2 + offset[1]))
    sh.putalpha(mask.filter(ImageFilter.GaussianBlur(radius)))
    return sh


def _trim_white(img: Image.Image) -> Image.Image:
    """Torna transparente o fundo branco liso de packshots sem transparencia."""
    img = img.convert("RGBA")
    if img.getextrema()[3][0] < 250:  # ja tem transparencia
        bbox = img.getbbox()
        return img.crop(bbox) if bbox else img
    px = img.load()
    w, h = img.size
    corners = [px[0, 0], px[w - 1, 0], px[0, h - 1], px[w - 1, h - 1]]
    if all(c[0] > 235 and c[1] > 235 and c[2] > 235 for c in corners):
        data = [(r, g, b, 0) if r > 238 and g > 238 and b > 238 else (r, g, b, a) for (r, g, b, a) in img.getdata()]
        img.putdata(data)
    bbox = img.getbbox()
    return img.crop(bbox) if bbox else img


def make_cover(title: str, site: str, photo: bytes | None = None, packshot: bytes | None = None,
               label: str = "") -> bytes:
    """Capa 1200x675: texto a esquerda; foto do produto (ou foto tematica) a direita."""
    dark, accent, cream = (24, 22, 20), (232, 89, 12), (255, 247, 237)
    bg = Image.new("RGB", (W, H), dark)
    has_pack = False
    if packshot:
        try:
            pack = _trim_white(Image.open(io.BytesIO(packshot)))
            has_pack = pack.width > 50
        except Exception:  # noqa: BLE001
            has_pack = False
    if photo:
        try:
            ph = _fit_cover(Image.open(io.BytesIO(photo)).convert("RGB"))
            if has_pack:
                ph = ImageEnhance.Brightness(ph.filter(ImageFilter.GaussianBlur(6))).enhance(0.55)
            bg.paste(ph)
        except Exception:  # noqa: BLE001
            pass
    # degrade escuro da esquerda para a direita (garante leitura do titulo)
    grad = Image.new("L", (W, 1))
    for x in range(W):
        t = x / W
        grad.putpixel((x, 0), int(245 * max(0.0, 1 - t * 1.35)) if photo else 255)
    overlay = Image.new("RGB", (W, H), dark)
    bg = Image.composite(overlay, bg, grad.resize((W, H)))
    d = ImageDraw.Draw(bg)
    if not photo:  # fundo liso: brilho laranja suave a direita
        glow = Image.new("L", (W, H), 0)
        ImageDraw.Draw(glow).ellipse([700, -120, 1400, 800], fill=120)
        glow = glow.filter(ImageFilter.GaussianBlur(120))
        bg = Image.composite(Image.new("RGB", (W, H), (120, 45, 10)), bg, glow)
        d = ImageDraw.Draw(bg)
    if has_pack:
        circle = Image.new("L", (W, H), 0)
        ImageDraw.Draw(circle).ellipse([760, 105, 1140, 485], fill=255)
        bg = Image.composite(Image.new("RGB", (W, H), cream), bg, circle.filter(ImageFilter.GaussianBlur(2)))
        pack.thumbnail((330, 400))
        sh = _shadow(pack)
        cx, cy = 950, 330
        bg.paste(sh, (cx - sh.width // 2, cy - sh.height // 2 + 10), sh)
        bg.paste(pack, (cx - pack.width // 2, cy - pack.height // 2), pack)
        d = ImageDraw.Draw(bg)
    text_w = 620 if has_pack else 900
    y = 120
    if label:
        f_lab = ImageFont.truetype(FONT_BOLD, 22)
        tw = int(f_lab.getlength(label.upper())) + 36
        d.rounded_rectangle([80, y, 80 + tw, y + 42], radius=21, fill=accent)
        d.text((98, y + 9), label.upper(), font=f_lab, fill=(255, 255, 255))
        y += 72
    for size in (64, 58, 52, 46, 40):
        font = ImageFont.truetype(FONT_BOLD, size)
        lines = _wrap(title, font, text_w)
        if len(lines) <= 5:
            break
    lh = int(size * 1.18)
    for line in lines[:5]:
        d.text((80, y), line, font=font, fill=(255, 255, 255))
        y += lh
    d.rectangle([80, y + 22, 160, y + 28], fill=accent)
    d.text((80, H - 78), site.replace("https://", "").replace("www.", ""),
           font=ImageFont.truetype(FONT_BOLD, 26), fill=(253, 186, 116))
    out = io.BytesIO()
    bg.save(out, "JPEG", quality=88, optimize=True, progressive=True)
    return out.getvalue()


def make_tip_card(text: str, label: str) -> bytes:
    """Cartao ilustrativo (usado quando nao ha foto do Pexels)."""
    img = _gradient((250, 245, 240), (255, 237, 213))
    d = ImageDraw.Draw(img)
    d.rounded_rectangle([60, 60, W - 60, H - 60], radius=28, fill=(255, 255, 255), outline=(232, 89, 12), width=4)
    d.text((110, 110), label.upper(), font=ImageFont.truetype(FONT_BOLD, 26), fill=(194, 65, 12))
    for size in (54, 48, 42, 36):
        font = ImageFont.truetype(FONT_BOLD, size)
        lines = _wrap(text, font, W - 240)
        if len(lines) <= 5:
            break
    lh = int(size * 1.3)
    y = 170 + (H - 290 - len(lines[:5]) * lh) // 2
    for line in lines[:5]:
        d.text((110, y), line, font=font, fill=(28, 25, 23))
        y += lh
    out = io.BytesIO()
    img.save(out, "JPEG", quality=88, optimize=True)
    return out.getvalue()
