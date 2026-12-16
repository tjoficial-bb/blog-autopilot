"""Pautas a partir da demanda real (Planejador do Google) x ofertas disponiveis (oportunidades.json).
Blogs que ja existem recebem as melhores buscas na FRENTE da fila (rascunho, como sempre); paises sem blog ainda
guardam a lista em data/mercados/pautas_<PAIS>.json para o dia em que o site for ligado.
Temas sensiveis (pressao alta, glicemia, emagrecimento, colesterol, saude do homem) ficam de fora da fila automatica."""
from __future__ import annotations

from datetime import datetime

import math
import re

from . import google_ads, keywords
from .config import DATA_DIR
from .mercados import PAISES, _sementes
from .planner import COMPRA, PROIBIDOS, _tokens
from .storage import read_json, write_json

BLOG_DO_PAIS = {"US": "mywebsite_en", "DE": "brasmed", "AT": "brasmed", "CH": "brasmed", "MX": "brasmed_mx", "FR": "brasmed_fr"}
PAISES_ALVO = ["US", "DE", "MX", "FR", "ES", "GB", "IT", "PL"]


# termos de tratamento/cura (varios idiomas): ficam fora; o foco e guia, comparativo e "melhor X para Y"
TRATAMENTO = re.compile(r"treatment|cure|heal|medicat|medicine|antibiotic|prescription|behandl|heilen|heilung|medikament|antibiotik|rezept|tratamiento|curar|"
                        r"medicamento|receta|antibi[oó]tico|traitement|gu[ée]rir|m[ée]dicament|ordonnance|trattamento|curare|farmaco|leczenie|lek\b|"
                        r"remed|rem[eè]de|rimedi|soigner|soigne|homeop|pill|pastilla|pilule|tablet|antihongo|vernis|baking soda|"
                        r"pomada|crema para|cr[eè]me|salbe|cream|ointment|ozempic|symptom|sintoma|sympt[oô]me|sintomi|objaw", re.I)
GUIA = re.compile(r"\b(best|top|review|reviews|vs|versus|compare|comparison|supplements?|vitamins?|how to|guide|which|for)\b|"
                  r"\b(beste|test|vergleich|erfahrungen|nahrungsergänzung|kapseln|tipps|ratgeber|welche|für)\b|"
                  r"\b(mejor|mejores|opiniones|comparativa|suplemento|suplementos|cómo|guía|para)\b|"
                  r"\b(meilleur|meilleurs|avis|comparatif|complément|compléments|comment|guide|pour)\b|"
                  r"\b(migliore|migliori|opinioni|integratore|integratori|come|per)\b|"
                  r"\b(najlepsze|opinie|suplement|suplementy|jak)\b", re.I)


def _escolher(pais: str, op: dict, por_tema: int = 3, temas: int = 7) -> list[dict]:
    """Buscas de cauda longa (100 a 6000/mes), de guia/compra, sem termos de tratamento e sem quase-repetidas, por tema com demanda e oferta."""
    lang = PAISES.get(pais, "en")
    sem = _sementes(lang)
    combos = [x for x in op.get("melhores_todos", []) if x["pais"] == pais and not x["sensivel"] and x["ofertas"] >= 2][:temas]
    out: list[dict] = []
    for c in combos:
        try:
            ideias = google_ads.keyword_ideas(sem.get(c["tema"], [])[:3], pais, lang, limit=250)
        except Exception as e:  # noqa: BLE001
            print(f"[{pais}] pautas {c['tema']}: planner falhou ({str(e)[:70]})")
            continue
        cand = []
        for i in ideias:
            k, v = i["keyword"], i["volume"]
            if not (100 <= v <= 6000) or TRATAMENTO.search(k) or PROIBIDOS.search(k) or len(k.split()) < 3:
                continue
            guia = bool(GUIA.search(k)) or bool(COMPRA.search(k))
            cand.append((math.log10(v + 10) * (2 if COMPRA.search(k) else 1.4 if guia else 0.6), i, guia))
        cand.sort(key=lambda t: -t[0])
        esc: list[dict] = []
        for _, i, guia in cand:
            tk = _tokens(i["keyword"])
            if any(len(tk & _tokens(y["keyword"])) / max(1, len(tk | _tokens(y["keyword"]))) >= 0.5 for y in out + esc):
                continue
            esc.append({"keyword": i["keyword"], "volume": i["volume"], "tema": c["tema"], "ofertas": c["ofertas"], "cpc": i.get("cpc"), "guia": guia})
            if len(esc) >= por_tema:
                break
        out += esc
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
        fila = [q for q in read_json(blog.data_dir / "queue.json", []) if not (isinstance(q, dict) and q.get("origem") == "demanda")]  # troca a rodada anterior
        hist = read_json(blog.data_dir / "history.json", [])
        ja = {keywords._norm(q.get("keyword", "")) for q in fila + hist if isinstance(q, dict)}
        novas = []
        for x in itens:
            if keywords._norm(x["keyword"]) in ja or keywords.local_excluido(blog, x["keyword"]):
                continue
            ja.add(keywords._norm(x["keyword"]))
            novas.append({"keyword": x["keyword"], "secondary": [], "intent": "commercial" if x.get("guia") else "informational", "article_type": "guia",
                          "layout": "", "angle": f"Guia independente sobre {x['tema']} (bem-estar, sem promessa de cura)",
                          "why": f"Demanda: {x['volume']} buscas/mes; {x['ofertas']} ofertas disponiveis nas redes",
                          "priority": 95, "product_id": "", "category": "", "volume": x["volume"], "difficulty": None, "cpc": x["cpc"],
                          "origem": "demanda", "added_at": agora})
        write_json(blog.data_dir / "queue.json", novas + fila)
        log.append(f"{pais} -> {blog.key}: {len(novas)} pautas na frente da fila: " + "; ".join(f"{q['keyword']} ({q['volume']})" for q in novas[:6]))
    return log
