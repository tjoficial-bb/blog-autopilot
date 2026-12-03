"""Digistore24: marketplace via API (chave somente leitura) + promolinks automaticos.

Promolink: https://www.checkout-ds24.com/redir/PRODUCT-ID/AFFILIATE/CAMPAIGNKEY
API: https://www.digistore24.com/api/call/FUNCTION  (header X-DS-API-KEY)
"""
from __future__ import annotations

from typing import Any

import requests
import yaml

from .config import CONFIG_DIR, DATA_DIR, env
from .storage import now, write_json

API = "https://www.digistore24.com/api/call"


def affiliate_id() -> str:
    cfg = yaml.safe_load((CONFIG_DIR / "afiliados.yaml").read_text(encoding="utf-8")) or {}
    return (cfg.get("digistore24") or {}).get("affiliate_id") or ""


def promolink(product_id: str | int, campaign: str = "") -> str:
    base = f"https://www.checkout-ds24.com/redir/{product_id}/{affiliate_id()}"
    return f"{base}/{campaign}" if campaign else base


def call(function: str, **params: Any) -> Any:
    r = requests.post(f"{API}/{function}", data=params, timeout=120,
                      headers={"X-DS-API-KEY": env("DIGISTORE24_API_KEY"), "Accept": "application/json"})
    r.raise_for_status()
    body = r.json()
    if body.get("result") != "success":
        raise RuntimeError(f"Digistore24 {function}: {body.get('message')} ({body.get('code')})")
    return body.get("data")


def _first(d: dict[str, Any], *keys: str) -> Any:
    for k in keys:
        if d.get(k) not in (None, ""):
            return d[k]
    return None


def normalize(entry: dict[str, Any]) -> dict[str, Any]:
    pid = _first(entry, "product_id", "main_product_id", "id")
    return {
        "network": "digistore24",
        "product_id": pid,
        "name": _first(entry, "name", "product_name", "headline", "name_intern"),
        "language": _first(entry, "language", "languages", "product_language"),
        "category": _first(entry, "category", "category_name", "tag"),
        "commission": _first(entry, "affiliate_commission", "commission", "aff_commission_percent",
                             "commission_rate"),
        "earnings_per_sale": _first(entry, "earnings_per_sale", "avg_earnings_per_sale", "eps"),
        "sales_page": _first(entry, "salespage_url", "sales_page_url", "url"),
        "affiliate_page": _first(entry, "affiliate_support_url", "affiliate_page_url"),
        "description": (_first(entry, "description", "teaser", "short_description") or "")[:400],
        "link": promolink(pid) if pid else None,
    }


def sync_marketplace() -> list[dict[str, Any]]:
    """Baixa o marketplace inteiro e salva em data/ofertas/digistore24.json."""
    data = call("listMarketplaceEntries")
    out_dir = DATA_DIR / "ofertas"
    out_dir.mkdir(parents=True, exist_ok=True)
    write_json(out_dir / "digistore24_raw.json", data)  # bruto, para conferencia
    entries = data.get("entries") if isinstance(data, dict) else data
    if isinstance(entries, dict):
        entries = list(entries.values())
    offers = [normalize(e) for e in (entries or []) if isinstance(e, dict)]
    write_json(out_dir / "digistore24.json", {"atualizado": now(), "ofertas": offers})
    return offers
