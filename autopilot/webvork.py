"""WebVork: le o catalogo de ofertas pela API (token em WEBVORK_TOKEN, segredo do GitHub) e salva data/ofertas/webvork_api.json.
O link de afiliado so existe depois que o dono cria o stream de cada oferta no painel da WebVork."""
from __future__ import annotations

import requests

from .config import DATA_DIR, _segredo
from .storage import now, write_json

BASE = "https://webvork.com/api/v1"


def _get(path: str, token: str) -> requests.Response:
    for hdr, params in (({"Authorization": f"Bearer {token}"}, {}), ({"Authorization": token}, {}), ({"token": token}, {}), ({}, {"token": token})):
        r = requests.get(BASE + path, headers=hdr, params=params, timeout=60)
        if r.status_code != 401:
            return r
    return r


def sync() -> list[str]:
    token = _segredo("WEBVORK_TOKEN")
    if not token:
        return ["WEBVORK_TOKEN nao esta nos segredos do GitHub (Settings > Secrets > Actions)"]
    r = _get("/offers?limit=2500", token)
    if r.status_code != 200:
        return [f"WebVork respondeu {r.status_code}: {r.text[:160]}"]
    data = r.json()
    itens = data.get("data", data) if isinstance(data, dict) else data
    if isinstance(itens, dict):
        itens = itens.get("items") or itens.get("offers") or list(itens.values())
    (DATA_DIR / "ofertas").mkdir(parents=True, exist_ok=True)
    write_json(DATA_DIR / "ofertas" / "webvork_api.json", {"atualizado": now(), "total": len(itens), "ofertas": itens})
    amostra = itens[0] if itens else {}
    return [f"{len(itens)} ofertas salvas em data/ofertas/webvork_api.json", f"campos: {', '.join(list(amostra)[:15]) if isinstance(amostra, dict) else type(amostra).__name__}"]
