"""Imagens dos artigos.

- Capa (imagem destacada): gerada automaticamente com o titulo do artigo,
  sobre uma foto do Pexels (se houver chave) ou sobre um degrade.
- Imagens no corpo: fotos do Pexels (gratis, uso comercial permitido) com
  alt text no idioma do blog. Sem chave do Pexels, gera cartoes com a dica principal.
"""
from __future__ import annotations

import io
import re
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
            "per_page": 20, "safesearch": "true", "min_width": 1200}, timeout=30)
        r.raise_for_status()
        words = {w for w in re.findall(r"[a-z]+", query.lower()) if len(w) > 2}
        animais = {"cat", "cats", "kitten", "dog", "dogs", "puppy", "animal", "animals", "pet", "bird", "horse", "wildlife"}

        def score(h: dict) -> float:
            tags = set(re.findall(r"[a-z]+", h.get("tags", "").lower()))
            sc = len(words & tags) * 3 + min(h.get("likes", 0), 300) / 300
            if tags & animais and not words & animais:
                sc -= 100
            return sc
        hits = sorted(r.json().get("hits", []), key=score, reverse=True)
        hits = [h for h in hits if score(h) > -50] or hits
        return [{"id": h.get("id"), "src": {"large": h["largeImageURL"], "large2x": h["largeImageURL"]},
                 "photographer": h.get("user", ""), "source": "Pixabay"} for h in hits][:n]
    except Exception:  # noqa: BLE001
        return []


_BUSCAS: dict[tuple, list] = {}


def pexels_search(query: str, n: int = 3, orientation: str = "landscape") -> list[dict[str, Any]]:
    """Busca fotos: Pexels se houver chave, senao Pixabay. Guarda a busca ja feita (nao gasta limite) e,
    se o Pexels disser que passou do limite por hora (429), espera e tenta de novo em vez de ficar sem foto."""
    key = env("PEXELS_API_KEY", False)
    if not key:
        return pixabay_search(query, n)
    ck = (query, n, orientation)
    if ck in _BUSCAS:
        return _BUSCAS[ck]
    import time
    for tentativa in range(8):
        try:
            r = requests.get("https://api.pexels.com/v1/search", headers={"Authorization": key},
                             params={"query": query, "per_page": n, "orientation": orientation}, timeout=30)
            if r.status_code == 429:
                time.sleep(min(int(r.headers.get("Retry-After", "0") or 0) or 90, 600))
                continue
            r.raise_for_status()
            _BUSCAS[ck] = r.json().get("photos", [])
            return _BUSCAS[ck]
        except Exception:  # noqa: BLE001
            time.sleep(5)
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


# Zona segura: temas cortam a capa para 4:3 ou quadrado nas listas de posts.
# Tudo o que importa fica no centro (largura ~640px); nada de texto encostado nas bordas.
SAFE_W = 640


PALETAS = [((232, 89, 12), (255, 247, 237)), ((13, 148, 136), (240, 253, 250)), ((37, 99, 235), (239, 246, 255)),
           ((219, 39, 119), (253, 242, 248)), ((22, 163, 74), (240, 253, 244)), ((124, 58, 237), (245, 243, 255))]


def titulo_curto(title: str, max_palavras: int = 5) -> str:
    """Tema do artigo em poucas palavras para a capa: o que vem antes de ':', ' - ', '?' ou ' | '."""
    t = re.split(r"\s*[:|?–—]\s*|\s+-\s+", (title or "").strip())[0].strip() or (title or "")
    t = re.sub(r"\b(20\d\d)\b", "", t).strip()
    palavras = t.split()
    if len(palavras) < 2 or len(t) < 14:  # so uma palavra: completa com o resto do titulo ("Tinnitus Ursachen Symptome")
        resto = re.sub(r"[:|?–—,]", " ", re.sub(r"\b(20\d\d)\b", "", title or "")).split()
        palavras = resto[:max_palavras - 1]
    palavras = palavras[:max_palavras]
    while len(palavras) > 2 and palavras[-1].lower() in {"und", "und", "y", "e", "et", "i", "and", "the", "de", "la", "el", "para", "der", "die", "das", "zum", "zur", "bei", "mit", "oder", "of", "for", "to", "a", "o", "do", "da"}:
        palavras.pop()
    return " ".join(palavras)


def make_cover(title: str, site: str, photo: bytes | None = None, packshot: bytes | None = None,
               label: str = "", headline: str = "") -> bytes:
    """Capa 1200x675: foto viva e colorida + o assunto em poucas palavras, grande, numa faixa de cor no centro
    (a zona central de 640 px sobrevive ao corte quadrado dos resultados do Google e das listas do tema)."""
    import hashlib
    h = int(hashlib.md5((title or "x").encode()).hexdigest(), 16)
    accent, cream = PALETAS[h % len(PALETAS)]
    dark = (24, 22, 20)
    pack = None
    if packshot:
        try:
            pack = _trim_white(Image.open(io.BytesIO(packshot)))
            if pack.width < 50:
                pack = None
        except Exception:  # noqa: BLE001
            pack = None
    has_photo = False
    bg = Image.new("RGB", (W, H), dark)
    if photo:
        try:
            ph = _fit_cover(Image.open(io.BytesIO(photo)).convert("RGB"))
            ph = ImageEnhance.Color(ph).enhance(1.3)
            ph = ImageEnhance.Contrast(ph).enhance(1.08)
            bg.paste(ph)
            has_photo = True
        except Exception:  # noqa: BLE001
            pass
    if not has_photo:  # sem foto: degrade vivo da cor do artigo
        bg = _gradient(tuple(int(c * 0.55) for c in accent), accent)
    else:  # escurece levemente o centro-baixo so para o texto ler bem; o resto da foto fica vivo
        grad = Image.new("L", (1, H))
        for y in range(H):
            t = 1 - abs(y - H * 0.55) / (H * 0.55)
            grad.putpixel((0, y), int(95 * max(0.0, min(1.0, t))))
        bg = Image.composite(Image.new("RGB", (W, H), dark), bg, grad.resize((W, H)))
    d = ImageDraw.Draw(bg)
    if pack is not None:  # resenha: produto num circulo claro
        cx, cy, r = W // 2, 300, 225
        circle = Image.new("L", (W, H), 0)
        ImageDraw.Draw(circle).ellipse([cx - r, cy - r, cx + r, cy + r], fill=255)
        bg = Image.composite(Image.new("RGB", (W, H), cream), bg, circle.filter(ImageFilter.GaussianBlur(2)))
        pack.thumbnail((300, 340))
        sh = _shadow(pack)
        bg.paste(sh, (cx - sh.width // 2, cy - sh.height // 2 + 10), sh)
        bg.paste(pack, (cx - pack.width // 2, cy - pack.height // 2), pack)
        d = ImageDraw.Draw(bg)
    else:  # assunto grande, em faixas de cor, no centro
        texto = (headline or titulo_curto(title)).upper()
        for size in (84, 74, 66, 58, 50, 44):
            font = ImageFont.truetype(FONT_BOLD, size)
            lines = _wrap(texto, font, 600)
            if len(lines) <= 3 and all(font.getlength(x) <= 600 for x in lines):
                break
        lh = int(size * 1.32)
        y = (H - lh * len(lines[:3])) // 2 - (20 if label else 0)
        for line in lines[:3]:
            tw = int(font.getlength(line))
            x0 = (W - tw) // 2
            d.rounded_rectangle([x0 - 22, y - 2, x0 + tw + 22, y + lh - 8], radius=14, fill=accent if has_photo else (255, 255, 255))
            d.text((x0, y + (lh - size) // 2 - 8), line, font=font, fill=(255, 255, 255) if has_photo else accent)
            y += lh
    if label:  # etiqueta pequena e discreta embaixo, dentro da zona segura
        f_lab = ImageFont.truetype(FONT_BOLD, 24)
        txt = label.upper()
        tw = int(f_lab.getlength(txt)) + 40
        x0, y0 = (W - tw) // 2, H - 96
        d.rounded_rectangle([x0, y0, x0 + tw, y0 + 44], radius=22, fill=(255, 255, 255) if has_photo else accent)
        d.text((x0 + 20, y0 + 9), txt, font=f_lab, fill=accent if has_photo else (255, 255, 255))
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


def escolher_foto(pasta, query: str, tamanho: str = "large") -> tuple[dict[str, Any] | None, bytes | None]:
    """Escolhe uma foto que o site AINDA NAO usou (guarda os ids e o hash dos bytes em fotos_usadas.json).
    Antes pegava sempre as primeiras fotos da busca, entao posts parecidos ficavam com a mesma imagem."""
    import hashlib

    from .storage import read_json, write_json
    arq = pasta / "fotos_usadas.json"
    reg = read_json(arq, {"ids": [], "md5": []})
    ids, hashes = set(map(str, reg.get("ids", []))), set(reg.get("md5", []))
    palavras = re.findall(r"[a-zA-Z]+", query)
    consultas = [query] + ([" ".join(palavras[:3])] if len(palavras) > 3 else []) + ([" ".join(palavras[:2])] if len(palavras) > 2 else [])
    for q, so_vivas in [(q, True) for q in consultas] + [(q, False) for q in consultas]:
        for p in pesquisar_muitas(q):
            if so_vivas and not _foto_viva(p):
                continue
            pid = str(p.get("id") or p["src"].get(tamanho) or p["src"]["large"])
            if pid in ids:
                continue
            data = download(p["src"].get(tamanho) or p["src"]["large"])
            if not data:
                continue
            h = hashlib.md5(data).hexdigest()
            if h in hashes:
                ids.add(pid)
                continue
            ids.add(pid)
            hashes.add(h)
            write_json(arq, {"ids": sorted(ids), "md5": sorted(hashes)})
            return p, data
    return None, None


def _foto_viva(p: dict[str, Any]) -> bool:
    """Descarta fotos escuras ou acinzentadas (a cor media vem na busca do Pexels): capa precisa chamar atencao."""
    c = str(p.get("avg_color") or "").lstrip("#")
    if len(c) != 6:
        return True
    try:
        r, g, b = (int(c[i:i + 2], 16) for i in (0, 2, 4))
    except ValueError:
        return True
    lum = 0.299 * r + 0.587 * g + 0.114 * b
    sat = (max(r, g, b) - min(r, g, b)) / max(1, max(r, g, b))
    return lum >= 95 and sat >= 0.16


def pesquisar_muitas(query: str) -> list[dict[str, Any]]:
    """Ate 30 resultados (Pexels) ou 20 (Pixabay), para dar escolha entre fotos ainda nao usadas."""
    return pexels_search(query, 30)
