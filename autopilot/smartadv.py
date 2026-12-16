"""SmartADV (Everflow, API de afiliado): testa a chave, lista as ofertas liberadas e puxa relatorio de cliques/vendas.
Precisa do Secret SMARTADV_API_KEY (o usuario cria no GitHub; nunca no chat). A chave so vai no cabecalho X-Eflow-Api-Key."""
from __future__ import annotations

import os
from datetime import date, timedelta

import requests

from .config import DATA_DIR
from .storage import now, write_json

BASE = "https://api.eflow.team/v1/affiliates"


def _h() -> dict:
    return {"X-Eflow-Api-Key": os.getenv("SMARTADV_API_KEY", "").strip(), "Content-Type": "application/json"}


def _req(metodo: str, caminho: str, **kw):
    if not os.getenv("SMARTADV_API_KEY"):
        raise RuntimeError("SMARTADV_API_KEY ausente no ambiente")
    r = requests.request(metodo, BASE + caminho, headers=_h(), timeout=90, **kw)
    return r


def testar() -> list[str]:
    out = []
    for cam in ("/dashboardsummary", "/offersrunnable", "/me"):
        try:
            r = _req("GET", cam)
            corpo = r.text[:200].replace(os.getenv("SMARTADV_API_KEY", "x"), "***") if r.status_code != 200 else ""
            out.append(f"GET {cam}: HTTP {r.status_code} {corpo}")
            if r.status_code == 200:
                j = r.json()
                chaves = list(j.keys())[:12] if isinstance(j, dict) else f"lista de {len(j)}"
                out.append(f"   resposta: {chaves}")
        except Exception as e:  # noqa: BLE001
            out.append(f"GET {cam}: {str(e)[:100]}")
    return out


def ofertas() -> list[str]:
    r = _req("GET", "/offersrunnable")
    if r.status_code != 200:
        return [f"offersrunnable HTTP {r.status_code}: {r.text[:150]}"]
    j = r.json()
    lista = j.get("offers") if isinstance(j, dict) else j
    itens = []
    for o in lista or []:
        rel = o.get("relationship") or {}
        itens.append({"id": o.get("network_offer_id"), "nome": o.get("name"), "status": rel.get("offer_affiliate_status") or o.get("offer_affiliate_status"),
                      "categoria": o.get("category") or rel.get("category"), "preview": o.get("preview_url"),
                      "payout": [(p.get("payout_amount"), p.get("payout_percentage"), p.get("payout_type")) for p in (rel.get("payouts") or {}).get("entries", [])][:2] if isinstance(rel.get("payouts"), dict) else None})
    write_json(DATA_DIR / "ofertas" / "smartadv.json", {"atualizado": now(), "total": len(itens), "ofertas": itens})
    cont: dict[str, int] = {}
    for i in itens:
        cont[str(i["status"])] = cont.get(str(i["status"]), 0) + 1
    return [f"{len(itens)} ofertas liberadas/visiveis; por status: {cont}"]


def relatorio(dias: int = 30) -> list[str]:
    fim, ini = date.today(), date.today() - timedelta(days=dias)
    corpo = {"from": ini.isoformat(), "to": fim.isoformat(), "timezone_id": 90, "currency_id": "USD", "columns": [{"column": "offer"}, {"column": "country"}], "query": {"filters": []}}
    r = _req("POST", "/reporting/entity/table", json=corpo)
    if r.status_code != 200:
        return [f"relatorio HTTP {r.status_code}: {r.text[:200]}"]
    linhas = []
    for row in r.json().get("table", []):
        c = row.get("columns") or []
        m = row.get("reporting") or {}
        linhas.append({"oferta": (c[0] if c else {}).get("label"), "pais": (c[1] if len(c) > 1 else {}).get("label"),
                       "cliques": m.get("total_click"), "vendas": m.get("cv"), "receita": m.get("revenue")})
    write_json(DATA_DIR / "smartadv_relatorio.json", {"atualizado": now(), "dias": dias, "linhas": linhas})
    tot = sum((l["receita"] or 0) for l in linhas)
    return [f"relatorio {dias}d: {len(linhas)} linhas; cliques {sum((l['cliques'] or 0) for l in linhas)}; vendas {sum((l['vendas'] or 0) for l in linhas)}; receita {tot}"]


def todas() -> list[str]:
    """Catalogo completo de ofertas visiveis (inclui as ainda nao aprovadas), paginado; guarda nome, status, categoria e paises quando vierem."""
    itens, pag, out = [], 1, []
    while pag < 40:
        r = _req("GET", "/offers", params={"page": pag, "page_size": 100})
        if r.status_code != 200:
            out.append(f"/offers pagina {pag}: HTTP {r.status_code} {r.text[:120]}")
            break
        j = r.json()
        lote = j.get("offers") or []
        if pag == 1:
            out.append(f"/offers: chaves {list(j.keys())}; paging {j.get('paging')}; 1a oferta chaves {list((lote[0] if lote else {}).keys())[:25]}")
        for o in lote:
            rel = o.get("relationship") or {}
            itens.append({"id": o.get("network_offer_id"), "nome": o.get("name"), "status": rel.get("offer_affiliate_status"),
                          "categoria": o.get("category") or rel.get("category"), "visibilidade": o.get("visibility"),
                          "paises": o.get("countries") or o.get("country_targeting") or None})
        if len(lote) < 100:
            break
        pag += 1
    if itens:
        write_json(DATA_DIR / "ofertas" / "smartadv_catalogo.json", {"atualizado": now(), "total": len(itens), "ofertas": itens})
        cont: dict[str, int] = {}
        for i in itens:
            cont[str(i["status"])] = cont.get(str(i["status"]), 0) + 1
        out.append(f"catalogo: {len(itens)} ofertas; por status: {cont}")
    for cam in ("/postbacks", "/offers/18072"):
        try:
            r = _req("GET", cam)
            out.append(f"GET {cam}: HTTP {r.status_code} " + (str(list(r.json().keys())[:12]) if r.status_code == 200 and isinstance(r.json(), dict) else r.text[:100]))
        except Exception as e:  # noqa: BLE001
            out.append(f"GET {cam}: {str(e)[:80]}")
    return out


def geos() -> dict:
    """Paises liberados de cada oferta aprovada (le /offers/{id}: ruleset.countries). Salva data/ofertas/smartadv_geos.json."""
    from .storage import read_json
    res: dict[str, list[str]] = {}
    for o in read_json(DATA_DIR / "ofertas" / "smartadv.json", {}).get("ofertas", []):
        try:
            r = _req("GET", f"/offers/{o['id']}", params={"relationship": "ruleset"})
            if r.status_code != 200:
                continue
            j = r.json()
            rs = j.get("ruleset") or (j.get("relationship") or {}).get("ruleset") or {}
            cs = [c.get("country_code") or c.get("code") for c in (rs.get("countries") or [])]
            res[str(o["id"])] = [c for c in cs if c]
        except Exception:  # noqa: BLE001
            continue
    write_json(DATA_DIR / "ofertas" / "smartadv_geos.json", {"atualizado": now(), "geos": res})
    return res
