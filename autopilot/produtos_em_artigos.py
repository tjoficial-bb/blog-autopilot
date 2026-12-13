"""Poe CTA de produto do catalogo em artigos ja publicados que estao sem nenhum link de afiliado."""
from __future__ import annotations

import html as _h
import json
import re
from datetime import date

from . import cta, llm
from .auditoria_conteudo import AFF, _palavras
from .storage import read_json, write_json
from .wordpress import WordPress

LANG = {"de": "alemao", "fr": "frances", "en": "ingles", "es": "espanhol", "pt": "portugues do Brasil"}


def _antes_do_h2(raw: str, n: int) -> int | None:
    idx = [m.start() for m in re.finditer(r"<h2\b", raw)]
    if len(idx) < n:
        return None
    pos = idx[n - 1]
    m = re.search(r"<!-- wp:heading[^>]*-->\s*$", raw[:pos])
    return m.start() if m else pos


def _envolve(bloco: str, raw: str) -> str:
    return f"<!-- wp:html -->\n{bloco}\n<!-- /wp:html -->\n" if "<!-- wp:" in raw else bloco


def run(blog, limite: int = 20) -> list[str]:
    if blog.key == "desentupebh" or (blog.data_dir / "leads.json").exists():
        return []
    try:
        extra = {p["id"]: p for p in json.loads((blog.data_dir / "produtos.json").read_text(encoding="utf-8"))}
    except Exception:  # noqa: BLE001
        extra = {}
    prods = [p for p in blog.products if p.hoplink and not extra.get(p.id, {}).get("precisa_aprovacao")]
    if not prods:
        return [f"[{blog.key}] sem produtos liberados no catalogo"]
    wp = WordPress(blog)
    lang = blog.language_code
    out, feitos, sem_match = [], [], []
    for p in wp.all_posts():
        if len(feitos) >= limite:
            break
        rend = (p.get("content") or {}).get("rendered", "")
        if AFF.search(rend) or "bap-cta" in rend:
            continue
        titulo = _h.unescape(re.sub(r"<[^>]+>", "", p["title"]["rendered"]))
        texto = titulo + " " + re.sub(r"<[^>]+>", " ", rend)
        prod, low = None, texto.lower()
        melhor = 0
        for pr in prods:
            sc = sum(low.count(t.lower()) for t in pr.topics)
            if sc > melhor:
                prod, melhor = pr, sc
        if not prod or melhor < 4:
            sem_match.append(p["slug"])
            continue
        try:
            copy = llm.structured(
                f"Escreva os textos de CTA, em {LANG.get(lang, 'ingles')}, para o artigo '{titulo}', recomendando o produto '{prod.name}' "
                f"(pontos: {'; '.join(prod.selling_points[:4]) or 'veja a pagina oficial'}). Regras: linguagem de bem-estar, SEM prometer cura ou tratamento, "
                f"sem inventar numeros, precos, descontos ou estudos, sem urgencia falsa; tom honesto e util; botoes curtos.",
                cta.CTA_COPY_SCHEMA, max_tokens=1500, tag="cta-retro")
        except Exception as e:  # noqa: BLE001
            out.append(f"[{blog.key}] {p['slug']}: erro no texto ({str(e)[:80]})")
            continue
        raw = wp.get_post(p["id"])["content"]["raw"]
        url = prod.link(p["slug"])
        ad = cta.LABELS.get(lang, cta.LABELS["en"])["ad"]
        novo = raw
        # de tras para frente, para os pontos de insercao nao se deslocarem
        fim = re.search(r"<!-- wp:(?:heading|html)[^>]*-->\s*<h2[^>]*>(?:\s*)(?:Häufige Fragen|FAQ|Quellen|Preguntas frecuentes|Sources|Fuentes)", novo) \
            or re.search(r"<h2[^>]*>(?:\s*)(?:Häufige Fragen|FAQ|Quellen|Preguntas frecuentes|Sources|Fuentes)", novo)
        bl_final = _envolve(cta.render("final", copy, prod, url, lang), raw)
        novo = novo[:fim.start()] + bl_final + novo[fim.start():] if fim else novo + bl_final
        pos = _antes_do_h2(novo, 5)
        if pos is not None:
            novo = novo[:pos] + _envolve(cta.render("box", copy, prod, url, lang), raw) + novo[pos:]
        pos = _antes_do_h2(novo, 3)
        if pos is not None:
            aviso = f'<p style="font-size:12px;color:#78716c;margin:0">{_h.escape(ad)}</p>'
            novo = novo[:pos] + _envolve(aviso + cta.render("mid", copy, prod, url, lang), raw) + novo[pos:]
        if novo == raw:
            continue
        wp.update_post(p["id"], {"content": novo})
        feitos.append({"slug": p["slug"], "produto": prod.id})
        out.append(f"[{blog.key}] {p['slug']} -> {prod.name}")
    write_json(blog.data_dir / "produtos_em_artigos.json", {"data": str(date.today()), "feitos": feitos, "sem_produto_compativel": sem_match})
    out.append(f"[{blog.key}] {len(feitos)} artigos com produto; {len(sem_match)} sem produto compativel no catalogo")
    return out
