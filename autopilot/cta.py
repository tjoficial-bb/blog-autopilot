"""Blocos de CTA de afiliado (HTML com estilo inline: funcionam em qualquer tema).

O Claude escreve o TEXTO dos CTAs (adaptado ao artigo e ao idioma);
este modulo monta o HTML, o link com rastreio e coloca nos marcadores:
<!--CTA:top-->  <!--CTA:mid-->  <!--CTA:box-->  <!--CTA:final-->
"""
from __future__ import annotations

import html as h
import re
from typing import Any

from .config import Product

PLACEMENTS = ["top", "mid", "box", "final"]

ACCENT = "#e8590c"      # laranja forte (botao)
ACCENT_DARK = "#c2410c"
SOFT = "#fff7ed"        # fundo da caixa

LABELS = {
    "de": {"official": "Zur offiziellen Website", "secure": "Sichere Bestellung beim Hersteller",
           "ad": "Anzeige"},
    "fr": {"official": "Vers le site officiel", "secure": "Commande sécurisée chez le fabricant",
           "ad": "Publicité"},
    "en": {"official": "Visit the official website", "secure": "Secure order from the manufacturer",
           "ad": "Ad"},
    "es": {"official": "Ir al sitio oficial", "secure": "Compra segura con el fabricante",
           "ad": "Publicidad"},
}

CTA_COPY_SCHEMA = {
    "type": "object",
    "description": "Textos dos CTAs, no idioma do artigo. Persuasivos, sem prometer cura.",
    "properties": {
        "top": {"type": "object", "properties": {
            "headline": {"type": "string"}, "text": {"type": "string"}, "button": {"type": "string"}},
            "required": ["headline", "text", "button"]},
        "mid": {"type": "object", "properties": {
            "text": {"type": "string"}, "button": {"type": "string"}},
            "required": ["text", "button"]},
        "box": {"type": "object", "properties": {
            "headline": {"type": "string"},
            "bullets": {"type": "array", "items": {"type": "string"}},
            "button": {"type": "string"}},
            "required": ["headline", "bullets", "button"]},
        "final": {"type": "object", "properties": {
            "headline": {"type": "string"}, "text": {"type": "string"},
            "urgency": {"type": "string"}, "button": {"type": "string"}},
            "required": ["headline", "text", "urgency", "button"]},
        "sticky": {"type": "object", "properties": {
            "text": {"type": "string"}, "button": {"type": "string"}},
            "required": ["text", "button"]},
    },
    "required": ["top", "mid", "box", "final", "sticky"],
}


def _e(s: str) -> str:
    return h.escape(s or "", quote=True)


def _button(url: str, label: str, big: bool = False) -> str:
    pad = "18px 34px" if big else "14px 28px"
    size = "20px" if big else "17px"
    return (
        f'<a class="bap-btn" href="{_e(url)}" target="_blank" rel="nofollow sponsored noopener" '
        f'style="display:inline-block;background:{ACCENT};color:#fff;font-weight:800;'
        f'font-size:{size};padding:{pad};border-radius:10px;text-decoration:none;'
        f'box-shadow:0 6px 0 {ACCENT_DARK};line-height:1.2;">{_e(label)} &rarr;</a>'
    )


def _img(product: Product, url: str, size: int) -> str:
    if not getattr(product, "image_url", ""):
        return ""
    return (f'<a class="bap-imglink" href="{_e(url)}" target="_blank" rel="nofollow sponsored noopener">'
            f'<img src="{_e(product.image_url)}" alt="{_e(product.name)}" loading="lazy" '
            f'style="max-height:{size}px;max-width:100%;width:auto;height:auto;display:block;margin:0 auto 14px;"></a>')


def render(placement: str, copy: dict[str, Any], product: Product, url: str, lang: str) -> str:
    L = LABELS.get(lang, LABELS["en"])
    c = copy.get(placement, {})
    if placement == "top":
        return (
            f'<div class="bap-cta bap-top" style="border:2px solid {ACCENT};background:{SOFT};'
            f'border-radius:14px;padding:22px;margin:28px 0;overflow:hidden;">'
            + (f'<div style="float:right;width:130px;margin:0 0 8px 16px;">{_img(product, url, 130)}</div>'
               if product.image_url else "") +
            f'<p style="margin:0 0 6px;font-size:12px;text-transform:uppercase;color:#9a3412;'
            f'letter-spacing:.06em;">{_e(L["ad"])} · {_e(product.name)}</p>'
            f'<p style="margin:0 0 8px;font-size:21px;font-weight:800;color:#1c1917;">{_e(c.get("headline"))}</p>'
            f'<p style="margin:0 0 16px;color:#44403c;">{_e(c.get("text"))}</p>'
            f'{_button(url, c.get("button") or L["official"])}'
            + (f'<div style="clear:both"></div>' if product.image_url else "") + '</div>'
        )
    if placement == "mid":
        return (
            f'<div class="bap-cta bap-mid" style="border-left:6px solid {ACCENT};background:#fafaf9;'
            f'padding:18px 20px;margin:28px 0;border-radius:6px;">'
            f'<p style="margin:0 0 12px;font-size:18px;color:#1c1917;"><strong>👉 {_e(c.get("text"))}</strong></p>'
            f'{_button(url, c.get("button") or L["official"])}</div>'
        )
    if placement == "box":
        bullets = "".join(
            f'<li style="margin:0 0 8px;padding-left:30px;position:relative;">'
            f'<span style="position:absolute;left:0;color:#16a34a;font-weight:900;">✔</span>{_e(b)}</li>'
            for b in c.get("bullets", [])[:6]
        )
        guarantee = (f'<p style="margin:14px 0 0;font-size:14px;color:#166534;">🛡️ {_e(product.guarantee)}</p>'
                     if product.guarantee and "TODO" not in product.guarantee else "")
        return (
            f'<div class="bap-cta bap-box" style="background:#fff;border:1px solid #e7e5e4;'
            f'box-shadow:0 10px 30px rgba(0,0,0,.08);border-radius:16px;padding:26px;margin:34px 0;">'
            f'{_img(product, url, 200)}'
            f'<p style="margin:0 0 14px;font-size:22px;font-weight:800;color:#1c1917;">{_e(c.get("headline"))}</p>'
            f'<ul style="list-style:none;margin:0 0 20px;padding:0;color:#292524;">{bullets}</ul>'
            f'<div style="text-align:center;">{_button(url, c.get("button") or L["official"], big=True)}'
            f'<p style="margin:10px 0 0;font-size:13px;color:#78716c;">🔒 {_e(L["secure"])}</p></div>'
            f'{guarantee}</div>'
        )
    if placement == "final":
        offer = (f'<p style="margin:0 0 16px;font-weight:700;color:#fde68a;">{_e(product.offer)}</p>'
                 if product.offer and "TODO" not in product.offer else "")
        return (
            f'<div class="bap-cta bap-final" style="background:linear-gradient(135deg,#1c1917,#44403c);'
            f'color:#fff;border-radius:18px;padding:30px;margin:36px 0;text-align:center;">'
            + (f'<div style="background:#fff7ed;border-radius:14px;padding:14px;display:inline-block;margin:0 auto 18px;">'
               f'{_img(product, url, 170)}</div>' if product.image_url else "") +
            f'<p style="margin:0 0 10px;font-size:24px;font-weight:800;color:#fff;">{_e(c.get("headline"))}</p>'
            f'<p style="margin:0 0 14px;color:#e7e5e4;">{_e(c.get("text"))}</p>'
            f'<p style="margin:0 0 18px;color:#fdba74;font-weight:700;">⏳ {_e(c.get("urgency"))}</p>'
            f'{offer}{_button(url, c.get("button") or L["official"], big=True)}</div>'
        )
    raise ValueError(placement)


def render_sticky(copy: dict[str, Any], url: str) -> str:
    """Barra fixa no rodape (so aparece no celular, via CSS do plugin helper)."""
    c = copy.get("sticky", {})
    return (
        f'<div class="bap-sticky" style="display:none;">'
        f'<span>{_e(c.get("text"))}</span>'
        f'<a href="{_e(url)}" target="_blank" rel="nofollow sponsored noopener">{_e(c.get("button"))}</a></div>'
    )


def inject(html_body: str, copy: dict[str, Any], product: Product, tracking_id: str, lang: str) -> str:
    url = product.link(tracking_id)
    for p in PLACEMENTS:
        marker = f"<!--CTA:{p}-->"
        block = render(p, copy, product, url, lang)
        if marker in html_body:
            html_body = html_body.replace(marker, block, 1)
            html_body = html_body.replace(marker, "")  # remove duplicados
        elif p == "top":
            # depois do 2o paragrafo
            parts = re.split(r"(</p>)", html_body, maxsplit=2)
            if len(parts) >= 5:
                html_body = "".join(parts[:4]) + block + "".join(parts[4:])
            else:
                html_body = block + html_body
        elif p == "final":
            html_body += block
        elif p in ("mid", "box"):
            # antes do 3o / 5o H2
            n = 3 if p == "mid" else 5
            idx = [m.start() for m in re.finditer(r"<h2", html_body)]
            if len(idx) >= n:
                html_body = html_body[: idx[n - 1]] + block + html_body[idx[n - 1]:]
    return html_body + render_sticky(copy, url)


def pick_product(products: list[Product], product_id: str | None, text: str) -> Product | None:
    if product_id:
        for p in products:
            if p.id == product_id:
                return p
    low = text.lower()
    best, score = None, 0
    for p in products:
        s = sum(low.count(t.lower()) for t in p.topics)
        if s > score:
            best, score = p, s
    return best
