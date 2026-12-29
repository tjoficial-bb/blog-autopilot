"""Links internos: cada post ganha o bloco 'Mehr zum Thema' com ate 5 posts relacionados.
Sem IA (gratis e estavel): relacao por categoria + palavras do titulo; posts que o Google ainda nao indexou
sao favorecidos como destino (um link de um post indexado ajuda o Google a achar e indexar o novo)."""
from __future__ import annotations

import html
import re

import requests

from .config import Blog
from .storage import read_json, registrar
from .wordpress import WordPress

TITULO = {"de": "Mehr zum Thema", "en": "Related articles", "es": "Más sobre el tema", "fr": "À lire aussi", "pt": "Leia também"}
PARADAS = set("""para como que com uma uns das dos por mais sobre este esta isso quando onde qual quais ser ter fazer
der die das und oder mit fur für von ist wie was wann ein eine einen nicht auch bei zum zur
the and for with that this from what when how your are can does you not about best guide
con los las una para por del que como cuando cual son este esta mas más
les des une pour avec dans est que qui comment quand sont""".split())


def _tokens(t: str) -> set[str]:
    t = html.unescape(re.sub(r"<[^>]+>", " ", t)).lower()
    return {w for w in re.findall(r"[a-zà-ÿ0-9]{4,}", t) if w not in PARADAS}


def _post_que_vende(wp: WordPress, blog: Blog) -> str:
    """Link do post que mais levou cliques para afiliados (contador do plugin, ultimos 2 meses). Vazio se nao houver dados."""
    try:
        d = wp.session.get(f"{blog.url}/wp-json/autopilot/v1/stat-dados", timeout=60).json()
    except Exception:  # noqa: BLE001
        return ""
    tot: dict[str, int] = {}
    for m in sorted((d.get("pags") or {}))[-2:]:
        for pag, ls in d["pags"][m].items():
            tot[pag.rstrip("/")] = tot.get(pag.rstrip("/"), 0) + sum(ls.values())
    return max(tot, key=tot.get) if tot and max(tot.values()) >= 3 else ""


def run(blog: Blog, max_links: int = 5, limite: int = 250) -> list[str]:
    wp = WordPress(blog)
    posts = wp.all_posts()
    if len(posts) < 3:
        return []
    seo = read_json(blog.data_dir / "seo.json", {})
    indexados = {i["url"].rstrip("/") for i in (seo.get("indexacao") or {}).get("inspecao", []) if i.get("veredito") == "PASS"}
    pend = {u.rstrip("/") for u in (read_json(blog.data_dir / "indexacao_auto.json", {}).get("pendentes") or [])}
    vende = _post_que_vende(wp, blog)
    info = [{"p": p, "t": _tokens(p["title"]["rendered"]), "c": set(p.get("categories") or []), "u": p["link"].rstrip("/")} for p in posts]
    # origens: posts indexados primeiro; se o Google ainda nao indexou nenhum, todos entram
    ordem = sorted(info, key=lambda x: (x["u"] not in indexados, x["p"].get("modified", "")))
    tit = TITULO.get(blog.language_code, "Related articles")
    feitos: list[str] = []
    # Medido no site de cachorros: post indexado recebe ~4,4 links de outros posts, o "rastreado e nao indexado" so 1,2 e o
    # "desconhecido" 0. Por isso o destino com poucos links recebidos e/ou fora do Google ganha bonus grande e a conta e
    # dividida entre todos (sem isso os mesmos posts populares levavam todos os links).
    fora = {i["url"].rstrip("/") for i in (seo.get("indexacao") or {}).get("inspecao", []) if i.get("veredito") != "PASS"} | pend
    recebidos: dict[str, int] = {d["u"]: 0 for d in info}
    for o in ordem:
        if len(feitos) >= limite:
            break
        cand = []
        for d in info:
            if d is o:
                continue
            sc = len(o["t"] & d["t"]) + (2 if o["c"] & d["c"] else 0)
            if sc <= 0 and not (d["u"] in fora and recebidos[d["u"]] < 3):
                continue
            bonus = (1.5 if d["u"] in pend else 0) + (2.0 if d["u"] in fora else 0) + 4.0 / (1 + recebidos[d["u"]])
            cand.append((sc + bonus, d))
        cand.sort(key=lambda x: -x[0])
        dest = [d["p"] for _, d in cand[:max_links]]
        for d in dest:
            recebidos[d["link"].rstrip("/")] = recebidos.get(d["link"].rstrip("/"), 0) + 1
        if vende:  # o post que mais gera clique de afiliado entra sempre, em primeiro
            mv = next((d["p"] for d in info if d["u"].endswith(vende.lower()) and d is not o), None)
            if mv and mv not in dest:
                dest = [mv] + dest[: max_links - 1]
        if len(dest) < 2:
            continue
        raw = wp.get_post(o["p"]["id"])["content"]["raw"]
        antigo = re.search(r'<div class="bap-related".*?</div>\s*', raw, flags=re.S)
        if antigo and all(d["link"] in antigo.group(0) for d in dest):
            continue  # ja esta igual
        base = re.sub(r'<div class="bap-related".*?</div>\s*', "", raw, flags=re.S)
        bloco = (f'<div class="bap-related" style="background:#f5f5f4;border-radius:12px;padding:16px 20px;margin:28px 0">'
                 f'<p style="font-weight:700;margin:0 0 8px">{tit}</p><ul style="margin:0;padding-left:20px">' +
                 "".join(f'<li><a href="{d["link"]}">{html.escape(html.unescape(d["title"]["rendered"]))}</a></li>' for d in dest) +
                 "</ul></div>")
        m = re.search(r'<(?:h2|div)[^>]*>(?:\s*)(?:Häufige Fragen|FAQ|Quellen|Preguntas frecuentes|Sources|Perguntas frequentes|Fontes|Fuentes)', base)
        novo = base[:m.start()] + bloco + base[m.start():] if m else base + bloco
        wp.update_post(o["p"]["id"], {"content": novo})
        feitos.append(f"{html.unescape(o['p']['title']['rendered'])}: {len(dest)} links relacionados")
    # confere ao vivo em 3 posts alterados
    ok = 0
    for o in ordem[:3]:
        try:
            if "bap-related" in requests.get(o["p"]["link"], timeout=40, headers={"User-Agent": "Mozilla/5.0"}).text:
                ok += 1
        except Exception:  # noqa: BLE001
            pass
    if feitos:
        feitos.append(f"conferencia ao vivo: {ok} de 3 paginas ja mostram o bloco")
        registrar(blog.data_dir, "links internos", f"{len(feitos) - 1} posts receberam links relacionados", blog.url, feitos[:12])
    return feitos
