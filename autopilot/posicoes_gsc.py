"""Posicao real no Google por palavra, direto do Search Console (gratis, sem DataForSEO).

Mostra, por palavra: posicao media em 28 e 7 dias, impressoes (quanto mais, mais confiavel), cliques,
posicao por pais e por aparelho e a pagina que aparece. A posicao do Search Console e uma MEDIA das vezes em que
o site apareceu, de cada cidade e aparelho; por isso difere de uma busca isolada em ferramenta de VPN.
"""
from __future__ import annotations

from datetime import datetime

from . import seo_data
from .config import Blog
from .storage import write_json


def rodar(blog: Blog) -> str:
    svc = seo_data._gsc(write=True) or seo_data._gsc()
    prop = blog.get("gsc_property")
    if not svc or not prop:
        return "sem Search Console configurado"
    q28 = seo_data._gsc_query(svc, prop, ["query"], days=28, limit=5000)
    q7 = {r["query"]: r for r in seo_data._gsc_query(svc, prop, ["query"], days=7, limit=5000)}
    qpais = seo_data._gsc_query(svc, prop, ["query", "country"], days=28, limit=5000)
    qdev = seo_data._gsc_query(svc, prop, ["query", "device"], days=28, limit=5000)
    qpag = seo_data._gsc_query(svc, prop, ["query", "page"], days=28, limit=5000)
    pais: dict[str, list] = {}
    for r in qpais:
        pais.setdefault(r["query"], []).append(r)
    dev: dict[str, dict] = {}
    for r in qdev:
        dev.setdefault(r["query"], {})[r["device"].lower()] = r["posicao"]
    pag: dict[str, dict] = {}
    for r in qpag:
        if r["query"] not in pag or r["impressoes"] > pag[r["query"]]["impressoes"]:
            pag[r["query"]] = r
    linhas = []
    for r in sorted(q28, key=lambda x: -x["impressoes"])[:1500]:
        k = r["query"]
        p = sorted(pais.get(k, []), key=lambda x: -x["impressoes"])[:3]
        linhas.append({
            "q": k, "pos": r["posicao"], "imp": r["impressoes"], "cli": r["cliques"],
            "pos7": (q7.get(k) or {}).get("posicao"), "imp7": (q7.get(k) or {}).get("impressoes", 0),
            "paises": [{"pais": x["country"].upper(), "pos": x["posicao"], "imp": x["impressoes"]} for x in p],
            "disp": dev.get(k, {}), "pagina": (pag.get(k) or {}).get("page", ""),
        })
    write_json(blog.data_dir / "posicoes_gsc.json", {"atualizado": datetime.now().isoformat(timespec="seconds"), "dias": 28, "palavras": linhas})
    return f"{len(linhas)} palavras"
