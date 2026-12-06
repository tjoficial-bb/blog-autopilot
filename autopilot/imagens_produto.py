"""Imagens originais para guias de compra (desenhadas pelo sistema, sem foto de terceiros):
  - banner do topo: o podio com os 3 melhores (nome, nota, selo)
  - cartao de cada produto: nome, marca, nota e 3 dados principais
So usam dados da propria pesquisa (nome, nota da redacao, especificacoes). Nada de foto da Amazon ou de loja.
"""
from __future__ import annotations

import hashlib
import io
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

FONTES = Path(__file__).resolve().parent.parent / "assets" / "fonts"
W, H = 1200, 630
BOTAO = {"de": "Preis prüfen", "en": "Check price", "es": "Ver precio", "pt": "Ver preço", "fr": "Voir le prix"}
SELO = {"de": {"melhor": "EMPFEHLUNG", "custo": "PREIS-LEISTUNG", "premium": "PREMIUM"},
        "en": {"melhor": "BEST OVERALL", "custo": "BEST VALUE", "premium": "PREMIUM PICK"},
        "es": {"melhor": "LA MEJOR", "custo": "CALIDAD-PRECIO", "premium": "PREMIUM"},
        "pt": {"melhor": "MELHOR", "custo": "CUSTO-BENEFÍCIO", "premium": "PREMIUM"}}


def _f(nome: str, tam: int) -> ImageFont.FreeTypeFont:
    return ImageFont.truetype(str(FONTES / nome), tam)


def _cores(chave: str) -> tuple[tuple[int, int, int], tuple[int, int, int]]:
    h = int(hashlib.md5(chave.encode()).hexdigest()[:6], 16)
    base = [(14, 116, 144), (21, 128, 61), (29, 78, 216), (126, 34, 206), (190, 18, 60), (15, 118, 110)][h % 6]
    return base, (234, 88, 12)


def _quebra(d: ImageDraw.ImageDraw, texto: str, fonte, largura: int, max_linhas: int) -> list[str]:
    linhas, atual = [], ""
    for pal in texto.split():
        t = (atual + " " + pal).strip()
        if d.textlength(t, font=fonte) <= largura:
            atual = t
        else:
            linhas.append(atual)
            atual = pal
    if atual:
        linhas.append(atual)
    if len(linhas) > max_linhas:
        linhas = linhas[:max_linhas]
        linhas[-1] = linhas[-1].rstrip(".,; ") + "…"
    return linhas


def _fundo(chave: str) -> tuple[Image.Image, ImageDraw.ImageDraw, tuple, tuple]:
    base, acento = _cores(chave)
    img = Image.new("RGB", (W, H), base)
    d = ImageDraw.Draw(img, "RGBA")
    for i in range(H):  # degrade vertical
        k = i / H
        d.line([(0, i), (W, i)], fill=(int(base[0] * (1 - .35 * k)), int(base[1] * (1 - .35 * k)), int(base[2] * (1 - .35 * k)), 255))
    d.ellipse([W - 420, -160, W + 120, 380], fill=(255, 255, 255, 28))
    d.ellipse([-140, H - 240, 320, H + 160], fill=(255, 255, 255, 22))
    d.ellipse([W - 260, H - 200, W - 60, H], fill=(255, 255, 255, 30))
    return img, d, base, acento


def _estrelas(d: ImageDraw.ImageDraw, x: int, y: int, nota: float, tam: int = 34) -> None:
    f = _f("DejaVuSans-Bold.ttf", tam)
    cheias = int(round(float(nota or 0)))
    d.text((x, y), "★" * cheias + "☆" * (5 - cheias), font=f, fill=(255, 214, 102, 255))


def _jpg(img: Image.Image) -> bytes:
    b = io.BytesIO()
    img.save(b, "JPEG", quality=88, optimize=True)
    return b.getvalue()


def cartao(p: dict, pos: int, lang: str, chave: str) -> bytes:
    """Imagem do produto (1200x630): numero, selo, nome, marca, nota e dados principais."""
    img, d, base, acento = _fundo(chave)
    d.rounded_rectangle([60, 60, 1140, 570], radius=34, fill=(255, 255, 255, 235))
    d.ellipse([90, 90, 210, 210], fill=acento)
    d.text((150, 150), str(pos) if pos else "TOP", font=_f("Poppins-Bold.ttf", 72 if pos else 52), fill="white", anchor="mm")
    sel = SELO.get(lang, SELO["en"]).get(p.get("selo") or "")
    x0 = 240
    if sel:
        fs = _f("Poppins-Bold.ttf", 26)
        wsel = int(d.textlength(sel, font=fs)) + 36
        d.rounded_rectangle([x0, 100, x0 + wsel, 148], radius=24, fill=base)
        d.text((x0 + wsel / 2, 124), sel, font=fs, fill="white", anchor="mm")
    nome = str(p.get("nome") or "")
    fn = _f("Poppins-Bold.ttf", 54)
    y = 170
    for ln in _quebra(d, nome, fn, 840, 2):
        d.text((x0, y), ln, font=fn, fill=(17, 24, 39, 255))
        y += 66
    if p.get("marca"):
        d.text((x0, y + 4), str(p["marca"]), font=_f("Poppins-Medium.ttf", 30), fill=(75, 85, 99, 255))
    # nota
    d.rounded_rectangle([90, 250, 210, 330], radius=18, fill=base)
    d.text((150, 290), f"{float(p.get('nota') or 0) * 2:.1f}", font=_f("Poppins-Bold.ttf", 46), fill="white", anchor="mm")
    # dados
    yy = 350
    fd = _f("Poppins-Medium.ttf", 30)
    for item in (p.get("dados") or [])[:3]:
        txt = f"{item['k']}: {item['v']}"
        for ln in _quebra(d, txt, fd, 820, 1):
            d.text((x0, yy), "• " + ln, font=fd, fill=(31, 41, 55, 255))
        yy += 46
    # botao
    bt = BOTAO.get(lang, BOTAO["en"])
    fb = _f("Poppins-Bold.ttf", 32)
    wb = int(d.textlength(bt, font=fb)) + 120
    d.rounded_rectangle([1140 - wb - 30, 480, 1110, 548], radius=34, fill=acento)
    d.text((1140 - wb - 30 + 34, 514), bt, font=fb, fill="white", anchor="lm")
    cx = 1110 - 44  # seta desenhada (a fonte nao tem o simbolo)
    d.line([(cx - 14, 514), (cx + 10, 514)], fill="white", width=6)
    d.line([(cx + 10, 514), (cx, 504)], fill="white", width=6)
    d.line([(cx + 10, 514), (cx, 524)], fill="white", width=6)
    return _jpg(img)


def banner(keyword: str, produtos: list[dict], lang: str, chave: str) -> bytes:
    """Imagem do topo (1200x630): podio com os 3 melhores produtos."""
    img, d, base, acento = _fundo(chave)
    ps = sorted(produtos, key=lambda p: -float(p.get("nota") or 0))[:3]
    d.text((70, 62), keyword.upper()[:44], font=_f("Poppins-Bold.ttf", 40), fill=(255, 255, 255, 235))
    alturas = {0: 360, 1: 300, 2: 260}
    ordem = [1, 0, 2] if len(ps) == 3 else list(range(len(ps)))
    larg, gap = 340, 30
    x = (W - (larg * len(ps) + gap * (len(ps) - 1))) // 2
    for i in ordem:
        p, h = ps[i], alturas[i]
        top = 560 - h
        d.rounded_rectangle([x, top, x + larg, 560], radius=26, fill=(255, 255, 255, 240))
        d.ellipse([x + larg // 2 - 44, top - 44, x + larg // 2 + 44, top + 44], fill=acento if i == 0 else base)
        d.text((x + larg // 2, top), str(i + 1), font=_f("Poppins-Bold.ttf", 50), fill="white", anchor="mm")
        fn = _f("Poppins-Bold.ttf", 27)
        y = top + 64
        for ln in _quebra(d, str(p.get("nome") or ""), fn, larg - 36, 4):
            d.text((x + larg // 2, y), ln, font=fn, fill=(17, 24, 39, 255), anchor="mt")
            y += 38
        d.text((x + larg // 2, 520), f"{float(p.get('nota') or 0) * 2:.1f} / 10", font=_f("Poppins-Bold.ttf", 34), fill=base, anchor="mm")
        x += larg + gap
    return _jpg(img)
