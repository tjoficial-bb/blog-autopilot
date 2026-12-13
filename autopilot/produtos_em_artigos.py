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
        low = texto.lower()
        ranque = sorted(((sum(low.count(t.lower()) for t in pr.topics), pr) for pr in prods), key=lambda x: -x[0])
        prod = None
        for sc, pr in ranque[:3]:
            if sc < 3:
                break
            try:
                v = llm.structured(
                    f"Article title: '{titulo}'. Candidate product to recommend at the end: '{pr.name}' ({'; '.join(pr.selling_points[:3])}; topics: {', '.join(pr.topics[:6])}). "
                    "Answer fit=true ONLY if a reader of this article would naturally want this exact product, the article's subject is the same health need, "
                    "the article is not itself a review of a different named product, and the article is not about pets or animals unless the product is for pets. "
                    "If unsure, fit=false.",
                    {"type": "object", "properties": {"fit": {"type": "boolean"}, "reason": {"type": "string"}}, "required": ["fit", "reason"]},
                    max_tokens=300, tag="cta-fit")
            except Exception:  # noqa: BLE001
                continue
            if v.get("fit"):
                prod = pr
                break
        if not prod:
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


def _tira_blocos(raw: str) -> str:
    """Remove os blocos <div class="bap-cta ...">...</div> (com o aviso e o wrapper wp:html que a insercao colocou)."""
    while True:
        m = re.search(r'(?:<!-- wp:html -->\s*)?(?:<p style="font-size:12px;color:#78716c;margin:0">[^<]*</p>)?<div class="bap-cta', raw)
        if not m:
            return raw
        i = raw.index('<div class="bap-cta', m.start())
        depth, j = 0, i
        for t in re.finditer(r"<div\b|</div>", raw[i:]):
            depth += 1 if t.group(0) != "</div>" else -1
            if depth == 0:
                j = i + t.end()
                break
        fim = re.match(r"\s*<!-- /wp:html -->\s*", raw[j:])
        raw = raw[:m.start()] + raw[j + (fim.end() if fim else 0):]


def desfazer(blog, ids_slugs: list[str] | None = None) -> list[str]:
    wp = WordPress(blog)
    feitos = {x["slug"] for x in read_json(blog.data_dir / "produtos_em_artigos.json", {}).get("feitos", [])}
    alvo = set(ids_slugs) if ids_slugs else feitos
    out = []
    for p in wp.all_posts():
        if p["slug"] not in alvo:
            continue
        raw = wp.get_post(p["id"])["content"]["raw"]
        novo = _tira_blocos(raw)
        if novo != raw:
            wp.update_post(p["id"], {"content": novo})
            out.append(f"[{blog.key}] {p['slug']}: CTA removido")
    write_json(blog.data_dir / "produtos_em_artigos.json", {"data": str(date.today()), "feitos": [], "desfeito": sorted(alvo)})
    out.append(f"[{blog.key}] {len(out)} artigos revertidos")
    return out
