"""Auditoria do conteudo publicado: artigos curtos e artigos sem link de afiliado/produto (le os posts ao vivo)."""
from __future__ import annotations

import html as _h
import os
import re
from datetime import date

from .storage import read_json, write_json
from .wordpress import WordPress

AFF = re.compile(r"hop\.clickbank|digistore24\.com|amzn\.to|amazon\.[a-z.]+/[^\"' ]*tag=|awin1\.com|tidd\.ly|hotmart|kiwify|mykajabi|"
                 r"rel=\"[^\"]*sponsored|class=\"[^\"]*bap-(?:btn|cta|prod)", re.I)
MIN_PALAVRAS = 1200


def _palavras(h: str) -> int:
    t = re.sub(r"<(script|style)[^>]*>.*?</\1>", " ", h, flags=re.S | re.I)
    return len(_h.unescape(re.sub(r"<[^>]+>", " ", t)).split())


def auditar(b, lead: bool = False) -> dict:
    wp = WordPress(b)
    try:
        prods = read_json(b.data_dir / "produtos.json", [])
        prods = prods if isinstance(prods, list) else prods.get("produtos", [])
    except Exception:  # noqa: BLE001
        prods = []
    hosts = {re.sub(r"^https?://([^/]+).*$", r"\1", p.get("hoplink", "")) for p in prods if p.get("hoplink")}
    hosts.discard("")
    itens = []
    for p in wp.all_posts():
        raw = (p.get("content") or {}).get("rendered", "")
        w = _palavras(raw)
        n_aff = len(AFF.findall(raw)) + sum(raw.count(h) for h in hosts)
        itens.append({"id": p["id"], "slug": p["slug"], "titulo": _h.unescape(re.sub(r"<[^>]+>", "", (p.get("title") or {}).get("rendered", "")))[:90],
                      "palavras": w, "afiliado": n_aff, "link": p.get("link")})
    curtos = sorted([i for i in itens if i["palavras"] < MIN_PALAVRAS], key=lambda i: i["palavras"])
    sem = [i for i in itens if i["afiliado"] == 0]
    res = {"data": str(date.today()), "total": len(itens), "minimo_palavras": MIN_PALAVRAS, "curtos": curtos, "sem_afiliado": sem,
           "mediana": sorted(i["palavras"] for i in itens)[len(itens) // 2] if itens else 0, "lead": lead}
    write_json(b.data_dir / "auditoria_conteudo.json", res)
    return res


def rodar(blogs, so: str = "") -> list[str]:
    out = []
    for key, b in blogs.items():
        if (so and key != so) or not os.getenv(b.get("wp_password_env") or "", ""):
            continue
        try:
            lead = bool(read_json(b.data_dir / "lead_prefs.json", {}))
            r = auditar(b, lead)
            out.append(f"[{key}] {r['total']} posts | mediana {r['mediana']} palavras | {len(r['curtos'])} abaixo de {MIN_PALAVRAS} | {len(r['sem_afiliado'])} sem link de afiliado")
            for i in r["curtos"][:12]:
                out.append(f"[{key}]   CURTO {i['palavras']}p aff={i['afiliado']} {i['slug']}")
            for i in r["sem_afiliado"][:40]:
                out.append(f"[{key}]   SEM-AFF {i['palavras']}p {i['slug']}")
        except Exception as e:  # noqa: BLE001
            out.append(f"[{key}] auditoria: erro {str(e)[:120]}")
    return out
