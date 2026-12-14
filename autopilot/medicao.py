"""Le a medicao de afiliados de cada site (plugin 1.87: cliques, conversoes por postback) e salva data/<blog>/afiliado_stat.json para o painel."""
from __future__ import annotations

from .storage import now, write_json
from .wordpress import WordPress


def sync(blogs: dict) -> list[str]:
    out = []
    for k, b in blogs.items():
        if getattr(b, "aluguel", False) or not getattr(b, "wp_password", ""):
            continue
        try:
            r = WordPress(b).session.get(f"{b.url}/wp-json/autopilot/v1/stat-dados", timeout=60)
            if r.status_code != 200:
                out.append(f"{k}: HTTP {r.status_code}")
                continue
            d = r.json()
            d["atualizado"] = now()
            write_json(b.data_dir / "afiliado_stat.json", d)
            m = max(d.get("links", {}) or {"-": {}})
            cl = sum((d.get("links", {}).get(m) or {}).values())
            out.append(f"{k}: {cl} cliques em {m}; postback: {d.get('postback')}")
        except Exception as e:  # noqa: BLE001
            out.append(f"{k}: falhou ({str(e)[:90]})")
    return out
