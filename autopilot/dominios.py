"""Dominios expirados com backlinks (de graca ou quase): para comecar um blog AdSense com autoridade.

Como acha (sem pagar ferramenta de US$ 100/mes):
1. Wikipedia do idioma: artigos do nicho e os links externos deles. Site que a Wikipedia citava e saiu do ar
   costuma ter backlinks bons e limpos (a Wikipedia remove spam).
2. RDAP (registro oficial): o dominio esta livre para registrar?
3. Arquivo da internet (Wayback): idade, quantos anos ficou no ar e o titulo do ultimo conteudo
   (para ver se era um site de verdade do tema, e nao cassino/remedio/spam).
4. Open PageRank (gratis com chave OPENPAGERANK_API_KEY, domcop.com/openpagerank): nota de 0 a 10 a partir dos
   links da web (parecido com o DA/PA do Moz).
Saida: data/adsense/dominios-<PAIS>.json (o painel le).
"""
from __future__ import annotations

import re
import time
from datetime import datetime
from typing import Any
from urllib.parse import urlparse

import requests

from .config import DATA_DIR, _segredo
from .storage import read_json, write_json

WIKI = {"US": "en", "GB": "en", "DE": "de", "FR": "fr", "ES": "es", "MX": "es", "BR": "pt"}
UA = {"User-Agent": "blog-autopilot/1.0 (https://github.com/tjoficial-bb; pesquisa de dominios)", "Accept": "application/json"}
GRANDES = re.compile(r"(wikipedia|wikimedia|wikidata|google|youtube|facebook|twitter|x\.com|instagram|amazon|archive\.org|"
                     r"doi\.org|jstor|ncbi|nih\.gov|bbc|nytimes|cnn|reddit|pinterest|linkedin|github|apple|microsoft|\.gov|\.edu)", re.I)
SPAM = re.compile(r"casino|poker|\bbet(s|ting)?\b|viagra|cialis|pharma|\bloans?\b|payday|porn|xxx|\bsex|escort|replica|crypto|"
                  r"bitcoin|\bslots?\b|essay|dating|\bhack|\bapk\b|torrent|seo service|backlink|\bcbd\b|vape", re.I)
SUFIXOS2 = {"co.uk", "org.uk", "com.au", "com.mx", "com.br", "co.nz"}


def _registravel(host: str) -> str:
    host = host.lower().split(":")[0].lstrip(".")
    if host.startswith("www."):
        host = host[4:]
    partes = host.split(".")
    if len(partes) < 2:
        return ""
    n = 3 if ".".join(partes[-2:]) in SUFIXOS2 else 2
    return ".".join(partes[-n:])


def _json(url: str, params: dict) -> dict:
    """Wikipedia limita pedidos seguidos: tenta de novo com pausa e nunca derruba a busca."""
    for t in range(4):
        try:
            r = requests.get(url, params=params, headers=UA, timeout=30)
            if r.status_code == 200 and r.text.strip().startswith("{"):
                return r.json()
        except Exception:  # noqa: BLE001
            pass
        time.sleep(3 * (t + 1))
    return {}


def _wiki_dominios(nicho: str, lang: str, artigos: int = 120) -> dict[str, int]:
    """dominio -> quantos artigos da Wikipedia linkavam para ele."""
    api = f"https://{lang}.wikipedia.org/w/api.php"
    titulos = []
    for off in range(0, artigos, 50):
        r = _json(api, {"action": "query", "list": "search", "srsearch": nicho, "srlimit": 50, "sroffset": off, "format": "json"})
        titulos += [x["title"] for x in r.get("query", {}).get("search", [])]
    cont: dict[str, set] = {}
    for i in range(0, len(titulos), 10):
        lote = "|".join(titulos[i:i + 10])
        params = {"action": "query", "prop": "extlinks", "titles": lote, "ellimit": "max", "format": "json"}
        while True:
            d = _json(api, params)
            for pg in (d.get("query", {}).get("pages") or {}).values():
                for el in pg.get("extlinks", []):
                    url = el.get("*") or el.get("url") or ""
                    host = urlparse(url if "//" in url else "http://" + url).netloc
                    dom = _registravel(host)
                    if dom and not GRANDES.search(dom):
                        cont.setdefault(dom, set()).add(pg.get("title"))
            if "continue" not in d:
                break
            params.update(d["continue"])
        time.sleep(1.0)
    return {k: len(v) for k, v in cont.items()}


RDAP = {"com": "https://rdap.verisign.com/com/v1/domain/", "net": "https://rdap.verisign.com/net/v1/domain/",
        "org": "https://rdap.publicinterestregistry.org/rdap/domain/"}


def _livre(dom: str) -> bool | None:
    """So .com/.net/.org: o registro oficial responde 404 quando esta livre (outros paises nao tem consulta confiavel)."""
    partes = dom.split(".")
    if len(partes) != 2 or partes[1] not in RDAP:
        return None
    try:
        r = requests.get(RDAP[partes[1]] + dom, headers=UA, timeout=20)
        return True if r.status_code == 404 else False if r.status_code == 200 else None
    except Exception:  # noqa: BLE001
        return None


def _wayback(dom: str) -> dict[str, Any]:
    out: dict[str, Any] = {}
    try:
        rows = requests.get("https://web.archive.org/cdx/search/cdx", params={
            "url": dom, "output": "json", "fl": "timestamp", "collapse": "timestamp:4", "filter": "statuscode:200"},
            headers=UA, timeout=40).json()
        anos = sorted({r[0][:4] for r in rows[1:]})
        if anos:
            out.update({"primeiro_ano": int(anos[0]), "ultimo_ano": int(anos[-1]), "anos_no_ar": len(anos)})
            snap = requests.get(f"https://web.archive.org/web/{rows[-1][0]}id_/http://{dom}/", headers=UA, timeout=40)
            m = re.search(r"<title[^>]*>(.*?)</title>", snap.text[:20000], re.S | re.I)
            out["ultimo_titulo"] = re.sub(r"\s+", " ", m.group(1)).strip()[:120] if m else ""
            out["wayback"] = f"https://web.archive.org/web/{rows[-1][0]}/http://{dom}/"
    except Exception:  # noqa: BLE001
        pass
    return out


def _opr(doms: list[str]) -> dict[str, float]:
    chave = _segredo("OPENPAGERANK_API_KEY")
    if not chave or not doms:
        return {}
    out = {}
    for i in range(0, len(doms), 100):
        try:
            r = requests.get("https://openpagerank.com/api/v1.0/getPageRank", headers={"API-OPR": chave},
                             params=[("domains[]", d) for d in doms[i:i + 100]], timeout=30).json()
            for x in r.get("response", []):
                if x.get("status_code") == 200:
                    out[x["domain"]] = x.get("page_rank_decimal") or 0
        except Exception:  # noqa: BLE001
            pass
    return out


def pesquisar(pais: str, nicho: str, maximo: int = 1500) -> dict[str, Any]:
    pais = (pais or "US").upper()
    lang = WIKI.get(pais, "en")
    cands = _wiki_dominios(nicho, lang)
    print(f"[{pais}] {nicho}: {len(cands)} dominios citados na Wikipedia ({lang})")
    ordem = sorted(((d, n) for d, n in cands.items() if d.split(".")[-1] in RDAP and d.count(".") == 1),
                   key=lambda x: -x[1])[:maximo]
    livres = []
    for dom, n in ordem:
        if _livre(dom):
            livres.append((dom, n))
        time.sleep(0.15)
    print(f"[{pais}] {nicho}: {len(livres)} livres para registrar")
    opr = _opr([d for d, _ in livres])
    achados = []
    for dom, n in livres[:60]:
        w = _wayback(dom)
        texto = dom + " " + (w.get("ultimo_titulo") or "")
        spam = bool(SPAM.search(texto))
        nota = round(min(100, n * 12 + (opr.get(dom) or 0) * 8 + min(w.get("anos_no_ar") or 0, 10) * 3 - (40 if spam else 0)))
        achados.append({"dominio": dom, "links_wikipedia": n, "open_pagerank": opr.get(dom), **w, "suspeita_spam": spam, "nota": nota})
        print(f"  - {dom} | wiki {n} | OPR {opr.get(dom)} | {w.get('primeiro_ano')}-{w.get('ultimo_ano')} | {w.get('ultimo_titulo', '')[:60]}{' | SPAM?' if spam else ''}")
        time.sleep(0.5)
    arq = DATA_DIR / "adsense" / f"dominios-{pais}.json"
    d = read_json(arq, {"pais": pais, "buscas": {}})
    d.setdefault("buscas", {})[nicho] = {"atualizado": datetime.now().isoformat(timespec="seconds"), "citados": len(cands),
                                         "livres": len(livres), "testados": len(ordem), "dominios": sorted(achados, key=lambda x: -x["nota"])}
    d["atualizado"] = datetime.now().isoformat(timespec="seconds")
    write_json(arq, d)
    return d
