"""Logomarca automatica para os sites (icone + nome em duas cores), PNG transparente, sem depender de internet.
Usa a fonte Poppins (licenca OFL, em assets/fonts). O icone depende do nicho: pata, folha, cruz ou monograma.
Para o site de aluguel (desentupebh) continua valendo a logo propria (autopilot/logo.py)."""
from __future__ import annotations

import re
from pathlib import Path
from typing import Any

from PIL import Image, ImageDraw, ImageFont

from .config import Blog
from .storage import read_json, registrar, write_json
from .wordpress import WordPress

FONTES = Path(__file__).resolve().parent.parent / "assets" / "fonts"
PULAR = {"desentupebh"}
PALETAS = {  # (principal, destaque)
    "pata": ("#15803d", "#d97706"),
    "folha": ("#0f766e", "#f59e0b"),
    "cruz": ("#0e7490", "#f59e0b"),
    "mono": ("#1d4ed8", "#ea580c"),
}


def _f(nome: str, tam: int) -> ImageFont.FreeTypeFont:
    return ImageFont.truetype(str(FONTES / nome), tam)


def escolher_estilo(texto: str) -> str:
    t = (texto or "").lower()
    if re.search(r"\b(dog|dogs|cao|caes|cachorro|hund|chien|perro|pet|puppy|welpe)\b|c[aã]o|c[aã]es", t):
        return "pata"
    if re.search(r"gesund|sa[uú]de|salud|sant[eé]|health|medic|supplement|suplement|nutri|vitamin|wellness|bem-estar", t):
        return "cruz"
    if re.search(r"garden|jardin|plant|natur|herb|kr[aä]uter|green|casa|home|wood|madeira|holz", t):
        return "folha"
    return "mono"


def _icone(d: ImageDraw.ImageDraw, x: int, y: int, s: int, estilo: str, cor: str, cor2: str, inicial: str) -> None:
    """Quadrado arredondado com glifo branco."""
    d.rounded_rectangle((x, y, x + s, y + s), radius=int(s * 0.24), fill=cor)
    branco = "#ffffff"
    cx, cy = x + s / 2, y + s / 2
    if estilo == "pata":
        # almofada grande + 4 dedos
        d.ellipse((cx - s * .21, cy - s * .02, cx + s * .21, cy + s * .30), fill=branco)
        for dx, dy, r in ((-.27, -.06, .075), (-.09, -.22, .085), (.09, -.22, .085), (.27, -.06, .075)):
            d.ellipse((cx + dx * s - r * s, cy + dy * s - r * s * 1.2, cx + dx * s + r * s, cy + dy * s + r * s * 1.2), fill=branco)
    elif estilo == "cruz":
        a, b = s * .12, s * .34
        d.rounded_rectangle((cx - a, cy - b, cx + a, cy + b), radius=int(a * .6), fill=branco)
        d.rounded_rectangle((cx - b, cy - a, cx + b, cy + a), radius=int(a * .6), fill=branco)
        d.ellipse((cx + s * .22, cy - s * .38, cx + s * .36, cy - s * .24), fill=cor2)
    elif estilo == "folha":
        import math
        folha = Image.new("RGBA", (int(s), int(s)), (0, 0, 0, 0))
        fd = ImageDraw.Draw(folha)
        L, Hh = s * .64, s * .24
        x0, y0 = (s - L) / 2, s / 2
        top = [(x0 + L * t / 40, y0 - Hh * math.sin(math.pi * t / 40) ** 1.0) for t in range(41)]
        bot = [(x0 + L * t / 40, y0 + Hh * math.sin(math.pi * t / 40) ** 1.0) for t in reversed(range(41))]
        fd.polygon(top + bot, fill=branco)
        fd.line((x0 - s * .06, y0, x0 + L * .92, y0), fill=cor, width=max(2, int(s * .03)))
        folha = folha.rotate(40, resample=Image.BICUBIC, center=(s / 2, s / 2))
        d._image.paste(folha, (int(x), int(y)), folha)
    else:
        f = _f("Poppins-Bold.ttf", int(s * .62))
        w = d.textlength(inicial, font=f)
        d.text((cx - w / 2, cy - s * .43), inicial, font=f, fill=branco)


def gerar(nome: str, estilo: str, cor: str, cor2: str, destino: Path, escala: int = 3) -> tuple[Path, Path]:
    """Gera destino (logo horizontal) e destino-icone.png (quadrado 512)."""
    S = escala
    palavras = nome.strip().split()
    p1 = " ".join(palavras[:-1]) + " " if len(palavras) > 1 else ""
    p2 = palavras[-1] if palavras else nome
    f = _f("Poppins-Bold.ttf", 64 * S)
    tmp = ImageDraw.Draw(Image.new("RGBA", (10, 10)))
    w1, w2 = tmp.textlength(p1, font=f), tmp.textlength(p2, font=f)
    ic = 110 * S
    gap = 22 * S
    W, H = int(ic + gap + w1 + w2 + 12 * S), int(ic + 20 * S)
    im = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    _icone(d, 0, 10 * S, ic, estilo, cor, cor2, (palavras[0][:1] if palavras else "?").upper())
    ty = int(H / 2 - 64 * S * 0.78)
    d.text((ic + gap, ty), p1, font=f, fill="#1f2937")
    d.text((ic + gap + w1, ty), p2, font=f, fill=cor)
    bbox = im.getbbox()
    im = im.crop(bbox)
    im = im.resize((im.width // S * 2, im.height // S * 2), Image.LANCZOS)  # ~2x para telas retina
    destino.parent.mkdir(parents=True, exist_ok=True)
    im.save(destino, optimize=True)
    # icone do site (512x512)
    big = Image.new("RGBA", (512 * S, 512 * S), (0, 0, 0, 0))
    _icone(ImageDraw.Draw(big), 0, 0, 512 * S, estilo, cor, cor2, (palavras[0][:1] if palavras else "?").upper())
    icone = destino.with_name(destino.stem + "-icone.png")
    big.resize((512, 512), Image.LANCZOS).save(icone, optimize=True)
    return destino, icone


def _nome_do_site(blog: Blog, wp: WordPress, prefs: dict[str, Any]) -> str:
    n = (prefs.get("logo") or {}).get("marca") or prefs.get("marca")
    if n:
        return str(n)
    try:
        n = wp.session.get(f"{blog.url}/wp-json", timeout=30).json().get("name") or ""
    except Exception:  # noqa: BLE001
        n = ""
    if not n or "." in n:  # titulo que e so o dominio: usa o dominio sem a extensao
        n = (n or blog.url.split("//")[-1]).split(".")[0]
        n = re.sub(r"[-_]+", " ", n)
    return n.strip().title() if n.islower() else n.strip()


def aplicar(blog: Blog, forcar: bool = False) -> list[str]:
    if blog.key in PULAR:
        return ["site de aluguel: mantem a logo que ja tem"]
    pasta = blog.data_dir
    prefs = read_json(pasta / "preferencias.json", {})
    wp = WordPress(blog)
    cfg = prefs.get("logo") or {}
    nome = _nome_do_site(blog, wp, prefs)
    resumo = " ".join(str(read_json(pasta / "profile.json", {}).get(k, "")) for k in ("niche_summary", "audience")) + " " + str(blog.get("niche") or "")
    estilo = cfg.get("estilo") or escolher_estilo(resumo + " " + nome)
    cor, cor2 = cfg.get("cor") or PALETAS[estilo][0], cfg.get("cor2") or PALETAS[estilo][1]
    destino = pasta / "logo_marca.png"
    out = [f"marca: {nome} | icone: {estilo} | cores {cor}/{cor2}"]
    gerar(nome, estilo, cor, cor2, destino)
    icone = destino.with_name("logo_marca-icone.png")

    def sobe(f: Path, alt: str) -> int:
        m = wp.upload_media(f.read_bytes(), f"{blog.key.replace('_', '-')}-{f.name}", alt=alt, mime="image/png")
        return m["id"]

    lid, iid = sobe(destino, nome + " logo"), sobe(icone, nome + " icon")
    r = wp.session.post(f"{blog.url}/wp-json/autopilot/v1/logo", json={"logo_id": lid, "icone_id": iid, "altura": int(cfg.get("altura", 46))}, timeout=120)
    if r.status_code == 404:
        out.append("plugin antigo (sem /logo): rode a acao 'plugin' e tente de novo")
        return out
    r.raise_for_status()
    out += r.json().get("passos", [])
    # o tema mostra a logo sozinho? se nao, usa a imagem como fundo do link do nome do site
    try:
        import time as _t
        _t.sleep(2)
        pag = wp.session.get(f"{blog.url}/?bap={int(_t.time())}", timeout=60, headers={"Cache-Control": "no-cache"}).text
        if not re.search(r'<img[^>]+class="[^"]*(custom-logo|header-image)|class="[^"]*wp-block-site-logo', pag):
            r2 = wp.session.post(f"{blog.url}/wp-json/autopilot/v1/logo", json={"logo_id": lid, "altura": int(cfg.get("altura", 46)), "modo": "fundo"}, timeout=120)
            out.append("tema sem suporte a logo: imagem aplicada no link do nome do site" if r2.ok else f"modo fundo falhou: {r2.status_code}")
    except Exception as e:  # noqa: BLE001
        out.append(f"conferencia do cabecalho: {str(e)[:100]}")
    # temas de blocos: garante o bloco da logo no cabecalho (no lugar do titulo do site)
    base = f"{blog.url}/wp-json/wp/v2"
    try:
        t = wp.session.get(f"{base}/template-parts", params={"context": "edit", "per_page": 100, "_fields": "id,slug,content"}, timeout=60)
        for tp in (t.json() if t.ok and isinstance(t.json(), list) else []):
            raw = ((tp.get("content") or {}).get("raw") or "") if isinstance(tp.get("content"), dict) else ""
            if tp.get("slug") == "header" and raw and "wp:site-logo" not in raw and "wp:site-title" in raw:
                novo = re.sub(r"<!-- wp:site-title(?: \{[^}]*\})? /-->", '<!-- wp:site-logo {"width":170,"shouldSyncIcon":false} /-->', raw, count=1)
                u = wp.session.post(f"{base}/template-parts/{tp['id']}", json={"content": novo}, timeout=60)
                out.append(f"cabecalho do tema com bloco da logo: {'ok' if u.ok else u.status_code}")
    except Exception as e:  # noqa: BLE001
        out.append(f"cabecalho: {str(e)[:100]}")
    write_json(pasta / "marca.json", {"nome": nome, "estilo": estilo, "cor": cor, "cor2": cor2, "logo_id": lid})
    registrar(pasta, "logomarca aplicada", nome, blog.url, out)
    return out


# ---- icone do site (favicon) forte: quadrado inteiro vermelho + circulo amarelo, sem cantos transparentes ----
VERMELHO, AMARELO = "#E11D2E", "#FFC300"


def gerar_favicon(nome: str, estilo: str, destino: Path, fundo: str = VERMELHO, destaque: str = AMARELO) -> Path:
    """512x512 opaco (sem transparencia: no Google o fundo transparente vira branco e o icone some). Circulo de destaque
    com a inicial (ou a pata) na cor do fundo: contraste maximo e continua legivel em 16 px e quando o Google corta em circulo."""
    S = 3
    t = 512 * S
    im = Image.new("RGB", (t, t), fundo)
    d = ImageDraw.Draw(im)
    r = int(t * 0.40)
    c = t // 2
    d.ellipse((c - r, c - r, c + r, c + r), fill=destaque)
    if estilo == "pata":
        s_ = t
        cx, cy = c, c + int(t * .04)
        d.ellipse((cx - s_ * .15, cy - s_ * .02, cx + s_ * .15, cy + s_ * .21), fill=fundo)
        for dx, dy, rr in ((-.19, -.04, .055), (-.065, -.155, .06), (.065, -.155, .06), (.19, -.04, .055)):
            d.ellipse((cx + dx * s_ - rr * s_, cy + dy * s_ - rr * s_ * 1.2, cx + dx * s_ + rr * s_, cy + dy * s_ + rr * s_ * 1.2), fill=fundo)
    else:
        ini = (nome.strip()[:1] or "?").upper()
        f = _f("Poppins-Bold.ttf", int(t * 0.52))
        bb = d.textbbox((0, 0), ini, font=f)
        d.text((c - (bb[0] + bb[2]) / 2, c - (bb[1] + bb[3]) / 2), ini, font=f, fill=fundo)
    destino.parent.mkdir(parents=True, exist_ok=True)
    im.resize((512, 512), Image.LANCZOS).save(destino, optimize=True)
    return destino


def aplicar_favicon(blog: Blog) -> list[str]:
    pasta = blog.data_dir
    wp = WordPress(blog)
    m = read_json(pasta / "marca.json", {})
    prefs = read_json(pasta / "preferencias.json", {})
    nome = m.get("nome") or _nome_do_site(blog, wp, prefs)
    estilo = "pata" if m.get("estilo") == "pata" else "letra"
    arq = gerar_favicon(nome, estilo, pasta / "favicon_forte.png")
    up = wp.upload_media(arq.read_bytes(), f"{blog.key.replace('_', '-')}-favicon-forte.png", alt=f"{nome} icon", mime="image/png")
    r = wp.session.post(f"{blog.url}/wp-json/autopilot/v1/logo", json={"icone_id": up["id"]}, timeout=120)
    r.raise_for_status()
    m["favicon_id"] = up["id"]
    write_json(pasta / "marca.json", m)
    out = [f"favicon forte (vermelho/amarelo, {estilo}) aplicado: anexo {up['id']}"] + r.json().get("passos", [])
    registrar(pasta, "favicon forte", nome, blog.url, out)
    return out
