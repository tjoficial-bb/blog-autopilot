"""Feed de dados do NutriProfits (RSS/Google Base): produto, descricao, imagem e preco de cada oferta.

A URL do feed (tem uma chave) fica no Secret NUTRIPROFITS_FEED_URL, nunca no repositorio. E so catalogo:
nao traz vendas nem conversoes (isso e o postback). Usado para dar foto e descricao aos artigos dos produtos NutriProfits.
"""
from __future__ import annotations

import os
import re
import xml.etree.ElementTree as ET

import requests

from .config import DATA_DIR
from .storage import now, read_json, write_json

G = "{http://base.google.com/ns/1.0}"
ARQ = DATA_DIR / "ofertas" / "nutriprofits_feed.json"


def baixar() -> int:
    u = os.getenv("NUTRIPROFITS_FEED_URL", "").strip()
    if not u:
        print("[nutriprofits] Secret NUTRIPROFITS_FEED_URL ausente")
        return 0
    r = requests.get(u, timeout=120)
    print(f"[nutriprofits] feed HTTP {r.status_code}, {len(r.content)} bytes")
    if not r.ok:
        return 0
    raiz = ET.fromstring(r.content)
    itens = []
    for it in raiz.iter("item"):
        t = lambda n: (it.findtext(G + n) or it.findtext(n) or "").strip()  # noqa: E731
        itens.append({"id": t("id"), "titulo": t("title"), "link": t("link"), "imagem": t("image_link"), "preco": t("price"),
                      "descricao": re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", t("description"))).strip()})
    write_json(ARQ, {"atualizado": now(), "itens": itens})
    return len(itens)


def por_link(link: str) -> dict:
    """Item do feed cujo link curto (nplink.net/xxxx) e o mesmo do hoplink do catalogo."""
    cod = re.sub(r"[?#].*$", "", str(link or "")).rstrip("/").split("/")[-1]
    if not cod:
        return {}
    for x in read_json(ARQ, {}).get("itens", []):
        if x["link"].rstrip("/").endswith("/" + cod):
            return x
    return {}


def por_nome(nome: str) -> dict:
    """Plano B: item do feed com o mesmo nome (ex.: o link do catalogo e de outro pais)."""
    n = re.sub(r"^nuvialab\s+|[^a-z0-9 ]", "", str(nome or "").lower()).strip()
    if len(n) < 4:
        return {}
    for x in read_json(ARQ, {}).get("itens", []):
        t = re.sub(r"^nuvialab\s+|[^a-z0-9 ]", "", x["titulo"].lower()).strip()
        if t == n or t.startswith(n) or n.startswith(t):
            return x
    return {}
