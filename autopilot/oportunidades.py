"""Cruza demanda (Planejador do Google, data/mercados/<PAIS>.json) com ofertas disponiveis por pais e tema nas redes
(AdCombo, Dr Cash, BuyGoods, WebVork, SmartADV aprovadas). Saida: data/mercados/oportunidades.json.
Nota = buscas/mes x min(ofertas, 8)/8: so vale demanda que tem produto para vender."""
from __future__ import annotations

import re

from .config import DATA_DIR
from .mercados import SENSIVEIS
from .storage import now, read_json, write_json

# categoria/nicho (texto livre das redes) -> tema do mercados.py
REGRAS = [
    (r"prostat", "prostata"), (r"joint|gelenk|articul|arthr|arthro|knee", "articulacoes"), (r"hearing|tinnitus|audi|gehör|\bears?\b", "zumbido-audicao"),
    (r"eyesight|vision|augen|vista|visao", "visao"), (r"varic|venen|circula|\blegs?\b", "circulacao-varizes"), (r"weight|diet|abnehm|slim", "emagrecer"),
    (r"diabet|blutzucker|glucose|sugar|glic", "glicemia"), (r"hypertens|bluthochdruck|blood pressure|cardio", "hipertensao"),
    (r"psoria", "psoriase"), (r"parasit", "parasitas"), (r"cystit|blase|bladder|kidney", "cistite-bexiga"), (r"hemorrh|hemorr", "hemorroidas"),
    (r"fungus|fungo|nail", "fungo-unhas"), (r"hair|haar|cabelo", "queda-cabelo"), (r"women|menopaus|mulher", "saude-mulher"),
    (r"immun", "imunidade"), (r"cholesterol|colest", "colesterol"), (r"acne", "acne"), (r"liver|leber|figado", "figado-rins"),
    (r"sleep|schlaf|\bsono\b|insomn", "sono"), (r"memory|brain|neuro|memoria|cogni", "memoria"), (r"stomach|gut|digest|probio|magen", "digestao"),
    (r"anti-?age|skin|beauty|wrinkle|pele", "pele-antiidade"), (r"potency|enlarg|libido|\bmale\b|men's", "saude-homem"),
]
PAIS = {"USA": "US", "UK": "GB"}


def _tema(*textos: str) -> str | None:
    t = " ".join(str(x) for x in textos if x).lower()
    for rx, tema in REGRAS:
        if re.search(rx, t):
            return tema
    return None


def _ofertas() -> list[dict]:
    out = []
    for o in (read_json(DATA_DIR / "ofertas" / "adcombo.json", {}).get("ofertas") or []):
        if any(c in ("Betting", "Casino", "Adult", "Amulet") for c in o.get("categories", [])):
            continue
        tema = _tema(" ".join(o.get("categories", [])), o.get("name", ""))
        if tema:
            out.append({"rede": "adcombo", "id": o["id"], "tema": tema, "paises": o.get("countries", [])})
    vistos = set()
    for lst in (read_json(DATA_DIR / "ofertas" / "drcash.json", {}).get("paises") or {}).values():
        for o in lst:
            if o["id"] in vistos:
                continue
            vistos.add(o["id"])
            tema = _tema(o.get("categoria", ""), o.get("nome", ""))
            if tema:
                out.append({"rede": "drcash", "id": o["id"], "tema": tema, "paises": o.get("paises", [])})
    for o in (read_json(DATA_DIR / "ofertas" / "buygoods.json", {}).get("ofertas") or []):
        tema = _tema(o.get("nicho", ""), o.get("nome", ""))
        if tema:
            out.append({"rede": "buygoods", "id": o["nome"], "tema": tema, "paises": [PAIS.get(p.strip(), p.strip()) for p in o.get("paises", "").split(",")]})
    for o in (read_json(DATA_DIR / "ofertas" / "webvork.json", {}).get("ofertas") or []):
        tema = _tema(o.get("nicho", ""), o.get("nome", ""))
        if tema:
            out.append({"rede": "webvork", "id": o["id"], "tema": tema, "paises": [read_json(DATA_DIR / "ofertas" / "webvork.json", {}).get("pais", "DE")]})
    for o in (read_json(DATA_DIR / "ofertas" / "smartadv.json", {}).get("ofertas") or []):
        tema = _tema(o.get("categoria") or "", o.get("nome") or "")
        if tema:
            out.append({"rede": "smartadv", "id": o["id"], "tema": tema, "paises": ["US"]})
    return out


def cruzar() -> dict:
    ofs = _ofertas()
    linhas, resumo = [], {}
    for arq in sorted((DATA_DIR / "mercados").glob("[A-Z][A-Z].json")):
        p = read_json(arq, {})
        pais = p.get("pais")
        if not pais:
            continue
        tot_v = tot_n = 0
        for t in p.get("temas", []):
            tema = t["tema"]
            redes: dict[str, int] = {}
            for o in ofs:
                if o["tema"] == tema and pais in o["paises"]:
                    redes[o["rede"]] = redes.get(o["rede"], 0) + 1
            n = sum(redes.values())
            if not t.get("volume") or tema not in {x["tema"] for x in ofs}:
                continue
            nota = round(t["volume"] * min(n, 8) / 8)
            linhas.append({"pais": pais, "tema": tema, "buscas": t["volume"], "cpc": t.get("cpc"), "ofertas": n, "redes": redes, "nota": nota,
                           "sensivel": tema in SENSIVEIS})
            tot_v += t["volume"]
            tot_n += n
        resumo[pais] = {"buscas_temas_com_oferta": tot_v, "ofertas": tot_n, "nota": sum(l["nota"] for l in linhas if l["pais"] == pais)}
    linhas.sort(key=lambda x: -x["nota"])
    out = {"atualizado": now(), "por_pais": dict(sorted(resumo.items(), key=lambda kv: -kv[1]["nota"])), "melhores": linhas[:60], "melhores_todos": linhas[:400]}
    write_json(DATA_DIR / "mercados" / "oportunidades.json", out)
    return out
