"""Foco Italia: junta as ofertas italianas de todas as redes (catalogos ja coletados + APIs: Awin e Digistore24).
Saida: data/ofertas/italia.json."""
from __future__ import annotations

import re

import requests

from . import awin, digistore
from .config import DATA_DIR
from .storage import now, read_json, write_json

SAUDE = re.compile(r"farmac|salute|integrat|benessere|vitamin|natur|bio|health|pharm|apothek|parafarm|erbor|wellness|nutri|supplement|sport|ottic|dent|cosmet|bellezza", re.I)
EXCLUIR = re.compile(r"enhancement|potency|libido|enlarg|adult|casino|betting|cbd|canna|hemp", re.I)


def _catalogos() -> list[dict]:
    out = []
    vistos = set()
    for lst in (read_json(DATA_DIR / "ofertas" / "drcash.json", {}).get("paises") or {}).values():
        for o in lst:
            if o["id"] in vistos or "IT" not in o.get("paises", []):
                continue
            vistos.add(o["id"])
            out.append({"rede": "drcash", "id": o["id"], "nome": o["nome"], "categoria": o.get("categoria"), "pagamento": o.get("pagamento"), "excluida": bool(EXCLUIR.search(o.get("categoria", "")))})
    for o in read_json(DATA_DIR / "ofertas" / "adcombo.json", {}).get("ofertas", []):
        if "IT" in o.get("countries", []):
            out.append({"rede": "adcombo", "id": o["id"], "nome": o["name"], "categoria": ", ".join(o.get("categories", [])),
                        "pagamento": o["payout"][0]["amount"] if o.get("payout") else None, "excluida": bool(EXCLUIR.search(" ".join(o.get("categories", []))))})
    for o in read_json(DATA_DIR / "ofertas" / "buygoods.json", {}).get("ofertas", []):
        if re.search(r"\bIT\b", o.get("paises", "")):
            out.append({"rede": "buygoods", "id": o["nome"], "nome": o["nome"], "categoria": o.get("nicho"), "pagamento": o.get("pagamento_medio_usd"),
                        "restricao": o.get("restricao"), "excluida": bool(EXCLUIR.search(o.get("nicho", "")))})
    return out


def _awin() -> list[dict]:
    out = []
    for rel in ("joined", "pending", "notjoined"):
        try:
            r = requests.get(f"{awin.BASE}/publishers/{awin._pub()}/programmes", params={"countryCode": "IT", "relationship": rel}, headers=awin._h(), timeout=90)
        except Exception as e:  # noqa: BLE001
            print(f"awin IT {rel}: {str(e)[:80]}")
            continue
        if r.status_code != 200:
            print(f"awin IT {rel}: HTTP {r.status_code} {r.text[:100]}")
            continue
        for p in r.json():
            nome = p.get("name", "")
            out.append({"rede": "awin", "id": p.get("id"), "nome": nome, "status": rel, "url": p.get("displayUrl"), "saude": bool(SAUDE.search(nome + " " + (p.get("displayUrl") or "")))})
    return out


def _digistore() -> list[dict]:
    out = []
    for params in ({"language": "it"}, {"language": "it", "sort": "rank"}, {"languages": "it"}, {}):
        try:
            d = digistore.call("listMarketplaceEntries", **params)
        except Exception as e:  # noqa: BLE001
            print(f"digistore {params}: {str(e)[:100]}")
            continue
        entries = d.get("entries") if isinstance(d, dict) else d
        if isinstance(entries, dict):
            entries = list(entries.values())
        print(f"digistore {params}: {len(entries or [])} entradas")
        for e in entries or []:
            n = digistore.normalize(e)
            if "it" in str(n.get("language") or "").lower() or params:
                out.append({"rede": "digistore24", "id": n["product_id"], "nome": n["name"], "categoria": n.get("category"), "comissao": n.get("commission"), "lingua": n.get("language")})
        if out:
            break
    return out


def rodar() -> list[str]:
    cat, aw, ds = _catalogos(), _awin(), _digistore()
    write_json(DATA_DIR / "ofertas" / "italia.json", {"atualizado": now(), "catalogos": cat, "awin": aw, "digistore24": ds})
    por: dict[str, int] = {}
    for o in cat + aw + ds:
        por[o["rede"]] = por.get(o["rede"], 0) + 1
    log = [f"Italia: ofertas por rede {por}"]
    log += [f"  Awin IT saude ({x['status']}): {x['nome']}" for x in aw if x["saude"]][:25]
    log += [f"  Digistore IT: {x['nome']} ({x['comissao']})" for x in ds][:15]
    return log
