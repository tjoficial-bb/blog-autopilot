"""Google Trends via DataForSEO: acha buscas "em ascensao" no nicho de cada blog e poe as melhores na fila.

Uso: python run.py tendencias [blog]      (roda sozinho toda segunda-feira dentro do "diario")
Para cada categoria de data/<blog>/nichos.json pega a 1a semente, pergunta ao Google Trends
(DataForSEO keywords_data/google_trends/explore/live) quais buscas relacionadas estao subindo
nos ultimos 90 dias no pais do blog e coloca no topo da fila as que ainda nao viraram artigo.
Relatorio em data/<blog>/tendencias.json. Custo: ~US$ 0,01 por semente (limite diario do orcamento vale).
"""
from __future__ import annotations

import re
from datetime import datetime, timedelta, timezone
from typing import Any

from . import dataforseo
from .storage import read_json, write_json

ENDPOINT = "keywords_data/google_trends/explore/live"
MAX_SEMENTES = 8          # chamadas por blog em cada rodada
MAX_NOVAS = 6             # pautas novas que entram na fila por rodada
BLOQUEIO = re.compile(r"\b(porn|sex|xxx|casino|bet|lottery|lotto|loteria|onlyfans|login|near me|cerca de mi|in der nähe|près de chez moi)\b", re.I)


def _agora() -> datetime:
    return datetime.now(timezone(timedelta(hours=-3)))


def _norm(s: Any) -> str:
    return re.sub(r"\s+", " ", str(s or "").lower()).strip()


def sementes(blog) -> list[tuple[str, str]]:
    """(semente, categoria): 1 semente por categoria do nichos.json; sem ele, usa o 'niche' do blog."""
    out: list[tuple[str, str]] = []
    for c in read_json(blog.data_dir / "nichos.json", []) or []:
        s = [x for x in (c.get("seeds") or []) if x]
        if s:
            out.append((str(s[0]), str(c.get("categoria") or "")))
    if not out and blog.get("niche"):
        out.append((str(blog.get("niche")), ""))
    return out[:MAX_SEMENTES]


def _valor(v: Any) -> float:
    """O Google mostra 'Breakout' (mais de 5000%) para o que explodiu: vira 5000."""
    if isinstance(v, (int, float)):
        return float(v)
    return 5000.0 if "break" in str(v).lower() else 0.0


def subindo(semente: str, pais: str, lingua: str) -> list[dict[str, Any]]:
    """Buscas relacionadas 'em ascensao' (rising) da semente, com o crescimento em %."""
    loc = dataforseo.LOCATIONS.get(pais)
    if not loc:
        raise RuntimeError(f"pais {pais} sem location_code no DataForSEO")
    res = dataforseo._post(ENDPOINT, [{"keywords": [semente], "location_code": loc, "language_code": lingua,
                                       "time_range": "past_90_days", "type": "web_search",
                                       "item_types": ["google_trends_queries_list"]}])
    achadas: list[dict[str, Any]] = []
    for r in res or []:
        for it in (r or {}).get("items") or []:
            if it.get("type") != "google_trends_queries_list":
                continue
            data = it.get("data") or {}
            blocos = [data] if isinstance(data, dict) else list(data)
            for b in blocos:
                for q in (b or {}).get("rising") or []:
                    kw = q.get("query") or q.get("keyword")
                    if kw:
                        achadas.append({"keyword": str(kw), "crescimento": _valor(q.get("value"))})
    return achadas


def subindo_google(semente: str, pais: str, lingua: str) -> list[dict[str, Any]]:
    """Sem DataForSEO: buscas da semente que mais cresceram no Keyword Planner (3 meses x periodo anterior)."""
    from . import google_ads
    ach = [a for a in google_ads.tendencias_google([semente], pais, lingua) if a["crescimento"] >= 40 and a["volume"] >= 50]
    return sorted(ach, key=lambda a: -a["crescimento"])[:25]


def em_alta_agora(blog, pais: str) -> list[dict[str, Any]]:
    """Google Trends 'em alta agora' (feed publico do Trends) filtrado pelo assunto do blog.
    So entra o que tem relacao com as sementes/categorias do blog. Falha em silencio (rede bloqueada etc.)."""
    import requests
    import xml.etree.ElementTree as ET
    try:
        r = requests.get(f"https://trends.google.com/trending/rss?geo={pais}", timeout=20, headers={"User-Agent": "Mozilla/5.0"})
        r.raise_for_status()
        root = ET.fromstring(r.content)
    except Exception:  # noqa: BLE001
        return []
    ns = {"ht": "https://trends.google.com/trending/rss"}
    termos: set[str] = set()
    for sem, cat in sementes(blog):
        termos |= {w for w in re.findall(r"\w{5,}", _norm(sem + " " + cat))}
    for c in read_json(blog.data_dir / "nichos.json", []) or []:
        for x in c.get("seeds") or []:
            termos |= {w for w in re.findall(r"\w{5,}", _norm(x))}
    out = []
    for it in root.iter("item"):
        t = (it.findtext("title") or "").strip()
        noticias = " ".join((n.findtext("ht:news_item_title", namespaces=ns) or "") for n in it.findall("ht:news_item", ns))
        trf = it.findtext("ht:approx_traffic", namespaces=ns) or ""
        txt = _norm(t)  # so o titulo da tendencia (as noticias trazem muito ruido)
        if t and any(w[:6] in txt for w in termos if len(w) >= 6):
            out.append({"keyword": t, "crescimento": 3000.0, "trafego": trf, "agora": True})
    return out


def rodar(blog, max_novas: int = MAX_NOVAS) -> list[str]:
    from . import google_ads
    usar_google = google_ads.enabled()
    if not usar_google and not dataforseo.enabled():
        return ["Nem Google Ads nem DataForSEO configurados"]
    pais, lingua = str(blog.get("country") or "US").upper(), str(blog.get("language_code") or "en")
    fila = read_json(blog.data_dir / "queue.json", []) or []
    feitas = {_norm(h.get("keyword")) for h in read_json(blog.data_dir / "history.json", []) or []}
    na_fila = {_norm(q.get("keyword")) for q in fila}
    msgs, candidatos, relatorio = [], [], []
    for semente, categoria in sementes(blog):
        try:
            achadas = subindo_google(semente, pais, lingua) if usar_google else subindo(semente, pais, lingua)
        except dataforseo.LimiteDataForSEO as e:
            msgs.append(str(e))
            break
        except Exception as e:  # noqa: BLE001
            msgs.append(f"{semente}: {str(e)[:160]}")
            continue
        relatorio.append({"semente": semente, "categoria": categoria, "subindo": achadas[:25]})
        for a in achadas:
            candidatos.append({**a, "semente": semente, "categoria": categoria})
    for a in em_alta_agora(blog, pais):
        candidatos.append({**a, "semente": "em alta agora", "categoria": ""})
        msgs.append(f"em alta agora no Google Trends: {a['keyword']} ({a['trafego']})")
    novas, vistas = [], set()
    for c in sorted(candidatos, key=lambda x: -x["crescimento"]):
        kw = _norm(c["keyword"])
        if (len(kw) < 4 or len(kw.split()) < 2 or kw in vistas or kw in feitas or kw in na_fila
                or (kw == _norm(c["semente"])) or BLOQUEIO.search(kw)):
            continue
        vistas.add(kw)
        cresc = "explodindo (Breakout)" if c["crescimento"] >= 5000 else f"+{int(c['crescimento'])}%"
        novas.append({"keyword": c["keyword"], "secondary": [], "intent": "informational", "article_type": None, "angle": None,
                      "why": f"Em alta no Google ({pais}, {'Keyword Planner, 3 meses' if usar_google else 'Trends, 90 dias'}): {cresc}, relacionada a '{c['semente']}'",
                      "priority": 0, "category": c["categoria"] or None, "product_id": None, "volume": None,
                      "difficulty": None, "cpc": None, "origem": "tendencias", "added_at": _agora().strftime("%Y-%m-%dT%H:%M:%S")})
        if len(novas) >= max_novas:
            break
    if novas:
        write_json(blog.data_dir / "queue.json", novas + fila)
    write_json(blog.data_dir / "tendencias.json", {"data": _agora().strftime("%Y-%m-%d"), "pais": pais,
                                                  "na_fila": [n["keyword"] for n in novas], "sementes": relatorio})
    msgs.insert(0, f"{len(novas)} pauta(s) em alta no topo da fila: " + ", ".join(n["keyword"] for n in novas) if novas
                else "nenhuma busca nova em alta (ou todas ja viraram artigo)")
    return msgs


def semanal(blog, hoje_semana: int) -> list[str] | None:
    """Roda 1x por semana (segunda-feira). Devolve None se nao era dia."""
    if hoje_semana != 0:
        return None
    ultima = (read_json(blog.data_dir / "tendencias.json", {}) or {}).get("data")
    if ultima == _agora().strftime("%Y-%m-%d"):
        return None
    return rodar(blog)
