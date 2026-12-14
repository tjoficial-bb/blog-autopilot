"""Foto do produto tirada da pagina oficial do produtor (packshot), com cache por blog.

Uso permitido: material promocional do proprio produtor, usado para promover o produto
como afiliado (Digistore24 e NutriProfits oferecem esse material aos afiliados).
"""
from __future__ import annotations

import io
import re
from typing import Any
from urllib.parse import urljoin

import requests
from PIL import Image

from .config import Blog, Product
from .storage import read_json, write_json

UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                    "(KHTML, like Gecko) Chrome/131.0 Safari/537.36",
      "Accept-Language": "de,en;q=0.8"}
GOOD = re.compile(r"product|produkt|bottle|flasche|dose|pack|box|bundle|jar|tube|1x|3x|6x|packshot|mockup|"
                  r"frasco|caps|kapsel|gelul|botell", re.I)
BAD = re.compile(r"logo|icon|flag|payment|paypal|visa|master|badge|star|avatar|testimonial|review|seal|siegel|"
                 r"guarantee|garantie|arrow|banner-bg|background|sprite|favicon|trustpilot|shipping|truck|\.svg", re.I)


def sales_page_url(product: Product) -> str | None:
    page = getattr(product, "sales_page", "") or ""
    if page:
        return page
    hl = product.hoplink or ""
    m = re.search(r"\.([a-z0-9]+)\.hop\.clickbank\.net", hl)
    if m:  # ClickBank: abre a pagina do vendedor com um apelido de afiliado generico (nao gera clique do dono)
        try:
            return requests.get(f"http://semafiliado.{m.group(1)}.hop.clickbank.net", headers=UA, timeout=30, allow_redirects=True).url
        except Exception:  # noqa: BLE001
            return None
    if "buygoods" in hl or str(getattr(product, "network", "")) == "buygoods":
        return hl.split("?")[0]
    m = re.search(r"checkout-ds24\.com/redir/(\d+)", product.hoplink or "")
    if m:  # Digistore24: o redir sem afiliado leva a pagina do produtor
        try:
            r = requests.get(f"https://www.checkout-ds24.com/redir/{m.group(1)}", headers=UA,
                             timeout=30, allow_redirects=True)
            return r.url
        except Exception:  # noqa: BLE001
            return None
    return None


def candidates(page_url: str, html: str) -> list[str]:
    urls: list[str] = []
    for prop in ("og:image", "twitter:image"):
        m = re.search(rf'<meta[^>]+(?:property|name)=["\']{prop}["\'][^>]+content=["\']([^"\']+)', html, re.I) \
            or re.search(rf'<meta[^>]+content=["\']([^"\']+)["\'][^>]+(?:property|name)=["\']{prop}', html, re.I)
        if m:
            urls.append(m.group(1))
    for m in re.finditer(r'<img[^>]+>', html, re.I):
        tag = m.group(0)
        src = re.search(r'(?:data-src|data-lazy-src|src)=["\']([^"\']+)', tag)
        if not src or src.group(1).startswith("data:"):
            continue
        alt = (re.search(r'alt=["\']([^"\']*)', tag) or [None, ""])[1]
        urls.append(src.group(1) + "#alt=" + alt)
    out, seen = [], set()
    for u in urls:
        full = urljoin(page_url, u.split("#alt=")[0])
        if full not in seen and not BAD.search(full):
            seen.add(full)
            out.append(full + ("#alt=" + u.split("#alt=")[1] if "#alt=" in u else ""))
    return out[:25]


def score(url: str, img: Image.Image, name: str) -> float:
    w, h = img.size
    if w < 250 or h < 250:
        return -1
    ratio = w / h
    s = min(w * h, 900 * 900) / 1e5
    if 0.55 <= ratio <= 1.5:
        s += 6
    if GOOD.search(url):
        s += 8
    words = [x for x in re.findall(r"[a-z]{4,}", name.lower())]
    if any(x in url.lower() for x in words):
        s += 10
    if img.mode in ("RGBA", "LA") or "transparency" in img.info:
        s += 5
    return s


def fetch_packshot(product: Product) -> bytes | None:
    page = sales_page_url(product)
    if not page:
        return None
    try:
        r = requests.get(page, headers=UA, timeout=40)
        r.raise_for_status()
    except Exception:  # noqa: BLE001
        return None
    best, best_s = None, 0.0
    for u in candidates(r.url, r.text)[:15]:
        try:
            data = requests.get(u.split("#alt=")[0], headers=UA, timeout=30).content
            img = Image.open(io.BytesIO(data))
            img.load()
        except Exception:  # noqa: BLE001
            continue
        s = score(u, img, product.name)
        if s > best_s:
            best, best_s = img, s
    if best is None:
        return None
    best = best.convert("RGBA")
    best.thumbnail((900, 900))
    out = io.BytesIO()
    best.save(out, "PNG", optimize=True)
    return out.getvalue()


def get_packshot(blog: Blog, product: Product, force: bool = False) -> bytes | None:
    """Packshot com cache em data/<blog>/media/<produto>.png (busca so uma vez)."""
    d = blog.data_dir / "media"
    d.mkdir(exist_ok=True)
    f = d / f"{product.id}.png"
    if f.exists() and (f.stat().st_size > 0 or not force):
        return f.read_bytes() if f.stat().st_size > 0 else None
    data = fetch_packshot(product)
    f.write_bytes(data or b"")  # arquivo vazio = ja tentou e nao achou
    return data


def wp_image_url(blog: Blog, product: Product, wp: Any) -> str | None:
    """Sobe o packshot uma vez para o WordPress e guarda a URL."""
    cache_f = blog.data_dir / "media.json"
    cache: dict[str, Any] = read_json(cache_f, {})
    if product.id in cache:
        return cache[product.id].get("url")
    data = get_packshot(blog, product)
    if not data or wp is None:
        return None
    m = wp.upload_media(data, f"{product.id}.png", alt=product.name, mime="image/png")
    cache[product.id] = {"id": m.get("id"), "url": m.get("source_url")}
    write_json(cache_f, cache)
    return m.get("source_url")
