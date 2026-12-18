"""Fluxo completo de um artigo: pauta -> NeuronWriter -> pesquisa -> escrita ->
revisao (nota, tamanho, conformidade) -> imagens -> CTAs -> WordPress (rascunho)."""
from __future__ import annotations

import html as h
import json
import re
from datetime import date
from pathlib import Path
from typing import Any

from . import titulos as _titulos
from . import compliance, cta, design, images, keywords, llm, writer
from .config import Blog
from .neuron import Neuron, brief_from_query, missing_terms
from .site_profile import load_profile
from .storage import log, now, read_json, registrar, write_json
from .wordpress import WordPress, strip_html

T = {
    "faq": {"de": "Häufige Fragen", "fr": "Questions fréquentes", "en": "Frequently Asked Questions",
            "es": "Preguntas frecuentes", "pt": "Perguntas frequentes"},
    "note": {"de": "Hinweis", "fr": "Remarque", "en": "Note", "es": "Nota", "pt": "Observação"},
    "sources": {"de": "Quellen", "fr": "Sources", "en": "Sources", "es": "Fuentes", "pt": "Fontes"},
    "updated": {"de": "Aktualisiert am", "fr": "Mis à jour le", "en": "Updated on", "es": "Actualizado el", "pt": "Atualizado em"},
    "by": {"de": "von", "fr": "par", "en": "by", "es": "por", "pt": "por"},
    "photo": {"de": "Foto", "fr": "Photo", "en": "Photo", "es": "Foto", "pt": "Foto"},
    "tip": {"de": "Gut zu wissen", "fr": "Bon à savoir", "en": "Good to know", "es": "Dato clave", "pt": "Bom saber"},
    "label": {"de": "Ratgeber", "fr": "Guide", "en": "Guide", "es": "Guía", "pt": "Guia"},
    "review": {"de": "Review", "fr": "Avis", "en": "Review", "es": "Opinión", "pt": "Análise"},
}


def tr(key: str, lang: str) -> str:
    return T[key].get(lang, T[key]["en"])


FAQ_H2 = re.compile(r"<h2[^>]*>\s*(?:Perguntas frequentes|Häufige Fragen|FAQ|Preguntas frecuentes|Frequently Asked Questions|Questions fréquentes)[^<]*</h2>", re.I)


def tira_faq_repetido(html_body: str) -> str:
    """O FAQ vai num bloco proprio (com schema); se o texto tambem trouxe uma secao de FAQ, tira a repetida."""
    m = FAQ_H2.search(html_body)
    if not m:
        return html_body
    prox = re.search(r"<h2[\s>]", html_body[m.end():])
    fim = m.end() + prox.start() if prox else len(html_body)
    return html_body[:m.start()] + html_body[fim:]


def body_words(article_html: str) -> int:
    clean = re.sub(r"<!--.*?-->", " ", article_html)
    return len(strip_html(clean).split())


def _faq_html(faq: list[dict[str, str]], lang: str) -> str:
    if not faq:
        return ""
    schema = {
        "@context": "https://schema.org", "@type": "FAQPage",
        "mainEntity": [{"@type": "Question", "name": f["q"],
                        "acceptedAnswer": {"@type": "Answer", "text": f["a"]}} for f in faq],
    }
    return (design.faq_html(faq, tr("faq", lang)) +
            f'<script type="application/ld+json">{json.dumps(schema, ensure_ascii=False)}</script>')


def _article_schema(blog: Blog, article: dict[str, Any], cover_url: str | None) -> str:
    author = blog.get("author_name") or f"Redaktion {blog.url.split('//')[-1]}"
    try:
        from .areas import area as _area
        ar = _area(blog)
    except Exception:  # noqa: BLE001
        ar = "info"
    saude = ar == "info" and blog.key not in ("thedogbehaviorexpert",)
    tema = article.get("tema") or article["h1"].split(":")[0][:80]
    schema = {
        "@context": "https://schema.org", "@type": ["Article", "MedicalWebPage"] if saude else "Article",
        "about": {"@type": "MedicalCondition" if saude else "Thing", "name": tema},
        "headline": article["h1"][:110], "description": article["meta_description"],
        "inLanguage": blog.language_code, "datePublished": date.today().isoformat(),
        "dateModified": date.today().isoformat(),
        "author": {"@type": "Organization", "name": author, "url": blog.url},
        "publisher": {"@type": "Organization", "name": blog.url.split("//")[-1], "url": blog.url},
        "mainEntityOfPage": f"{blog.url}/{article['slug']}/",
    }
    if saude:
        schema["lastReviewed"] = date.today().isoformat()
    if cover_url:
        schema["image"] = cover_url
    return f'<script type="application/ld+json">{json.dumps(schema, ensure_ascii=False)}</script>'


def _sources_html(sources: list[dict[str, str]], lang: str) -> str:
    good = [s for s in sources or [] if s.get("url", "").startswith("http")]
    if not good:
        return ""
    items = "".join(f'<li><a href="{h.escape(s["url"])}" target="_blank" rel="noopener">{h.escape(s["title"])}</a></li>'
                    for s in good[:8])
    return f'<h2>{tr("sources", lang)}</h2><ul class="bap-sources">{items}</ul>'


def assemble(blog: Blog, article: dict[str, Any], product, tracking_id: str,
             cover_url: str | None = None) -> str:
    lang = blog.language_code
    body = design.decorate(article["html"], lang)
    if product:
        body = cta.inject(body, article["cta_copy"], product, tracking_id, lang)
    else:
        for p in cta.PLACEMENTS:
            body = body.replace(f"<!--CTA:{p}-->", "")
    body = re.sub(r"<!--IMG:\d-->", "", body)  # marcadores que sobraram
    author = blog.get("author_name") or f"Redaktion {blog.url.split('//')[-1]}"
    byline = (f'<p class="bap-byline" style="font-size:14px;color:#78716c;">'
              f'{tr("updated", lang)} {date.today().strftime("%d.%m.%Y")}'
              f' · ⏱ {design.reading_minutes(body_words(article["html"]))} {design.LBL["read"].get(lang, "min")}</p>')
    from . import ativo as _ativo
    _aviso = (blog.get("affiliate_disclosure") or "").strip() or (_ativo.disclosure(lang) if product else "")
    disclosure = (f'<p class="bap-disclosure" style="font-size:13px;color:#78716c;border-bottom:1px solid #e7e5e4;'
                  f'padding-bottom:10px;">{h.escape(_aviso)}</p>'
                  if product and _aviso else "")
    disclaimer = (f'<p class="bap-disclaimer" style="font-size:13px;color:#78716c;border-top:1px solid #e7e5e4;'
                  f'padding-top:12px;margin-top:30px;"><strong>{tr("note", lang)}:</strong> '
                  f'{h.escape(blog.medical_disclaimer.strip())}</p>'
                  if blog.get("medical_disclaimer") else "")
    return (byline + disclosure + body + _faq_html(article.get("faq", []), lang)
            + _sources_html(article.get("sources", []), lang) + disclaimer
            + _article_schema(blog, article, cover_url))


def add_images(blog: Blog, article: dict[str, Any], art_dir: Path, wp: WordPress | None,
               product=None) -> tuple[str, int | None, str | None]:
    """Cria capa + imagens do corpo. Devolve (html com <figure>, id da capa no WP, url da capa)."""
    slug, lang = article["slug"], blog.language_code
    html_body = article["html"]

    def save(data: bytes, name: str, alt: str, caption: str) -> tuple[str, int | None]:
        (art_dir / name).write_bytes(data)
        if wp is None:
            return name, None
        m = wp.upload_media(data, name, alt=alt, caption=caption)
        return m.get("source_url", name), m.get("id")

    # capa
    cover_photo, cover_data = images.escolher_foto(blog.data_dir, article.get("cover_query_en") or article["slug"].replace("-", " "), "large2x")
    cover_photo = [cover_photo] if cover_photo else []
    packshot = None
    if product is not None:
        from . import product_media
        try:
            packshot = product_media.get_packshot(blog, product)
            product.image_url = product_media.wp_image_url(blog, product, wp) or "" if wp else ""
        except Exception as e:  # noqa: BLE001
            log(blog.data_dir, f"Foto do produto indisponivel: {e}")
    is_review = product is not None and product.name.lower() in article["h1"].lower()
    cover_bytes = images.make_cover(article["h1"], blog.url,
                                    cover_data if cover_photo else None,
                                    packshot=packshot if is_review else None,  # caixa so na capa de resenha
                                    label=tr("review" if is_review else "label", lang))
    cover_url, cover_id = save(cover_bytes, f"{slug}-cover.jpg", article["h1"], "")

    # corpo
    for i, img in enumerate(article.get("images", [])[:3], start=1):
        marker = f"<!--IMG:{i}-->"
        p, data = images.escolher_foto(blog.data_dir, img["photo_query_en"], "large")
        credit = ""
        if p and data:
            credit = f' · {tr("photo", lang)}: {h.escape(p.get("photographer", ""))} / {p.get("source", "Pexels")}'
        if not data:
            data = images.make_tip_card(img["tip"], tr("tip", lang))
        url, _ = save(data, f"{slug}-{i}.jpg", img["alt"], img["caption"])
        figure = (f'<figure class="bap-figure"><img src="{h.escape(url)}" alt="{h.escape(img["alt"])}" '
                  f'loading="lazy" width="1200" style="width:100%;height:auto;border-radius:12px;">'
                  f'<figcaption style="font-size:13px;color:#78716c;">{h.escape(img["caption"])}{credit}</figcaption></figure>')
        if marker in html_body:
            html_body = html_body.replace(marker, figure, 1)
        else:  # sem marcador: antes do H2 n*2
            idx = [m.start() for m in re.finditer(r"<h2", html_body)]
            pos = idx[min(len(idx) - 1, i * 2 - 1)] if idx else len(html_body)
            html_body = html_body[:pos] + figure + html_body[pos:]
    return html_body, cover_id, cover_url


def pick_category(blog: Blog, item: dict[str, Any], article: dict[str, Any]) -> str | None:
    """Usa as categorias criadas pelo 'arrumar-wp'; nunca inventa categoria nova."""
    setup = read_json(blog.data_dir / "wp_setup.json", {})
    cats = setup.get("categorias") or []
    if not cats:
        return item.get("category") or blog.get("wp_category")
    words = set(re.findall(r"\w{4,}", f"{item.get('keyword','')} {item.get('category','')} {article.get('h1','')}".lower()))
    best, score = None, 0
    for c in cats:
        cw = set(re.findall(r"\w{4,}", f"{c['name']} {c.get('description','')}".lower()))
        sc = len(words & cw) + sum(1 for w in words for x in cw if len(w) > 5 and (w in x or x in w)) * 0.5
        if sc > score:
            best, score = c["name"], sc
    return best  # None = categoria padrao do site


def preferencias(blog: Blog) -> dict[str, Any]:
    """Escolhas feitas no painel: publicar direto? aplicar melhorias direto?"""
    return read_json(blog.data_dir / "preferencias.json", {})


INTENCAO_SCHEMA = {"type": "object", "properties": {"duplicado_de": {"type": ["integer", "null"]}},
                   "required": ["duplicado_de"], "additionalProperties": False}


def html_unescape(t: str) -> str:
    import html as _h
    return _h.unescape(t or "").replace("🔄", "").strip()


def mesma_intencao(blog: Blog, keyword: str) -> str | None:
    """Evita dois posts para a mesma busca (ex.: 'prostatavergroesserung' e 'vergroesserte prostata')."""
    if not keyword:
        return None
    try:
        posts = [{"url": x.get("url"), "titulo": x.get("h1"), "kw": x.get("keyword")}
                 for x in read_json(blog.data_dir / "history.json", []) if not x.get("refreshed_post") and x.get("url")]
        try:  # posts que estao no site agora (publicados e rascunhos), mesmo os que nao estao no historico
            wp = WordPress(blog)
            vivos = wp.all_posts() + wp.drafts()
            posts += [{"url": p.get("link"), "titulo": html_unescape((p.get("title") or {}).get("rendered")
                                                                      or (p.get("title") or {}).get("raw") or ""), "kw": ""}
                      for p in vivos]
        except Exception:  # noqa: BLE001
            posts += [{"url": p.get("url"), "titulo": p.get("title"), "kw": ""} for p in load_profile(blog).get("posts", [])]
        if not posts:
            return None
        vistos_t, unicos = set(), []
        for p in posts:
            t = (p.get("titulo") or "").lower()
            if t and t not in vistos_t:
                vistos_t.add(t)
                unicos.append(p)
        posts = unicos[:200]
        lista = "\n".join(f"{i}. {p['titulo']} ({p['kw']})" for i, p in enumerate(posts))
        r = llm.structured(
            f"Palavra-chave nova: \"{keyword}\" (idioma {blog.language_code}).\nArtigos que ja existem no blog:\n{lista}\n\n"
            "Algum desses artigos ja atende EXATAMENTE a mesma intencao de busca (o Google mostraria o mesmo resultado "
            "para as duas buscas, ex.: sinonimos, singular/plural, palavra composta)? Responda o numero ou null. "
            "Temas relacionados mas com intencao diferente (ex.: sintomas x tratamento especifico) NAO contam.",
            INTENCAO_SCHEMA, max_tokens=200, tag="canibalizacao")
        i = r.get("duplicado_de")
        return posts[i]["url"] if isinstance(i, int) and 0 <= i < len(posts) else None
    except Exception:  # noqa: BLE001
        return None


def run_one(blog: Blog, keyword: str | None = None, dry_run: bool = False,
            product_id: str | None = None, existing: dict[str, Any] | None = None,
            publicar: bool | None = None, instrucoes: str | None = None, layout: str | None = None) -> dict[str, Any]:
    """existing = post publicado a atualizar: {id, url, slug, title, html}. layout = modelo de vitrine escolhido a mao."""
    d = blog.data_dir
    profile = load_profile(blog)

    # 1. Pauta
    if keyword:
        item = {"keyword": keyword, "secondary": [], "intent": "", "article_type": "",
                "angle": "", "product_id": product_id, "category": blog.get("wp_category") or ""}
        # se a palavra ja esta na fila, usa os dados da pauta (layout, intencao, secundarias, angulo)
        noq = next((x for x in read_json(blog.data_dir / "queue.json", [])
                    if str(x.get("keyword", "")).strip().lower() == keyword.strip().lower()), None)
        if noq:
            item = {**item, **{k: v for k, v in noq.items() if v not in (None, "")}, "product_id": product_id or noq.get("product_id") or ""}
    else:
        item = keywords.next_item(blog)
        if not item:
            raise RuntimeError("Fila vazia e nao foi possivel planejar novas pautas")
    if layout:
        item = {**item, "layout": layout}
    log(d, f"== Artigo: '{item['keyword']}'")

    product = cta.pick_product(blog.products, item.get("product_id"),
                               item["keyword"] + " " + (item.get("angle") or ""))
    log(d, f"Produto: {product.name if product else 'nenhum'}")

    if keyword and not existing and not dry_run:
        ja = [h for h in read_json(d / "history.json", [])
              if str(h.get("keyword", "")).strip().lower() == keyword.strip().lower() and not h.get("refreshed_post")]
        if ja:
            raise RuntimeError(f"Ja existe artigo para '{keyword}' ({ja[-1].get('url')}): nao escrevo de novo")
    if not existing and not dry_run:
        canibal = mesma_intencao(blog, item["keyword"])
        if canibal:
            keywords.pop_item(blog, item["keyword"])
            log(d, f"Pulado: '{item['keyword']}' tem a mesma intencao de busca de {canibal}")
            raise RuntimeError(f"'{item['keyword']}' tem a mesma intencao de busca do post {canibal}: "
                               "melhore aquele em vez de criar outro (evita canibalizacao no Google)")
    # 2. NeuronWriter (se falhar, ex. limite mensal, segue so com o Claude)
    brief, query_id, nw = None, None, None
    from . import own_brief
    limit = int(blog.get("neuron_monthly_limit", 75))
    reserve = int(blog.get("neuron_reserve", 5))
    left = own_brief.neuron_credits_left(limit)
    # creditos baixos: guarda o NeuronWriter para pautas de compra/review
    save_credit = left <= reserve or (left <= 20 and item.get("intent") == "informational")
    if blog.get("use_neuronwriter") and "TODO" not in str(blog.get("neuron_project")):
        try:
            nw = Neuron()
            query_id = nw.find_query(blog.neuron_project, item["keyword"], blog.neuron_language, blog.neuron_engine)
            if not query_id and not save_credit:
                query_id = nw.new_query(blog.neuron_project, item["keyword"], blog.neuron_language,
                                        blog.neuron_engine, blog.get("competitors_mode", "top-intent"))["query"]
                own_brief.register_neuron_use()
                log(d, f"NeuronWriter: nova analise {query_id} (gasta 1 credito; restam ~{left - 1} no mes)")
            if query_id:
                brief = brief_from_query(nw.wait_ready(query_id))
                log(d, f"NeuronWriter: briefing pronto (concorrentes ~{brief.get('word_count_target')} palavras)")
            else:
                nw = None
                log(d, f"NeuronWriter: poupando credito (restam {left}); usando briefing proprio")
        except Exception as e:  # noqa: BLE001
            log(d, f"NeuronWriter indisponivel ({e}); usando briefing proprio")
            nw, query_id, brief = None, None, None
    if brief is None:
        try:
            brief = own_brief.build(blog, item["keyword"])
            log(d, f"Briefing proprio pronto: {len(brief.get('content_terms', []))} termos, "
                   f"meta ~{brief.get('word_count_target')} palavras")
        except Exception as e:  # noqa: BLE001
            log(d, f"Briefing proprio falhou ({e}); seguindo so com a pesquisa")

    if instrucoes:
        item["instrucoes_extra"] = instrucoes

    # 3. Pesquisa + escrita
    notes = writer.research(blog, item, product)
    history = read_json(d / "history.json", [])
    links = profile.get("posts", []) + [{"url": x.get("url"), "title": x.get("h1")} for x in history if x.get("url")]
    if existing:
        links = [x for x in links if x.get("url", "").rstrip("/") != existing["url"].rstrip("/")]
    try:  # site de aluguel: palavras-chave e buscas reais da cidade (volume) para o redator e o painel
        from .areas import area as _area_de
        if _area_de(blog) == "aluguel":
            from . import aluguel as _aluguel
            item["palavras"] = _aluguel.palavras_do_artigo(blog, item)
    except Exception as e:  # noqa: BLE001
        log(d, f"Palavras-chave do site de aluguel nao carregadas: {e}")
    article = writer.write_article(blog, item, brief, product, links, notes, existing=existing)
    if existing:
        article["slug"] = existing["slug"]
    log(d, f"Rascunho escrito: {body_words(article['html'])} palavras")

    # 4. Revisao: nota NeuronWriter + tamanho minimo + promessas proibidas
    score = None
    revisoes: list[str] = []
    _pref = preferencias(blog)
    min_words = int(_pref.get("palavras_minimas") or blog.word_count_min)
    nota_min = float(_pref.get("nota_minima") or blog.min_neuron_score)
    meta = float(blog.get("neuron_target") or blog.min_neuron_score)
    notas: list[float] = []
    for rnd in range(blog.max_revisions + 1):
        banned = compliance.banned_claims(article["html"] + json.dumps(article["cta_copy"], ensure_ascii=False),
                                          blog.language_code)
        words = body_words(article["html"])
        if nw and query_id:
            try:
                score = nw.evaluate(query_id, article["html"], article["seo_title"], article["meta_description"])
            except Exception as e:  # noqa: BLE001
                log(d, f"NeuronWriter evaluate falhou: {e}")
        elif brief and brief.get("source") == "claude":
            score = own_brief.coverage_score(brief, strip_html(article["html"]) + " " + article["seo_title"])
        log(d, f"Rodada {rnd}: nota={score} | palavras={words} | promessas proibidas={len(banned)}")
        ok_score = score is None or score >= meta
        ok_len = words >= min_words
        if score is not None:
            notas.append(score)
        # para se ja bateu a meta, se acabaram as rodadas, ou se a nota parou de subir (2 rodadas sem ganho)
        parou = len(notas) >= 3 and notas[-1] <= notas[-3] and score >= blog.min_neuron_score
        if (ok_score and ok_len and not banned) or rnd == blog.max_revisions or (parou and ok_len and not banned):
            break
        miss = missing_terms(brief, strip_html(article["html"])) if brief and not ok_score else []
        if brief and not ok_score:
            log(d, f"Termos do NeuronWriter faltando: {len(miss)} -> {', '.join(miss[:15])}")
        try:
            rev = writer.revise(blog, article, miss, banned, score, min_words=min_words, words=words)
        except RuntimeError as e:
            if "max_tokens" not in str(e):
                raise
            # a revisao entrou em loop e estourou o limite: segue com o texto atual em vez de perder o artigo
            log(d, f"Revisao cortada (max_tokens) na rodada {rnd}; seguindo com o texto atual")
            break
        article.update({k: rev[k] for k in ("html", "seo_title", "meta_description")})
        log(d, f"Revisado: {rev['changes'][:200]}")
        revisoes.append(rev["changes"][:400])

    # 5. Originalidade
    try:
        existing_texts = [strip_html(p.get("content", {}).get("rendered", ""))
                          for p in WordPress(blog, auth=False).all_posts()
                          if not existing or p.get("id") != existing["id"]]
    except Exception:  # noqa: BLE001
        existing_texts = []
    overlap = compliance.internal_overlap(article["html"], existing_texts)
    if overlap > 0.15:
        log(d, f"ATENCAO: {overlap:.0%} do texto repete trechos de um post existente")
    cs = compliance.copyscape(article["html"])
    if cs:
        log(d, f"Copyscape: maior coincidencia {cs['max_percent']}%")

    # 6. Imagens + montagem final
    art_dir = d / "articles"
    art_dir.mkdir(exist_ok=True)
    wp = None if dry_run else WordPress(blog)
    try:
        article["html"], cover_id, cover_url = add_images(blog, article, art_dir, wp, product)
        log(d, "Imagens: capa + 3 imagens no corpo")
    except Exception as e:  # noqa: BLE001
        cover_id, cover_url = None, None
        log(d, f"Imagens falharam (artigo segue sem): {e}")
        try:  # todo post sai com imagem destacada: capa simples de reserva
            if wp is not None:
                m = wp.upload_media(images.make_cover(article["h1"], blog.url, None, label=""), f"{article['slug']}-cover.jpg", alt=article["h1"])
                cover_id, cover_url = m.get("id"), m.get("source_url")
                log(d, "Capa de reserva criada")
        except Exception as e2:  # noqa: BLE001
            log(d, f"Capa de reserva falhou: {e2}")

    tracking_id = f"{blog.key[:4]}{article['slug'][:18]}"
    if article.get("faq"):
        article["html"] = tira_faq_repetido(article["html"])
    final_html = assemble(blog, article, product, tracking_id, cover_url)
    layout_usado = None
    if not existing or preferencias(blog).get("tipo_site") == "aluguel":  # vitrine (no site de aluguel tambem ao melhorar)
        from . import vitrine
        final_html, layout_usado = vitrine.aplicar(blog, item, product, final_html)
    banned_final = compliance.banned_claims(final_html, blog.language_code)

    report = {
        "keyword": item["keyword"], "h1": article["h1"], "slug": article["slug"],
        "seo_title": article["seo_title"], "meta_description": article["meta_description"],
        "neuron_score": score, "neuron_query": query_id, "words": body_words(article["html"]),
        "product": product.id if product else None, "tracking_id": tracking_id,
        "banned_claims_left": banned_final, "internal_overlap": overlap,
        "copyscape": cs, "created_at": now(),
        "refreshed_post": existing["id"] if existing else None,
    }
    (art_dir / f"{article['slug']}.html").write_text(preview_page(article, final_html, cover_url), encoding="utf-8")
    write_json(art_dir / f"{article['slug']}.json", {**report, "article": article})

    # o que mudou (aparece no painel com check)
    mudancas = []
    if existing:
        antes = body_words(existing.get("html") or "")
        mudancas.append(f"Texto reescrito: {antes} -> {report['words']} palavras")
    else:
        mudancas.append(f"Artigo novo com {report['words']} palavras")
    if score is not None:
        mudancas.append(f"Nota de SEO (NeuronWriter/analise propria): {score:.0f} de 100 (meta 100; minimo aceitavel {blog.min_neuron_score})")
    mudancas.append(f"Titulo SEO: {article['seo_title']}")
    mudancas.append(f"Meta descricao: {article['meta_description']}")
    if product:
        mudancas.append(f"CTAs para {product.name}: topo, meio, caixa de produto, final e barra fixa no celular")
    if cover_id:
        mudancas.append("Capa nova a prova de corte + imagens no corpo com texto alternativo")
    if article.get("faq"):
        mudancas.append(f"FAQ com {len(article['faq'])} perguntas + marcacao FAQ para o Google")
    if article.get("sources"):
        mudancas.append(f"{len(article['sources'])} fontes citadas com link")
    mudancas.append("Marcacao Article (schema) + resposta rapida no inicio (ajuda IAs a citar o post)")
    if instrucoes:
        mudancas.append("Plano da analise de concorrentes aplicado")
    mudancas += [f"Revisao: {r}" for r in revisoes]
    if banned_final:
        mudancas.append(f"ATENCAO: frases de promessa ainda presentes: {', '.join(banned_final[:3])}")
    if layout_usado:
        mudancas.append(f"Layout de vitrine: {layout_usado}")
        report["layout"] = layout_usado
    if item.get("palavras"):
        report["palavras"] = item["palavras"]
        pp = item["palavras"]
        mudancas.append(f"Palavras-chave: {pp['principal']['keyword']} ({pp['principal'].get('volume') or 0} buscas/mes em {pp['cidade']})"
                        f" + {len(pp.get('secundarias') or [])} buscas da cidade no texto")
    report["mudancas"] = mudancas

    # publicar direto? (escolha do painel) - com trava de qualidade
    prefs = preferencias(blog)
    if publicar is None:
        publicar = bool(prefs.get("aplicar_melhorias_direto" if existing else "publicar_novos_direto"))
    trava = []
    if banned_final:
        trava.append("frases de promessa proibidas")
    if report["words"] < min_words:
        trava.append("texto curto")
    if score is not None and score < nota_min - 8:
        trava.append(f"nota {score:.0f} baixa")
    if overlap > 0.3:
        trava.append("texto repete outro post")
    if prefs.get("trava_qualidade") is False and trava:  # desligada no painel: so registra
        mudancas.append(f"Trava de qualidade desligada; publicado mesmo com: {', '.join(trava)}")
        trava = []
    if publicar and trava:
        log(d, f"Publicacao direta BLOQUEADA pela trava de qualidade ({', '.join(trava)}): fica como rascunho")
        mudancas.append(f"Ficou como rascunho pela trava de qualidade: {', '.join(trava)}")
        publicar = False

    # 7. WordPress + NeuronWriter
    if wp is not None:
        post = wp.create_post(
            title=("🔄 " + article["h1"]) if existing else article["h1"], content=final_html, slug=article["slug"], excerpt=article["excerpt"],
            status="publish" if (publicar and not existing) else blog.publish_status, category=pick_category(blog, item, article),
            tags=article.get("tags"), seo_title=_titulos.cortar(article["seo_title"], 60),
            meta_description=_titulos.cortar(article["meta_description"], 155), focus_keyword=item["keyword"],
            featured_media=cover_id, replaces=existing["id"] if existing else None,
        )
        report.update({"wp_id": post["id"], "url": post.get("link"), "status": post.get("status")})
        log(d, f"WordPress: post {post['id']} salvo como '{post.get('status')}'")
        if nw and query_id:
            try:
                nw.import_content(query_id, final_html, article["seo_title"], article["meta_description"])
            except Exception as e:  # noqa: BLE001
                log(d, f"NeuronWriter import falhou (nao critico): {e}")

    history.append(report)
    write_json(d / "history.json", history)
    if not existing:  # tira da fila (tambem quando foi pedido pelo painel/chat), para nao escrever duas vezes
        try:
            keywords.pop_item(blog, item["keyword"])
        except Exception:  # noqa: BLE001
            pass
    if wp is not None:
        if existing and publicar:
            from . import aprovar
            aprovar.aprovar(blog, [report["wp_id"]], registrar_feito=False)
            report["status"] = "publish"
            registrar(d, "melhoria aplicada", article["h1"], existing["url"], mudancas)
        elif existing:
            registrar(d, "melhoria (rascunho)", article["h1"], existing["url"], mudancas)
        elif report.get("status") == "publish":
            registrar(d, "artigo publicado", article["h1"], report.get("url"), mudancas)
            try:
                from .seo_data import enviar_sitemap
                enviar_sitemap(blog)
            except Exception:  # noqa: BLE001
                pass
        else:
            registrar(d, "artigo novo (rascunho)", article["h1"], report.get("url"), mudancas)
    if not existing and not dry_run:  # guia da Amazon publicado -> reviews dos melhores produtos entram na fila, intercalados
        try:
            from . import amazon_reviews
            for m in amazon_reviews.enfileirar(blog):
                log(d, f"Reviews Amazon: {m}")
            amazon_reviews.otimizar(blog)  # so ficam na fila os reviews que alguem busca (marca+modelo)
        except Exception as e:  # noqa: BLE001
            log(d, f"Reviews Amazon: nao enfileirado ({str(e)[:100]})")
    return report


def preview_page(article: dict[str, Any], body: str, cover: str | None = None) -> str:
    cover_tag = f'<img src="{h.escape(cover)}" alt="" style="width:100%;border-radius:14px">' if cover else ''
    return f"""<!DOCTYPE html><html><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>{h.escape(article['seo_title'])}</title>
<meta name="description" content="{h.escape(article['meta_description'])}">
<style>body{{font-family:Georgia,serif;max-width:760px;margin:40px auto;padding:0 18px;line-height:1.7;color:#1c1917}}
h1,h2,h3{{font-family:system-ui,sans-serif;line-height:1.25}} table{{border-collapse:collapse;width:100%}}
td,th{{border:1px solid #e7e5e4;padding:8px}} .bap-summary{{background:#f5f5f4;border-radius:12px;padding:6px 20px}}
figure{{margin:28px 0}}
@media(max-width:700px){{.bap-sticky{{display:flex!important;position:fixed;bottom:0;left:0;right:0;gap:10px;
align-items:center;justify-content:space-between;background:#1c1917;color:#fff;padding:10px 14px;font:600 14px system-ui;z-index:99}}
.bap-sticky a{{background:#e8590c;color:#fff;padding:10px 14px;border-radius:8px;text-decoration:none;white-space:nowrap}}}}
</style></head><body>{cover_tag}<h1>{h.escape(article['h1'])}</h1>{body}</body></html>"""
