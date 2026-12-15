"""Poe a foto OFICIAL do produto (feed da rede ou packshot do material do produtor) nos artigos ja publicados.

Fontes, na ordem: feed do NutriProfits (foto oficial) -> imagem do catalogo -> packshot da pagina oficial do produtor.
Redes: NutriProfits, Digistore24, ClickBank, BuyGoods, MaxWeb, WebVork, AdCombo (o dono confirmou que ha autorizacao dos produtores).
A foto leva para o link de afiliado (rel sponsored nofollow) e entra antes do primeiro bloco com o link do produto.
"""
from __future__ import annotations

import html
import io
import re

import requests
from bs4 import BeautifulSoup

from . import nutriprofits, product_media
from .storage import read_json, write_json
from .wordpress import WordPress

REDES = ("nutriprofits", "digistore24", "clickbank", "buygoods", "maxweb", "webvork", "adcombo", "smartadv")  # dono autorizou em 14/12
LEGENDA = {"de": "Produktbild: Hersteller", "en": "Product image: manufacturer", "es": "Imagen del producto: fabricante", "fr": "Image du produit : fabricant"}


def _imagem_wp(blog, p, wp) -> str:
    cache = read_json(blog.data_dir / "media.json", {})
    if p.id in cache and cache[p.id].get("url"):
        return cache[p.id]["url"]
    data, mime = None, "image/jpeg"
    url = ""
    if p.network == "nutriprofits":
        url = nutriprofits.por_link(p.hoplink).get("imagem", "") or nutriprofits.por_nome(p.name).get("imagem", "")
    if not url:
        raw_cat = next((x for x in read_json(blog.data_dir / "produtos.json", []) if x.get("id") == p.id), {})
        url = p.image_url or raw_cat.get("imagem") or raw_cat.get("image_url") or ""
    if url:
        try:
            r = requests.get(url, timeout=40, headers=product_media.UA)
            if r.ok and len(r.content) > 2000:
                data = r.content
                mime = r.headers.get("content-type", "image/jpeg").split(";")[0]
        except Exception:  # noqa: BLE001
            data = None
    if not data:
        return product_media.wp_image_url(blog, p, wp) or ""
    ext = "png" if "png" in mime else "jpg"
    m = wp.upload_media(data, f"{p.id}.{ext}", alt=p.name, mime=mime)
    cache[p.id] = {"id": m.get("id"), "url": m.get("source_url")}
    write_json(blog.data_dir / "media.json", cache)
    return m.get("source_url") or ""


def run(blog, limite: int = 40) -> list[str]:
    wp = WordPress(blog)
    prods = [p for p in blog.products if p.network in REDES and p.hoplink]
    out, feitos = [], 0
    lang = str(blog.language_code)[:2]
    for post in wp.all_posts():
        if feitos >= limite:
            break
        raw = wp.get_post(post["id"])["content"]["raw"]
        if "bap-pfoto" in raw:
            continue
        sopa = BeautifulSoup(raw, "html.parser")
        achado = None
        for a in sopa.find_all("a", href=True):
            for p in prods:
                if a["href"].startswith(p.hoplink.split("?")[0].rstrip("/")):
                    achado = (a, p)
                    break
            if achado:
                break
        if not achado:
            continue
        a, p = achado
        try:
            img = _imagem_wp(blog, p, wp)
        except Exception as e:  # noqa: BLE001
            out.append(f"{post['link']}: sem foto ({type(e).__name__})")
            continue
        if not img:
            out.append(f"{post['link']}: {p.name} sem foto")
            continue
        no = a
        while no.parent is not None and no.parent.name not in ("[document]", "body"):
            no = no.parent
        fig = BeautifulSoup(
            f'<figure class="bap-pfoto" style="text-align:center;margin:20px 0"><a href="{html.escape(a["href"], quote=True)}" rel="sponsored nofollow noopener" target="_blank">'
            f'<img src="{html.escape(img, quote=True)}" alt="{html.escape(p.name)}" loading="lazy" style="max-width:320px;width:100%;height:auto"></a>'
            f'<figcaption style="font-size:.8em;color:#666">{html.escape(LEGENDA.get(lang, LEGENDA["en"]))}</figcaption></figure>', "html.parser")
        no.insert_before(fig)
        novo = str(sopa)
        if "<!-- wp:" in raw:
            novo = novo.replace('<figure class="bap-pfoto"', '<!-- wp:html --><figure class="bap-pfoto"', 1).replace("</figure>", "</figure><!-- /wp:html -->", 1) \
                if novo.count('class="bap-pfoto"') == 1 else novo
        wp.update_post(post["id"], {"content": novo})
        feitos += 1
        out.append(f"{post['link']}: foto de {p.name}")
    try:
        wp.session.post(f"{blog.url}/wp-json/autopilot/v1/purge", timeout=60)
    except Exception:  # noqa: BLE001
        pass
    out.append(f"{blog.key}: {feitos} artigos com foto de produto")
    return out
