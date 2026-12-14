"""AdCombo: le as ofertas pela Offers API (chave em ADCOMBO_TOKEN no GitHub) e salva data/ofertas/adcombo.json.
Links de rastreio (url) ja vem prontos na API. Limite: 10 req/min."""
from __future__ import annotations

import re
import time

import requests

from .config import DATA_DIR, _segredo
from .storage import now, write_json

URL = "https://api.adcombo.com/offer/info/"
SAUDE = re.compile(r"health|joint|prostat|varicose|eyesight|hearing|parasite|cystitis|hemorrhoid|weight|diet|diabet|blood|heart|potency|hypertens", re.I)
GEOS = {"MX", "US", "DE", "AT", "ES", "PR", "CH"}


def sync() -> list[str]:
    key = ""
    for n in ("ADCOMBO_TOKEN", "ADCOMBO_API_KEY", "ADCOMBO_KEY"):
        key = _segredo(n)
        if key:
            break
    if not key:
        return ["segredo ADCOMBO_TOKEN nao encontrado nos segredos do GitHub"]
    ofertas, page = [], 1
    while page <= 12:
        r = requests.get(URL, params={"api_key": key, "page": page, "per_page": 100}, timeout=60)
        if r.status_code == 429:
            time.sleep(62)
            continue
        if r.status_code != 200:
            return [f"AdCombo respondeu {r.status_code}: {r.text[:160]}"]
        b = r.json()
        ofertas += b.get("offers", [])
        if not b.get("offers") or len(ofertas) >= b.get("total", 0):
            break
        page += 1
    enxuto = []
    for o in ofertas:
        paises = [c for c in (o.get("countries") or "").split(",") if c]
        enxuto.append({
            "id": o.get("id"), "name": o.get("name"), "url": o.get("url"), "countries": paises,
            "categories": o.get("categories"), "payout": o.get("payout"), "type": o.get("type"),
            "visibility": o.get("visibility"), "landing_urls": o.get("landing_urls"),
            "preco": (o.get("total_price") or {}).get("default"),
        })
    (DATA_DIR / "ofertas").mkdir(parents=True, exist_ok=True)
    write_json(DATA_DIR / "ofertas" / "adcombo.json", {"atualizado": now(), "total": len(enxuto), "ofertas": enxuto})
    util = [o for o in enxuto if set(o["countries"]) & GEOS and SAUDE.search(" ".join(o["categories"] or []) + " " + (o["name"] or ""))]
    linhas = [f"{len(enxuto)} ofertas salvas em data/ofertas/adcombo.json; {len(util)} de saude nos geos {','.join(sorted(GEOS))}"]
    for o in util[:25]:
        pay = (o["payout"] or [{}])[0]
        linhas.append(f"{o['id']} {o['name']} {','.join(o['countries'][:3])} payout {pay.get('amount')}{pay.get('currency')} {o['visibility']}")
    return linhas
