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


def make_cover(title: str, site: str, photo: bytes | None = None) -> bytes:
    if photo:
        try:
            bg = _fit_cover(Image.open(io.BytesIO(photo)).convert("RGB"))
            bg = ImageEnhance.Brightness(bg.filter(ImageFilter.GaussianBlur(1.5))).enhance(0.42)
        except Exception:  # noqa: BLE001
            bg = _gradient()
    else:
        bg = _gradient()
    d = ImageDraw.Draw(bg)
    for size in (66, 58, 50, 44, 38):
        font = ImageFont.truetype(FONT_BOLD, size)
        lines = _wrap(title, font, W - 190)
        if len(lines) <= 4:
            break
    lines = lines[:4]
    y = (H - len(lines) * int(size * 1.25)) // 2 - 20
    d.rectangle([70, y - 30, 82, y + len(lines) * int(size * 1.25) - 10], fill=(232, 89, 12))
    for line in lines:
        d.text((110, y), line, font=font, fill=(255, 255, 255))
        y += int(size * 1.25)
    d.text((110, H - 80), site.replace("https://", "").replace("www.", ""),
           font=ImageFont.truetype(FONT_REG, 26), fill=(253, 186, 116))
    out = io.BytesIO()
    bg.save(out, "JPEG", quality=86, optimize=True, progressive=True)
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
