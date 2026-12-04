"""Logomarca simples para os sites de aluguel (nome do site + icone), em PNG transparente.
Fonte Poppins (licenca OFL, em assets/fonts). Cores padrao: vermelho e amarelo (urgencia, servico rapido)."""
from __future__ import annotations

from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

FONTES = Path(__file__).resolve().parent.parent / "assets" / "fonts"


def _f(nome: str, tam: int) -> ImageFont.FreeTypeFont:
    return ImageFont.truetype(str(FONTES / nome), tam)


def gerar(marca: str, slogan: str, destino: Path, cor: str = "#D7261E", cor2: str = "#FFC300", texto: str = "#1F2937",
          escala: int = 4) -> Path:
    """marca: 'Desentupe BH' (a ultima palavra sai na cor principal). Gera destino (logo) e destino-icone.png."""
    S = escala
    partes = marca.strip().split()
    p1, p2 = (" ".join(partes[:-1]) + " ", partes[-1]) if len(partes) > 1 else (marca, "")
    f_marca, f_slogan = _f("Poppins-Bold.ttf", 76 * S), _f("Poppins-Medium.ttf", 21 * S)
    tmp = ImageDraw.Draw(Image.new("RGBA", (10, 10)))
    w1 = tmp.textlength(p1, font=f_marca)
    w2 = tmp.textlength(p2, font=f_marca)
    sl = slogan.upper()
    esp = 3 * S  # espacamento entre letras do slogan
    w3 = sum(tmp.textlength(c, font=f_slogan) + esp for c in sl)
    icone = 168 * S
    gap = 26 * S
    W = int(icone + gap + max(w1 + w2, w3) + 10 * S)
    H = int(200 * S)
    im = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    y0 = (H - icone) // 2
    _icone(d, 0, y0, icone, cor, cor2)
    x = icone + gap
    ty = int(H * 0.17)
    d.text((x, ty), p1, font=f_marca, fill=texto)
    d.text((x + w1, ty), p2, font=f_marca, fill=cor)
    sy = int(H * 0.66)
    cx = x + 4 * S
    for c in sl:
        d.text((cx, sy), c, font=f_slogan, fill="#6B7280")
        cx += tmp.textlength(c, font=f_slogan) + esp
    im = im.resize((W // S, H // S), Image.LANCZOS)
    destino.parent.mkdir(parents=True, exist_ok=True)
    im.save(destino)
    # icone sozinho (favicon / icone do site), 512x512
    ic = Image.new("RGBA", (512 * S, 512 * S), (0, 0, 0, 0))
    _icone(ImageDraw.Draw(ic), 0, 0, 512 * S, cor, cor2)
    ic.resize((512, 512), Image.LANCZOS).save(destino.with_name(destino.stem + "-icone.png"))
    return destino


def _icone(d: ImageDraw.ImageDraw, x: int, y: int, t: int, cor: str, cor2: str) -> None:
    d.rounded_rectangle([x, y, x + t, y + t], radius=int(t * 0.24), fill=cor)
    # gota d'agua branca
    import math
    cx, cy, r = x + t * 0.42, y + t * 0.60, t * 0.24
    ay = y + t * 0.14
    phi = math.asin(min(0.99, r / (cy - ay)))  # tangentes do bico ate o circulo: gota sem quina
    d.ellipse([cx - r, cy - r, cx + r, cy + r], fill="white")
    d.polygon([(cx - r * math.cos(phi), cy - r * math.sin(phi)), (cx, ay), (cx + r * math.cos(phi), cy - r * math.sin(phi)),
               (cx, cy)], fill="white")
    # raio amarelo (servico rapido)
    bx, by, s = x + t * 0.58, y + t * 0.30, t / 115
    pts = [(bx + 14 * s, by), (bx + 2 * s, by + 30 * s), (bx + 13 * s, by + 30 * s), (bx + 4 * s, by + 56 * s),
           (bx + 30 * s, by + 20 * s), (bx + 18 * s, by + 20 * s), (bx + 27 * s, by)]
    d.polygon([(px + 3 * s, py + 3 * s) for px, py in pts], fill=(0, 0, 0, 60))
    d.polygon(pts, fill=cor2, outline="#1F2937", width=max(1, int(2.2 * s)))
