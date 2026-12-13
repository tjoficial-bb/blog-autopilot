"""Mapa de artigos equivalentes entre os sites do brasmed (de, fr, es-MX) e hreflang no <head> de cada artigo."""
from __future__ import annotations

import html

from . import llm
from .storage import read_json, write_json
from .wordpress import WordPress

GRUPO = {"brasmed": "de", "brasmed_fr": "fr", "brasmed_mx": "es-MX"}
SCHEMA = {"type": "object", "properties": {"pares": {"type": "array", "items": {"type": "object", "properties": {
    "base": {"type": "integer"}, "outro": {"type": "integer"}}, "required": ["base", "outro"], "additionalProperties": False}}},
    "required": ["pares"], "additionalProperties": False}


def _posts(blog):
    try:
        ps = WordPress(blog).all_posts()
    except Exception:  # noqa: BLE001
        ps = WordPress(blog, auth=False).all_posts()
    return [{"id": p["id"], "url": p["link"], "t": html.unescape(p["title"]["rendered"])} for p in ps]


def mapear(blogs) -> list[dict]:
    """Casa os artigos do brasmed.de com os equivalentes dos outros idiomas (mesmo assunto), por titulo.
    Devolve grupos: [{'brasmed': (id, url), 'brasmed_mx': (id, url), ...}]"""
    base_k = "brasmed"
    base = _posts(blogs[base_k])
    grupos = {i: {base_k: (p["id"], p["url"])} for i, p in enumerate(base)}
    for k in GRUPO:
        if k == base_k or k not in blogs:
            continue
        try:
            lst = _posts(blogs[k])
        except Exception as e:  # noqa: BLE001
            print(f'[{k}] hreflang: nao consegui ler os artigos ({str(e)[:80]})')
            continue
        res = llm.structured(
            "Lista A (alemao, site base):\n" + "\n".join(f"{i}. {p['t']}" for i, p in enumerate(base)) +
            f"\n\nLista B ({GRUPO[k]}):\n" + "\n".join(f"{i}. {p['t']}" for i, p in enumerate(lst)) +
            "\n\nLigue cada artigo da lista B ao artigo da lista A que trata do MESMO assunto (traducao/equivalente). "
            "So pares em que voce tem certeza; ignore o resto. Um artigo de A so pode ter um par.",
            SCHEMA, max_tokens=8000, tag="hreflang")
        usados, usados_b = set(), set()
        for par in res.get("pares", []):
            a, b = par["base"], par["outro"]
            if 0 <= a < len(base) and 0 <= b < len(lst) and a not in usados and b not in usados_b:
                usados.add(a)
                usados_b.add(b)
                grupos[a][k] = (lst[b]["id"], lst[b]["url"])
    return [g for g in grupos.values() if len(g) > 1]


def aplicar(blogs, so_ver: bool = False) -> list[str]:
    out = []
    grupos = mapear(blogs)
    por_site: dict[str, dict] = {}
    for g in grupos:
        for k, (pid, _) in g.items():
            por_site.setdefault(k, {})[pid] = {GRUPO[o]: u for o, (_, u) in g.items() if o != k}
    write_json(blogs["brasmed"].data_dir.parent / "hreflang.json", por_site)
    for k, m in por_site.items():
        out.append(f"[{k}] {len(m)} artigos com equivalente em outro idioma")
        if so_ver:
            continue
        try:
            wp = WordPress(blogs[k])
            r = wp.session.post(f"{blogs[k].url.rstrip('/')}/wp-json/autopilot/v1/hreflang", json={"self": GRUPO[k], "mapa": m}, timeout=90)
            out.append(f"[{k}] hreflang enviado: HTTP {r.status_code} {r.text[:60]}")
        except Exception as e:  # noqa: BLE001
            out.append(f"[{k}] hreflang nao enviado: {str(e)[:80]}")
    return out
