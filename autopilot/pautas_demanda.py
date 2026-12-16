"""Pautas a partir da demanda real (Planejador do Google) x ofertas disponiveis (oportunidades.json).
Blogs que ja existem recebem as melhores buscas na FRENTE da fila (rascunho, como sempre); paises sem blog ainda
guardam a lista em data/mercados/pautas_<PAIS>.json para o dia em que o site for ligado.
Temas sensiveis (pressao alta, glicemia, emagrecimento, colesterol, saude do homem) ficam de fora da fila automatica."""
from __future__ import annotations

from datetime import datetime

from . import keywords
from .config import DATA_DIR
from .planner import PROIBIDOS
from .storage import read_json, write_json

BLOG_DO_PAIS = {"US": "mywebsite_en", "DE": "brasmed", "AT": "brasmed", "CH": "brasmed", "MX": "brasmed_mx", "FR": "brasmed_fr"}
PAISES_ALVO = ["US", "DE", "MX", "FR", "ES", "GB", "IT", "PL"]


def _escolher(pais: str, op: dict, por_tema: int = 2, temas: int = 6) -> list[dict]:
    mer = read_json(DATA_DIR / "mercados" / f"{pais}.json", {})
    vol = {t["tema"]: t for t in mer.get("temas", [])}
    combos = [x for x in op.get("melhores_todos", []) if x["pais"] == pais and not x["sensivel"] and x["ofertas"] >= 2][:temas]
    out = []
    for c in combos:
        for m in (vol.get(c["tema"], {}).get("melhores") or [])[:por_tema]:
            if m["volume"] >= 100 and not PROIBIDOS.search(m["keyword"]):
                out.append({"keyword": m["keyword"], "volume": m["volume"], "tema": c["tema"], "ofertas": c["ofertas"], "cpc": c.get("cpc")})
    return out


def gerar(blogs: dict) -> list[str]:
    op = read_json(DATA_DIR / "mercados" / "oportunidades.json", {})
    if not op.get("melhores_todos"):
        return ["oportunidades.json sem 'melhores_todos' (rode 'mercados' antes)"]
    log = []
    agora = datetime.now().isoformat(timespec="seconds")
    for pais in PAISES_ALVO:
        itens = _escolher(pais, op)
        if not itens:
            continue
        chave = BLOG_DO_PAIS.get(pais)
        blog = blogs.get(chave) if chave else None
        if not blog:
            write_json(DATA_DIR / "mercados" / f"pautas_{pais}.json", {"atualizado": agora, "itens": itens})
            log.append(f"{pais}: {len(itens)} pautas guardadas (site ainda nao ligado)")
            continue
        fila = read_json(blog.data_dir / "queue.json", [])
        hist = read_json(blog.data_dir / "history.json", [])
        ja = {keywords._norm(q.get("keyword", "")) for q in fila + hist if isinstance(q, dict)}
        novas = []
        for x in itens:
            if keywords._norm(x["keyword"]) in ja or keywords.local_excluido(blog, x["keyword"]):
                continue
            ja.add(keywords._norm(x["keyword"]))
            novas.append({"keyword": x["keyword"], "secondary": [], "intent": "informational", "article_type": "guia",
                          "layout": "", "angle": f"Guia independente sobre {x['tema']} (bem-estar, sem promessa de cura)",
                          "why": f"Demanda: {x['volume']} buscas/mes; {x['ofertas']} ofertas disponiveis nas redes",
                          "priority": 95, "product_id": "", "category": "", "volume": x["volume"], "difficulty": None, "cpc": x["cpc"],
                          "origem": "demanda", "added_at": agora})
        write_json(blog.data_dir / "queue.json", novas + fila)
        log.append(f"{pais} -> {blog.key}: {len(novas)} pautas na frente da fila: " + "; ".join(f"{q['keyword']} ({q['volume']})" for q in novas[:6]))
    return log
