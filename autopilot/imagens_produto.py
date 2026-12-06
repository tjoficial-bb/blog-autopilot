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


def cartao(p: dict, pos: int, lang: str, chave: str, foto: bytes | None = None) -> bytes:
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
    tipo = None if foto else p.get("tipo")
    fn = _f("Poppins-Bold.ttf", 44 if (foto or tipo) else 54)
    y = 170
    larg_txt = 470 if (foto or tipo) else 840
    if tipo:
        ic = icone(tipo, base, acento, 330)
        img.paste(ic, (780, 100), ic)
    if foto:
        from PIL import Image as _I, ImageDraw as _D
        try:
            im = _I.open(__import__("io").BytesIO(foto)).convert("RGB")
            pw, ph = 330, 380
            r = max(pw / im.width, ph / im.height)
            im = im.resize((int(im.width * r) + 1, int(im.height * r) + 1))
            l, t = (im.width - pw) // 2, (im.height - ph) // 2
            im = im.crop((l, t, l + pw, t + ph))
            m = _I.new("L", (pw, ph), 0)
            _D.Draw(m).rounded_rectangle([0, 0, pw, ph], radius=26, fill=255)
            img.paste(im, (780, 90), m)
        except Exception:  # noqa: BLE001
            larg_txt = 840
    for ln in _quebra(d, nome, fn, larg_txt, 3 if (foto or tipo) else 2):
        d.text((x0, y), ln, font=fn, fill=(17, 24, 39, 255))
        y += 56 if (foto or tipo) else 66
    if p.get("marca") and not (foto or tipo):
        d.text((x0, y + 4), str(p["marca"]), font=_f("Poppins-Medium.ttf", 30), fill=(75, 85, 99, 255))
    # nota
    d.rounded_rectangle([90, 250, 210, 330], radius=18, fill=base)
    d.text((150, 290), f"{float(p.get('nota') or 0) * 2:.1f}", font=_f("Poppins-Bold.ttf", 46), fill="white", anchor="mm")
    # dados
    yy = max(350, y + 14)
    fd = _f("Poppins-Medium.ttf", 30)
    for item in (p.get("dados") or [])[: (2 if (foto or tipo) else 3)]:
        txt = f"{item['k']}: {item['v']}"
        for ln in _quebra(d, txt, fd, 520 if (foto or tipo) else 820, 1):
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


def consultas_foto(blog, nomes: list[str]) -> list[str]:
    """Busca curta em ingles (ex.: 'foam roller', 'weighted blanket') para uma foto de banco gratuita do TIPO de produto."""
    from . import llm
    esq = {"type": "object", "properties": {"q": {"type": "array", "items": {"type": "string"}}}, "required": ["q"]}
    try:
        d = llm.structured("Para cada produto abaixo, devolva em 'q' (mesma ordem) uma busca de 2 a 3 palavras em INGLES para achar uma foto de banco de imagens do TIPO "
                           "de produto (sem marca nem modelo), ex.: 'foam roller', 'weighted blanket', 'sleep mask'.\n" + "\n".join(nomes),
                           esq, model=blog.model, max_tokens=600, tag="foto-consulta")
        q = [str(x) for x in d.get("q", [])]
        return (q + [""] * len(nomes))[: len(nomes)]
    except Exception:  # noqa: BLE001
        return [""] * len(nomes)


# ---------------- ilustracoes originais por tipo de produto (desenhadas aqui; nada de foto de terceiros) ----------------
TIPOS = ["pressao", "rolo", "capsulas", "travesseiro", "massageador", "balanca", "aquecedor", "bolsa_agua", "mascara", "manta", "anel", "bastoes",
         "plataforma", "prancha", "meia", "termometro", "inalador", "escova", "tapete", "mouse", "garrafa", "generico"]


def icone(tipo: str, cor: tuple, acento: tuple, tam: int = 330) -> Image.Image:
    """Ilustracao vetorial simples do TIPO de produto, em RGBA (desenhada com supersampling)."""
    S = 4
    n = tam * S
    im = Image.new("RGBA", (n, n), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    u = n / 100.0
    b, a, br, cl = cor + (255,), acento + (255,), (255, 255, 255, 255), (cor[0] // 2 + 120, cor[1] // 2 + 120, cor[2] // 2 + 120, 255)
    R = lambda x0, y0, x1, y1, r, f: d.rounded_rectangle([x0 * u, y0 * u, x1 * u, y1 * u], radius=r * u, fill=f)  # noqa: E731
    E = lambda x0, y0, x1, y1, f: d.ellipse([x0 * u, y0 * u, x1 * u, y1 * u], fill=f)  # noqa: E731
    L = lambda pts, w, f: d.line([(x * u, y * u) for x, y in pts], fill=f, width=int(w * u))  # noqa: E731
    E(8, 8, 92, 92, (255, 255, 255, 60))
    if tipo == "pressao":
        R(22, 42, 78, 78, 8, b); R(28, 48, 72, 64, 3, br); E(60, 68, 72, 76, a)
        L([(35, 42), (35, 25), (50, 18), (65, 25), (65, 42)], 4, cl); E(44, 52, 52, 60, a)
    elif tipo == "rolo":
        R(14, 36, 86, 64, 14, b); [d.line([(x * u, 36 * u), (x * u, 64 * u)], fill=cl, width=int(2 * u)) for x in range(24, 84, 10)]; E(10, 34, 24, 66, a)
    elif tipo == "capsulas":
        R(30, 28, 70, 82, 8, b); R(34, 16, 66, 30, 4, a); R(36, 44, 64, 68, 3, br)
        d.line([(42 * u, 56 * u), (58 * u, 56 * u)], fill=a, width=int(3 * u)); E(20, 70, 34, 84, a); E(72, 66, 86, 80, cl)
    elif tipo == "travesseiro":
        R(14, 32, 86, 70, 18, b); L([(24, 44), (76, 44)], 2, cl); L([(24, 52), (76, 52)], 2, cl); L([(24, 60), (76, 60)], 2, cl)
    elif tipo == "massageador":
        R(18, 30, 58, 58, 10, b); R(56, 38, 78, 50, 4, cl); E(76, 36, 90, 52, a); R(28, 58, 46, 84, 6, a)
    elif tipo == "balanca":
        R(18, 34, 82, 74, 10, b); R(34, 42, 66, 56, 4, br); E(46, 60, 54, 68, a)
    elif tipo == "aquecedor":
        R(14, 28, 86, 72, 8, b); [L([(24, y), (76, y)], 2.4, a) for y in (40, 50, 60)]
    elif tipo == "bolsa_agua":
        E(24, 28, 76, 80, b); R(40, 14, 60, 34, 4, a); L([(34, 52), (66, 52)], 2, cl); L([(34, 62), (66, 62)], 2, cl)
    elif tipo == "mascara":
        R(12, 36, 88, 66, 18, b); E(26, 44, 42, 58, br); E(58, 44, 74, 58, br); L([(10, 50), (2, 50)], 3, cl); L([(90, 50), (98, 50)], 3, cl)
    elif tipo == "manta":
        R(14, 26, 86, 76, 6, b); [d.line([(x * u, 26 * u), (x * u, 76 * u)], fill=cl, width=int(1.5 * u)) for x in range(26, 86, 12)]; R(14, 66, 86, 76, 4, a)
    elif tipo == "anel":
        E(16, 16, 84, 84, b); E(30, 30, 70, 70, (255, 255, 255, 255)); R(8, 42, 24, 58, 4, a); R(76, 42, 92, 58, 4, a)
    elif tipo == "bastoes":
        L([(30, 90), (46, 14)], 4, b); L([(66, 90), (52, 14)], 4, b); R(40, 10, 52, 30, 4, a); R(48, 10, 60, 30, 4, a)
    elif tipo == "plataforma":
        R(12, 58, 88, 74, 6, b); R(22, 44, 78, 58, 4, cl); L([(40, 44), (40, 18)], 3, a); L([(60, 44), (60, 18)], 3, a); R(30, 12, 70, 20, 3, a)
    elif tipo == "prancha":
        R(12, 52, 88, 66, 7, b); E(38, 62, 62, 82, a)
    elif tipo == "meia":
        R(34, 14, 62, 62, 8, b); R(34, 56, 80, 82, 12, b); [L([(36, y), (60, y)], 1.6, cl) for y in (26, 36, 46)]; R(34, 14, 62, 24, 4, a)
    elif tipo == "termometro":
        R(42, 14, 58, 66, 8, br); d.rounded_rectangle([42 * u, 14 * u, 58 * u, 66 * u], radius=8 * u, outline=b, width=int(3 * u)); E(36, 60, 64, 88, a); R(47, 30, 53, 66, 2, a)
    elif tipo == "inalador":
        R(20, 50, 56, 84, 8, b); R(52, 38, 84, 54, 8, cl); E(72, 24, 88, 40, a); L([(30, 60), (46, 60)], 2.5, br)
    elif tipo == "escova":
        R(40, 38, 60, 92, 8, b); R(34, 12, 66, 42, 8, a); [L([(40 + i * 5, 16), (40 + i * 5, 34)], 1.6, br) for i in range(6)]
    elif tipo == "tapete":
        R(14, 40, 86, 60, 4, b); E(2, 38, 26, 62, a); E(6, 42, 22, 58, cl)
    elif tipo == "mouse":
        R(30, 18, 70, 82, 22, b); L([(50, 18), (50, 42)], 2, br); R(46, 46, 54, 56, 3, a)
    elif tipo == "garrafa":
        R(34, 28, 66, 88, 10, b); R(40, 14, 60, 30, 4, a); R(38, 48, 62, 70, 3, br)
    else:
        R(22, 22, 78, 78, 14, b); E(40, 40, 60, 60, a)
    return im.resize((tam, tam), Image.LANCZOS)


def tipos_de(blog, nomes: list[str]) -> list[str]:
    """Pergunta ao modelo qual ilustracao serve para cada produto (uma das TIPOS)."""
    from . import llm
    esq = {"type": "object", "properties": {"t": {"type": "array", "items": {"type": "string", "enum": TIPOS}}}, "required": ["t"]}
    try:
        d = llm.structured("Escolha, para cada produto (mesma ordem), o tipo de ilustracao que melhor o representa:\n" + "\n".join(nomes), esq,
                           model=blog.model, max_tokens=500, tag="tipo-ilustracao")
        t = [x for x in d.get("t", [])]
        return (t + ["generico"] * len(nomes))[: len(nomes)]
    except Exception:  # noqa: BLE001
        return ["generico"] * len(nomes)
