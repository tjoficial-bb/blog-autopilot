"""Guia de compra publicado -> reviews de produto unico, intercalados na fila (guia, review, guia, review...).

Cada guia da Amazon ('ranking', 'loja', 'comparador', 'revista') gera ate 3 pautas de review dos produtos mais bem
colocados nele (layout 'produto'). A pauta de review fica logo depois do proximo guia que ainda esta na fila; sem guia
na fila, vai para a frente. Chamado no fim de cada artigo (pipeline.run_one) e pela acao seo-saude kw amazon-reviews."""
from __future__ import annotations

import re
from typing import Any

from .config import Blog
from .storage import read_json, write_json

GUIAS = ("ranking", "loja", "comparador", "revista")
SUFIXO = {"en": "review", "de": "Erfahrungen", "es": "opiniones", "fr": "avis", "pt": "review"}
ANGULO = {
    "en": "Honest single-product review of {n}: who it suits, key specs, pros and cons, what to check before buying. Link to our buying guide '{g}' for alternatives. Editorial opinion only: no price, no Amazon stars, wellness language, no cure or treatment claims.",
    "de": "Ehrlicher Einzeltest von {n}: für wen geeignet, wichtigste Daten, Vor- und Nachteile, worauf man vor dem Kauf achten sollte. Verlinke unsere Kaufberatung '{g}' für Alternativen. Nur redaktionelle Meinung: kein Preis, keine Amazon-Sterne, keine Heilversprechen.",
    "es": "Reseña honesta de un solo producto: {n}. Para quién es, datos clave, ventajas y desventajas, qué revisar antes de comprar. Enlaza a nuestra guía '{g}' para ver alternativas. Solo opinión editorial: sin precio, sin estrellas de Amazon, sin promesas de curación.",
}


def _nome_curto(n: str) -> str:
    n = re.sub(r"\s+", " ", n.replace("&#8217;", "'")).strip()
    n = re.split(r",| - | – |\(| \| ", n)[0].strip()
    n = re.sub(r"\b\d+\s*(servings?|capsules?|tablets?|softgels?|count|ct|kapseln|tabletten|g|kg|ml|oz)\b.*$", "", n, flags=re.I).strip()
    return " ".join(n.split()[:7])


def produtos_do_guia(blog: Blog, url: str) -> list[str]:
    from bs4 import BeautifulSoup
    from .wordpress import WordPress
    wp = WordPress(blog)
    mid = re.search(r"[?&]p=(\d+)", url)
    if mid:
        r = wp.session.get(f"{blog.url}/wp-json/wp/v2/posts/{mid.group(1)}", params={"context": "edit", "_fields": "id,content"}, timeout=60)
        corpo = r.json() if r.ok else None
    else:
        slug = url.rstrip("/").split("/")[-1]
        r = wp.session.get(f"{blog.url}/wp-json/wp/v2/posts", params={"slug": slug, "context": "edit", "_fields": "id,content"}, timeout=60)
        corpo = r.json()[0] if r.ok and r.json() else None
    if not corpo:
        return []
    sopa = BeautifulSoup(corpo["content"]["raw"], "html.parser")
    nomes = [x.get_text(" ", strip=True) for x in sopa.select(".bap-lx-rn")]
    if not nomes:
        nomes = [re.sub(r"^\d+\.\s*", "", x.get_text(" ", strip=True)) for x in sopa.select("h3.bap-lx-title")]
    out: list[str] = []
    for n in nomes:
        c = _nome_curto(n)
        if c and c.lower() not in [o.lower() for o in out]:
            out.append(c)
    return out


def enfileirar(blog: Blog, por_guia: int = 3) -> list[str]:
    d = blog.data_dir
    hist = read_json(d / "history.json", [])
    feitos = read_json(d / "amazon_reviews.json", {"guias": {}})
    q = read_json(d / "queue.json", [])
    lang = str(blog.language_code)[:2]
    ja = {str(x.get("keyword", "")).lower() for x in q} | {str(h.get("keyword", "")).lower() for h in hist}
    novos: list[dict[str, Any]] = []
    msgs: list[str] = []
    for h in hist:
        url = str(h.get("url") or "")
        if h.get("layout") not in GUIAS or h.get("status") != "publish" or not url or url in feitos["guias"]:
            continue
        try:
            nomes = produtos_do_guia(blog, url)
        except Exception as e:  # noqa: BLE001
            msgs.append(f"{url}: erro ao ler produtos ({str(e)[:80]})")
            continue
        titulo = str(h.get("h1") or h.get("keyword") or "")
        criados = []
        for n in nomes[:por_guia + 2]:
            kw = f"{n} {SUFIXO.get(lang, 'review')}"
            if kw.lower() in ja or len(criados) >= por_guia:
                continue
            ja.add(kw.lower())
            criados.append(kw)
            novos.append({"keyword": kw, "secondary": [], "intent": "review", "article_type": "review", "layout": "produto",
                          "origem": h.get("origem") or f"amazon_{blog.country.lower()}", "priority": 1, "category": h.get("category") or "",
                          "angle": ANGULO.get(lang, ANGULO["en"]).format(n=n, g=titulo), "why": f"Review de produto do guia {url}"})
        feitos["guias"][url] = criados
        msgs.append(f"{url}: {len(criados)} reviews na fila")
    if novos:
        # intercala: o review j fica logo depois do j-esimo guia Amazon que ainda esta na fila; sobra vai depois do ultimo guia (ou na frente)
        idx = [i for i, x in enumerate(q) if str(x.get("origem") or "").startswith("amazon") and x.get("layout") in GUIAS]
        for j, it in enumerate(novos):
            if j < len(idx):
                pos = idx[j] + 1 + j  # cada insercao anterior empurrou a fila
                q.insert(pos, it)
            else:
                q.insert((idx[-1] + 1 + len(novos[:j]) if idx else 0), it)
        write_json(d / "queue.json", q)
    write_json(d / "amazon_reviews.json", feitos)
    return msgs


def _variantes(kw: str, lang: str) -> list[str]:
    suf = SUFIXO.get(lang, "review")
    base = kw[: -len(suf)].strip() if kw.lower().endswith(suf.lower()) else kw
    pal = base.split()
    cand = {" ".join(pal[:n]) for n in (2, 3, 4) if len(pal) >= n} | {base}
    return [f"{c} {suf}" for c in sorted(cand, key=len)]


def otimizar(blog: Blog, minimo: int = 30) -> list[str]:
    """Troca o titulo-palavra de cada review da fila pela forma que MAIS gente busca no Google (marca+modelo) e poe os de mais busca primeiro."""
    from . import dataforseo
    d = blog.data_dir
    q = read_json(d / "queue.json", [])
    lang = str(blog.language_code)[:2]
    pos = [i for i, x in enumerate(q) if x.get("layout") == "produto" and str(x.get("origem") or "").startswith("amazon")]
    if not pos:
        return ["sem reviews Amazon na fila"]
    todas: dict[int, list[str]] = {i: _variantes(q[i]["keyword"], lang) for i in pos}
    kws = sorted({k for v in todas.values() for k in v})
    vol = dataforseo.search_volume(kws, blog.country, lang)
    vol = {k.lower(): v for k, v in vol.items()}
    out = []
    for i in pos:
        v = sorted(todas[i], key=lambda k: (-(vol.get(k.lower()) or 0), len(k)))
        melhor = v[0]
        antigo = q[i]["keyword"]
        q[i]["volume"] = vol.get(melhor.lower()) or 0
        if melhor != antigo and (vol.get(melhor.lower()) or 0) > (vol.get(antigo.lower()) or 0):
            q[i]["secondary"] = [antigo]
            q[i]["keyword"] = melhor
        out.append(f"{antigo} -> {q[i]['keyword']} ({q[i]['volume']} buscas/mes)")
    itens = sorted((q[i] for i in pos), key=lambda x: -(x.get("volume") or 0))  # mais buscados primeiro, nas mesmas posicoes intercaladas
    for i, it in zip(pos, itens):
        q[i] = it
        if (it.get("volume") or 0) == 0:
            it["priority"] = 2  # ninguem busca: vai para depois
    # review que ninguem busca nao ocupa vaga de publicacao: vai para a reserva (reaparece se o volume subir)
    reserva = read_json(d / "amazon_reviews_reserva.json", [])
    fica = []
    for x in q:
        if x.get("layout") == "produto" and str(x.get("origem") or "").startswith("amazon") and (x.get("volume") or 0) < minimo:
            reserva.append({"keyword": x["keyword"], "volume": x.get("volume") or 0, "item": x})
            out.append(f"RESERVA (menos de {minimo} buscas): {x['keyword']}")
        else:
            fica.append(x)
    write_json(d / "queue.json", fica)
    write_json(d / "amazon_reviews_reserva.json", reserva)
    return out
