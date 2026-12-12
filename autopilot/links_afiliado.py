"""Saude dos links de afiliado: acha link quebrado ou oferta fora do ar nos artigos e avisa (nao troca sozinho)."""
from __future__ import annotations

import html as _h
import re
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from urllib.parse import urlparse

import requests

from .config import Blog
from .storage import read_json, registrar, write_json
from .wordpress import WordPress

UA = {"User-Agent": "Mozilla/5.0 (compatible; BlogAutopilot link check)"}
FORA = re.compile(r"(no longer available|not available anymore|offer (?:has )?expired|product (?:is )?(?:not found|unavailable)|nicht mehr verf[üu]gbar|"
                  r"angebot (?:ist )?(?:abgelaufen|beendet)|produkt (?:wurde )?nicht gefunden|plus disponible|n'existe plus|ya no est[aá] disponible|"
                  r"producto no disponible|n[ãa]o est[aá] mais dispon[ií]vel|produto indispon[ií]vel)", re.I)


def _achar(raw: str) -> list[str]:
    out = []
    for m in re.finditer(r"<a\b[^>]*>", raw, re.I):
        tag = m.group(0)
        if re.search(r'class="[^"]*bap-btn|rel="[^"]*sponsored', tag, re.I):
            h = re.search(r'href="([^"]+)"', tag)
            if h and h.group(1).startswith("http"):
                out.append(_h.unescape(h.group(1)))
    return out


def _testar(url: str) -> dict:
    try:
        r = requests.get(url, headers=UA, timeout=25, allow_redirects=True)
    except Exception as e:  # noqa: BLE001
        return {"url": url, "ok": True, "incerto": True, "motivo": f"nao abriu ({type(e).__name__})"}
    if r.status_code in (403, 429, 503) or (r.status_code == 405):  # o site bloqueia robos (ex.: Amazon): nao da para saber, nao conta como quebrado
        return {"url": url, "ok": True, "incerto": True}
    if r.status_code >= 400:
        return {"url": url, "ok": False, "motivo": f"erro HTTP {r.status_code}"}
    p0, p1 = urlparse(url), urlparse(r.url)
    if p0.path.strip("/") and not p1.path.strip("/") and not p1.query and p0.netloc.split(".")[-2:] == p1.netloc.split(".")[-2:]:
        return {"url": url, "ok": False, "motivo": "caiu na pagina inicial (oferta pode ter acabado)"}
    m = FORA.search(r.text[:60000] if "text" in r.headers.get("content-type", "") else "")
    if m:
        return {"url": url, "ok": False, "motivo": f"a pagina diz: \"{m.group(0)}\""}
    return {"url": url, "ok": True}


def verificar(blog: Blog) -> dict:
    wp = WordPress(blog)
    uso: dict[str, list[str]] = {}
    for p in wp.all_posts():
        for u in set(_achar((p.get("content") or {}).get("rendered") or "")):
            uso.setdefault(u, []).append(p["link"])
    if not uso:
        return {}
    with ThreadPoolExecutor(8) as ex:
        res = list(ex.map(_testar, list(uso)))
    ant = {x["url"] for x in read_json(blog.data_dir / "links_afiliado.json", {}).get("problemas", [])}
    probs = [{**r, "posts": uso[r["url"]][:8], "n_posts": len(uso[r["url"]])} for r in res if not r["ok"]]
    out = {"atualizado": datetime.now().isoformat(timespec="minutes"), "total": len(res), "ok": len(res) - len(probs), "problemas": probs,
           "nao_verificados": sum(1 for r in res if r.get("incerto"))}
    write_json(blog.data_dir / "links_afiliado.json", out)
    novos = [p for p in probs if p["url"] not in ant]
    if novos:
        registrar(blog.data_dir, "links de afiliado com problema", f"{len(novos)} link(s) de afiliado com problema em {sum(p['n_posts'] for p in novos)} artigos",
                  blog.url, [f"{p['motivo']}: {p['url'][:90]}" for p in novos[:10]])
    return out
