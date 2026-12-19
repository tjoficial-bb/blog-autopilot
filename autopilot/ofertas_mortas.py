"""Tira dos artigos os botoes de ofertas AdCombo cuja pagina de destino saiu do ar (dominio nao resolve).

data/ofertas/landings_mortas.json vem da acao `https-teste landings`. O hoplink (https://erhhewrh.cc/?target=...) leva ate a
pagina da oferta; se ela morreu o visitante cai em erro. Aqui o botao some (bloco inteiro quando so tem o botao) e o texto fica.
"""
from __future__ import annotations

import html
import re

from .config import DATA_DIR, Blog
from .storage import read_json, write_json
from .wordpress import WordPress

A = re.compile(r'<a\b[^>]*href="(https?://erhhewrh\.cc/\?target=[^"]+)"[^>]*>(.*?)</a>', re.S | re.I)


def _mortos() -> set[str]:
    mortas = set((read_json(DATA_DIR / "ofertas" / "landings_mortas.json", {}).get("ofertas") or {}).keys())
    urls = set()
    for o in read_json(DATA_DIR / "ofertas" / "adcombo.json", {}).get("ofertas", []):
        if str(o["id"]) in mortas and o.get("url"):
            urls.add(html.unescape(o["url"]).replace("http://erhhewrh.cc", "https://erhhewrh.cc"))
    return urls


def limpar(raw: str, mortos: set[str]) -> tuple[str, int]:
    n = 0

    def troca(m: re.Match) -> str:
        nonlocal n
        if html.unescape(m.group(1)).replace("http://erhhewrh.cc", "https://erhhewrh.cc") not in mortos:
            return m.group(0)
        n += 1
        return f"<!--bap-morta-->{re.sub(r'<[^>]+>', '', m.group(2)).strip()}" if False else "<!--bap-morta-->"
    novo = A.sub(troca, raw)
    # blocos que ficaram so com o marcador (paragrafo/div de botao vazio)
    novo = re.sub(r'<(p|div)\b[^>]*>\s*(?:<!--bap-morta-->\s*)+</\1>', "", novo, flags=re.S)
    novo = re.sub(r'<div\b[^>]*class="[^"]*(?:cta|bap-btn|bap-prod)[^"]*"[^>]*>\s*(?:<[^>]+>\s*)*<!--bap-morta-->.*?</div>', "", novo, flags=re.S) if False else novo
    return novo.replace("<!--bap-morta-->", ""), n


def rodar(blog: Blog, aplicar: bool = True) -> str:
    mortos = _mortos()
    if not mortos:
        return "sem lista de ofertas fora do ar (rode https-teste landings)"
    wp = WordPress(blog)
    tot, pags, vistos = 0, 0, []
    for p in wp.all_posts():
        if "erhhewrh.cc" not in (p.get("content") or {}).get("rendered", ""):
            continue
        try:
            raw = wp.get_post(p["id"])["content"]["raw"]
            novo, n = limpar(raw, mortos)
            if not n:
                continue
            vistos.append(p["link"])
            tot += n
            if aplicar:
                wp.update_post(p["id"], {"content": novo})
                pags += 1
        except Exception as e:  # noqa: BLE001
            print(f"  {p['link']}: pulado ({str(e)[:70]})")
    if aplicar and pags:
        try:
            wp.session.post(f"{blog.url}/wp-json/autopilot/v1/purge", timeout=60)
        except Exception:  # noqa: BLE001
            pass
    write_json(blog.data_dir / "ofertas_mortas.json", {"paginas": vistos, "links_removidos": tot})
    return f"{tot} botoes de ofertas fora do ar em {len(vistos)} artigos" + (f"; {pags} atualizados" if aplicar else " (so plano)")


def _sem_blocos_cta(raw: str) -> str:
    """Tira os blocos <div class="bap-cta ..."> inteiros (contando as divs de dentro) e o marcador bap-vinc."""
    out, i = [], 0
    for ini in [x.start() for x in re.finditer(r'<div\b[^>]*class="[^"]*\bbap-cta\b', raw)]:
        if ini < i:
            continue
        prof, j = 0, ini
        for t in re.finditer(r"<(/?)div\b", raw[ini:]):
            prof += -1 if t.group(1) else 1
            if prof == 0:
                j = ini + t.end()
                j = raw.index(">", j) + 1
                break
        else:
            continue
        out.append(raw[i:ini])
        i = j
    out.append(raw[i:])
    return "".join(out).replace("<!-- bap-vinc -->", "")


def religar(blog: Blog) -> str:
    """Nos artigos que perderam o botao (ofertas_mortas.json), tira o que sobrou do bloco antigo e poe uma oferta que funciona (mesmo tema)."""
    from . import vincular_produtos
    paginas = {x.rstrip("/") for x in read_json(blog.data_dir / "ofertas_mortas.json", {}).get("paginas", [])}
    if not paginas:
        return "nada a religar"
    wp = WordPress(blog)
    vinc = read_json(blog.data_dir / "vinculos.json", {})
    n = 0
    for p in wp.all_posts():
        if p["link"].rstrip("/") not in paginas:
            continue
        raw = wp.get_post(p["id"])["content"]["raw"]
        novo = _sem_blocos_cta(raw)
        if novo != raw:
            wp.update_post(p["id"], {"content": novo})
        vinc.pop(str(p["id"]), None)
        n += 1
    write_json(blog.data_dir / "vinculos.json", vinc)
    r = vincular_produtos.rodar(blog, limite=len(paginas), so_links=paginas)
    return f"{n} artigos limpos; " + " | ".join(r)[:400]


def verificar() -> int:
    """Testa o dominio de destino de todas as ofertas AdCombo (em paralelo) e grava landings_mortas.json."""
    import socket
    from concurrent.futures import ThreadPoolExecutor
    from urllib.parse import urlparse
    ofertas = read_json(DATA_DIR / "ofertas" / "adcombo.json", {}).get("ofertas", [])
    hosts = {urlparse(l).netloc for o in ofertas for l in (o.get("landing_urls") or [])}

    def ok(h: str) -> bool:
        try:
            socket.gethostbyname(h)
            return True
        except Exception:  # noqa: BLE001
            return False
    with ThreadPoolExecutor(32) as ex:
        vivo = dict(zip(hosts, ex.map(ok, hosts)))
    mortas = {str(o["id"]): o["name"] for o in ofertas if not any(vivo.get(urlparse(l).netloc) for l in (o.get("landing_urls") or []))}
    write_json(DATA_DIR / "ofertas" / "landings_mortas.json", {"ofertas": mortas, "hosts_testados": len(hosts)})
    return len(mortas)
