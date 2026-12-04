"""Dr.Cash: catalogo publico de ofertas (dr.cash/offers) por pais. Nao precisa de login.
O link de afiliado (fluxo) e criado no painel da Dr.Cash pelo dono; aqui o sistema escolhe as ofertas que combinam
com cada site. Salva data/ofertas/drcash.json."""
from __future__ import annotations

import re
from typing import Any

import requests
from bs4 import BeautifulSoup

from .config import DATA_DIR
from .storage import now, read_json, write_json

URL = "https://dr.cash/v1/offers"
# fora dos sites de saude "serios": conteudo adulto e promessas que a lei (DE/EU) costuma barrar
EVITAR = re.compile(r"penis|enhancement|potency|potenz|adult|parasit|smoking", re.I)


def _texto(el) -> str:
    return re.sub(r"\s+", " ", el.get_text(" ")).strip() if el else ""


def buscar(geo: str, maximo: int = 600) -> list[dict[str, Any]]:
    out, offset = [], 0
    while offset < maximo:
        r = requests.get(URL, params={"geo_code": geo, "limit": 30, "offset": offset}, timeout=60,
                         headers={"User-Agent": "Mozilla/5.0", "Accept": "text/html"})
        if not r.ok or not r.text.strip():
            break
        sopa = BeautifulSoup(r.text, "html.parser")
        itens = sopa.select("a.offer")
        if not itens:
            break
        for a in itens:
            oid = (a.get("href") or "").rstrip("/").split("/")[-1]
            nome_raw = _texto(a.select_one(".offer__name"))
            m = re.match(r"^(.*?)\s+-\s+(\w+)\s+-\s+\[([^\]]*)\]", nome_raw)
            nicho = a.select_one(".offer__niche")
            preco = _texto(nicho.select_one(".offer__elm")) if nicho else ""
            cat = _texto(nicho).replace(preco, "").strip(" -") if nicho else ""
            img = a.select_one("img")
            out.append({
                "network": "drcash", "id": oid, "nome": (m.group(1) if m else nome_raw).strip(),
                "tipo": m.group(2) if m else "", "paises": [p.strip() for p in (m.group(3) if m else "").split(",") if p.strip()],
                "categoria": cat, "preco": preco.strip(" -"), "aprovacao": _texto(a.select_one(".offer__approve")),
                "pagamento": _texto(a.select_one(".offer__payout-sum")), "rank": _texto(a.select_one(".offer__rank-position")),
                "imagem": img.get("src") if img else "", "url": f"https://dr.cash/offers/{oid}",
                "evitar": bool(EVITAR.search(f"{nome_raw} {cat}")),
            })
        offset += 30
    return out


def _num(s: str) -> float:
    try:
        return float(re.sub(r"[^\d.]", "", s or "") or 0)
    except ValueError:
        return 0.0


def sync(paises: tuple[str, ...] = ("DE", "MX", "US", "FR")) -> dict[str, Any]:
    dados = {"atualizado": now(), "paises": {}}
    for g in paises:
        ofertas = buscar(g)
        # melhores primeiro: aprovacao x pagamento (o que realmente vira dinheiro)
        for o in ofertas:
            o["valor_por_pedido"] = round(_num(o["pagamento"]) * _num(o["aprovacao"]) / 100, 2)
        ofertas.sort(key=lambda o: (o["evitar"], -o["valor_por_pedido"]))
        dados["paises"][g] = ofertas
    write_json(DATA_DIR / "ofertas" / "drcash.json", dados)
    # formato comum do catalogo (para a aba Plataformas)
    plano = [o for g in dados["paises"].values() for o in g]
    write_json(DATA_DIR / "ofertas" / "drcash_resumo.json", {"atualizado": dados["atualizado"], "ofertas": plano})
    return dados
