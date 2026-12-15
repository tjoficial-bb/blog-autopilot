"""Monta e insere o modelo de layout certo em cada artigo novo (produto fisico, produto digital ou site de aluguel)."""
from __future__ import annotations

import re
from html import escape as html_escape
from typing import Any

from . import layouts, llm
from .config import Blog
from .storage import log

DIGITAIS = ("digistore24", "clickbank", "hotmart", "nutriprofits", "buygoods", "maxweb", "smartadv")

ESQ_DIG = {"type": "object", "properties": {"produto": {"type": "object", "properties": {
    "nome": {"type": "string"}, "oque_e": {"type": "string"}, "problema": {"type": "string"}, "nota": {"type": "number"},
    "oque_recebe": {"type": "array", "items": {"type": "string"}}, "beneficios": {"type": "array", "items": {"type": "string"}},
    "para_quem": {"type": "array", "items": {"type": "string"}}, "nao_para_quem": {"type": "array", "items": {"type": "string"}},
    "garantia": {"type": "string"}, "pros": {"type": "array", "items": {"type": "string"}},
    "contras": {"type": "array", "items": {"type": "string"}}, "veredito": {"type": "string"}},
    "required": ["nome", "oque_e", "problema", "nota", "oque_recebe", "beneficios", "para_quem", "nao_para_quem", "garantia",
                 "pros", "contras", "veredito"]}}, "required": ["produto"]}

ESQ_LOCAL = {"type": "object", "properties": {
    "chamada": {"type": "string"}, "servicos": {"type": "array", "items": {"type": "object", "properties": {
        "titulo": {"type": "string"}, "texto": {"type": "string"}}, "required": ["titulo", "texto"]}},
    "passos": {"type": "array", "items": {"type": "string"}}, "bairros": {"type": "array", "items": {"type": "string"}}},
    "required": ["chamada", "servicos", "passos", "bairros"]}


def _attr(product: Any, k: str) -> Any:
    return product.get(k) if isinstance(product, dict) else getattr(product, k, None)


def _prefs(blog: Blog) -> dict:
    from .pipeline import preferencias
    return preferencias(blog)


def familia_do_artigo(blog: Blog, item: dict, product: Any) -> str | None:
    p = _prefs(blog)
    from .areas import area_de
    ar = area_de(p)
    if ar == "aluguel":
        return "local"
    from . import amazon
    if ar == "marketplace":  # site de marketplace: artigo de compra sempre no modelo de loja/guia
        return "fisico" if (amazon.ativo(blog) or item.get("layout") in ("loja", "revista", "ranking", "comparador", "produto")) and \
            (amazon.eh_artigo_de_compra(item["keyword"], item.get("intent", "")) or item.get("layout")) else None
    if product and str(_attr(product, "network") or "").lower() == "awin":
        return "fisico"  # produto OTTO/Awin: guia de compra no modelo de loja, com dados e fotos do feed
    if str(item.get("origem") or "").startswith("amazon") and item.get("layout") in ("loja", "revista", "ranking", "comparador", "produto") and amazon.ativo(blog):
        return "fisico"  # pauta de guia de compra da Amazon: sempre o modelo de loja, mesmo que o catalogo tenha um produto parecido
    rede0 = str(_attr(product, "network") or "").lower() if product else ""
    if item.get("layout") in ("loja", "revista", "ranking", "comparador", "produto") and amazon.ativo(blog) and rede0 not in DIGITAIS:
        return "fisico"  # pauta de guia de compra da Amazon em site de conteudo (ex.: brasmed.de)
    rede = str(_attr(product, "network") or "").lower() if product else ""
    if product and rede in DIGITAIS and p.get("layout_digital", "auto") != "nenhum" and \
            (item.get("intent") in ("review", "commercial", "transactional") or item.get("layout") in ("review", "bridge")):
        return "digital"
    return None


def _dados_digital(blog: Blog, item: dict, product: Any) -> dict:
    info = {k: _attr(product, k) for k in ("name", "selling_points", "guarantee", "offer", "topics")}
    feed = {}
    try:  # feed do NutriProfits: descricao e foto oficiais do produto
        from . import nutriprofits
        feed = nutriprofits.por_link(_attr(product, "hoplink")) if str(_attr(product, "network") or "").lower() == "nutriprofits" else {}
    except Exception:  # noqa: BLE001
        feed = {}
    if feed.get("descricao"):
        info["descricao_oficial_do_feed"] = feed["descricao"][:900]
    d = llm.structured(
        f"Produto digital de afiliado: {info}\nArtigo do blog {blog.url} (idioma {blog.language_code}) sobre '{item['keyword']}'.\n"
        "Monte o resumo honesto do produto para o leitor, no idioma do blog: o que e, o problema que resolve, o que a pessoa recebe "
        "(so o que constar nas informacoes), para quem e e para quem nao e, garantia (vazio se nao houver), 3 pros e 2 contras reais, "
        "nota da redacao 1.0-5.0 e veredito de 1-2 frases. Nada de promessa de cura ou resultado garantido; nada inventado.",
        ESQ_DIG, model=blog.model, max_tokens=3000, tag="vitrine-digital")
    if feed.get("imagem"):
        d["imagem"] = feed["imagem"]
    return d


def _dados_local(blog: Blog, item: dict) -> dict:
    lead = _prefs(blog).get("lead") or {}
    return llm.structured(
        f"Site de servico local: {lead.get('servico') or blog.get('niche') or ''} em {lead.get('cidade') or ''} ({blog.url}, idioma {blog.language_code}).\n"
        f"Artigo sobre '{item['keyword']}'. Gere: chamada curta para pedir orcamento ligada ao tema do artigo; 4 a 6 servicos (titulo + 1 frase); "
        "3 passos de como funciona o atendimento; 8 a 15 bairros/regioes reais DENTRO do municipio (nunca outras cidades da regiao metropolitana). Nada de preco, avaliacao ou numero inventado.",
        ESQ_LOCAL, model=blog.model, max_tokens=2500, tag="vitrine-local")


def _schema_guia(blog: Blog, item: dict, dados: dict) -> str:
    """JSON-LD do guia de compra: ItemList de produtos, cada um com avaliacao EDITORIAL da redacao (sem preco nem estrelas da Amazon)."""
    import json as _json
    ps = sorted(dados.get("produtos") or [], key=lambda x: -float(x.get("nota") or 0))
    if len(ps) < 2:
        return ""
    org = {"@type": "Organization", "name": str(blog.get("name") or blog.url), "url": blog.url}
    itens = []
    for i, pr in enumerate(ps, 1):
        nota = float(pr.get("nota") or 0)
        escala = 5 if nota <= 5 else 10
        prod = {"@type": "Product", "name": pr["nome"], "brand": {"@type": "Brand", "name": pr.get("marca") or pr["nome"].split()[0]},
                "description": (pr.get("resumo") or "")[:300],
                "review": {"@type": "Review", "author": org, "reviewBody": (pr.get("veredito") or pr.get("resumo") or "")[:300],
                           "reviewRating": {"@type": "Rating", "ratingValue": round(nota, 1), "bestRating": escala, "worstRating": 1}}}
        if pr.get("imagem"):
            prod["image"] = pr["imagem"]
        itens.append({"@type": "ListItem", "position": i, "item": prod})
    ld = {"@context": "https://schema.org", "@type": "ItemList", "name": item.get("keyword") or "", "itemListOrder": "https://schema.org/ItemListOrderDescending",
          "numberOfItems": len(itens), "itemListElement": itens}
    return '\n<script type="application/ld+json">' + _json.dumps(ld, ensure_ascii=False).replace("</", "<\\/") + "</script>"


def aplicar(blog: Blog, item: dict, product: Any, final_html: str) -> tuple[str, str | None]:
    """Devolve (html, modelo usado ou None)."""
    fam = familia_do_artigo(blog, item, product)
    if not fam:
        print(f"  Layout: sem familia para '{item.get('keyword')}' (layout={item.get('layout')})", flush=True)
        return final_html, None
    p = _prefs(blog)
    eh_pagina = str(item.get("article_type") or "").startswith("pagina")  # paginas de servico/regiao e paginas ponte
    pref = item.get("layout") or (p.get("layout_pagina") if eh_pagina and p.get("layout_pagina") else None) \
        or p.get({"fisico": "layout_fisico", "digital": "layout_digital", "local": "layout_local"}[fam])
    pref = None if pref in (None, "", "auto") else pref
    modelo = layouts.escolher(fam, item["keyword"], pref)
    try:
        awin_ = fam == "fisico" and bool(product) and str(_attr(product, "network") or "").lower() == "awin"
        if awin_:
            from . import otto
            dados = otto.escolher_produtos(blog, item["keyword"], str(_attr(product, "id") or ""), n=4 if modelo == "produto" else 5, foco=(modelo == "produto"))
            if len(dados.get("produtos") or []) < 3:
                print(f"  Layout OTTO: so {len(dados.get('produtos') or [])} produtos no feed (minimo 3)", flush=True)
                log(blog.data_dir, f"Layout OTTO: so {len(dados.get('produtos') or [])} produtos para '{item['keyword']}'")
                return final_html, None
            link = lambda pr: pr["link"]  # noqa: E731
        elif fam == "fisico":
            from . import amazon
            unico = modelo == "produto"
            dados = amazon.escolher_produtos(blog, item["keyword"], n=4 if unico else 5, foco=unico)
            if len(dados.get("produtos") or []) < (2 if unico else 3):  # uma segunda tentativa antes de desistir
                dados = amazon.escolher_produtos(blog, item["keyword"], n=4 if unico else 5, foco=unico)
            if len(dados.get("produtos") or []) < (2 if unico else 3):
                print(f"  Layout: a pesquisa de produtos voltou com {len(dados.get('produtos') or [])} itens (minimo 3)", flush=True)
                log(blog.data_dir, f"Layout Amazon: so {len(dados.get('produtos') or [])} produtos encontrados para '{item['keyword']}'")
                return final_html, None
            link = lambda pr: amazon.link(blog, pr)  # noqa: E731
            try:  # imagens ORIGINAIS desenhadas pelo sistema (banner do podio + cartao de cada produto); nunca foto de loja
                from . import imagens_produto
                from .wordpress import WordPress
                wp_ = WordPress(blog)
                slug_k = re.sub(r"[^a-z0-9]+", "-", item["keyword"].lower().translate(str.maketrans({"ä": "a", "ö": "o", "ü": "u", "ß": "ss"}))).strip("-") or "guide"
                lang_ = str(blog.language_code)[:2]
                ps_ = list(dados["produtos"]) if unico else sorted(dados["produtos"], key=lambda x: -float(x.get("nota") or 0))
                m = wp_.upload_media(imagens_produto.cartao(ps_[0], 0, lang_, slug_k) if unico else imagens_produto.banner(item["keyword"], ps_, lang_, slug_k),
                                     f"{slug_k}-top.jpg", alt=item["keyword"])
                dados["imagem"] = m.get("source_url") or ""
                try:  # foto de banco gratuito (Pexels/Pixabay, uso comercial) do TIPO de produto, dentro do cartao
                    from . import images
                    consultas = (imagens_produto.consultas_foto(blog, [x["nome"] for x in dados["produtos"]])
                                 if _prefs(blog).get("foto_banco_produto") else [""] * len(dados["produtos"]))
                except Exception:  # noqa: BLE001
                    consultas = [""] * len(dados["produtos"])
                try:
                    for pr_, t_ in zip(dados["produtos"], imagens_produto.tipos_de(blog, [x["nome"] for x in dados["produtos"]])):
                        pr_["tipo"] = t_
                except Exception:  # noqa: BLE001
                    pass
                for n_, pr in enumerate(dados["produtos"], 1):
                    pos = next((k + 1 for k, x in enumerate(ps_) if x is pr), n_)
                    foto_b = None
                    if consultas[n_ - 1]:
                        try:
                            _, foto_b = images.escolher_foto(blog.data_dir, consultas[n_ - 1])
                        except Exception:  # noqa: BLE001
                            foto_b = None
                    mm = wp_.upload_media(imagens_produto.cartao(pr, pos, lang_, slug_k, foto_b), f"{slug_k}-{pos}.jpg", alt=pr["nome"])
                    pr["imagem"] = mm.get("source_url") or ""
                if unico and dados["produtos"][0].get("imagem"):
                    dados["imagem"] = dados["produtos"][0]["imagem"]
                try:  # foto real informada pelo dono (SiteStripe, hospedada na Amazon) tem prioridade sobre o cartao desenhado
                    from .amazon_links import carregar_fotos
                    reais = carregar_fotos(blog)
                    for pr in dados["produtos"]:
                        if reais.get(pr.get("asin") or ""):
                            pr["imagem"] = reais[pr["asin"]]
                    if unico and reais.get(dados["produtos"][0].get("asin") or ""):
                        dados["imagem"] = reais[dados["produtos"][0]["asin"]]
                except Exception:  # noqa: BLE001
                    pass
            except Exception as e:  # noqa: BLE001
                print(f"  (sem imagens de produto: {e})", flush=True)
        elif fam == "digital":
            dados = _dados_digital(blog, item, product)
            href = _attr(product, "hoplink") or ""
            link = lambda pr: href  # noqa: E731
        else:
            dados = _dados_local(blog, item)
            dados["cidade"] = (p.get("lead") or {}).get("cidade") or ""
            link = lambda pr: "#bap-wa"  # noqa: E731
        partes = layouts.render(modelo, blog.language_code, dados, link)
        if awin_:
            from . import otto
            partes = otto.trocar_textos(partes, str(blog.language_code)[:2], otto.loja_de(str(_attr(product, "id") or "")))
        log(blog.data_dir, f"Layout '{modelo}' ({fam}) aplicado no artigo")
        novo = layouts.inserir(final_html, partes)
        if fam == "fisico":  # guia de compra: sem fotos de banco de imagens no corpo (nao mostram o produto); so as imagens dos produtos
            novo = re.sub(r'<figure class="bap-figure">.*?</figure>', "", novo, flags=re.S)
            novo += _schema_guia(blog, item, dados)  # ItemList + Product/Review editorial: estrelas e lista no Google
        if False:  # (desativado) fotos do corpo com link
            try:
                top = dados["produtos"][0] if modelo == "produto" else sorted(dados["produtos"], key=lambda x: -float(x.get("nota") or 0))[0]
                href = html_escape(link(top), quote=True)
                novo = re.sub(r'(<figure class="bap-figure">)(<img\b[^>]*>)',
                              lambda m: f'{m.group(1)}<a href="{href}" rel="sponsored nofollow noopener" target="_blank">{m.group(2)}</a>', novo)
            except Exception:  # noqa: BLE001
                pass
        if fam == "local":  # artigo de site de aluguel com cara de landing: contato no topo, no meio e no fim
            tema = (p.get("lead") or {}).get("servico") or item["keyword"]
            novo = layouts.ctas_meio(novo, blog.language_code, tema)
        return novo, modelo
    except Exception as e:  # noqa: BLE001
        log(blog.data_dir, f"Layout {modelo}: nao aplicado ({e})")
        print(f"  Layout {modelo}: nao aplicado ({type(e).__name__}: {e})", flush=True)
        return final_html, None


def refazer_layout(blog: Blog, post_url: str, produto_id: str = "") -> str:
    """Troca so o layout de um post ja publicado (sem reescrever o texto): tira as caixas antigas e poe as do modelo atual."""
    from bs4 import BeautifulSoup
    from .wordpress import WordPress
    wp = WordPress(blog)
    alvo = None
    mid = re.search(r"[?&]p=(\d+)", post_url)
    if mid:  # rascunho: endereco ?p=ID
        alvo = wp.get_post(int(mid.group(1)))
    for p in ([] if alvo else wp.all_posts()):
        if p["link"].rstrip("/") == post_url.rstrip("/"):
            alvo = p
            break
    if not alvo:
        raise RuntimeError(f"Post nao encontrado: {post_url}")
    raw = wp.get_post(alvo["id"])["content"]["raw"]
    sopa = BeautifulSoup(raw, "html.parser")
    tirados = 0
    for div in sopa.find_all("div"):
        if div.decomposed or div.attrs is None:  # ja saiu junto com o bloco de fora
            continue
        cls = " ".join(div.get("class") or [])
        if ("bap-lx" in cls or "bap-sv-" in cls) and not div.find_parent(lambda t: t.name == "div" and "bap-lx" in " ".join(t.get("class") or [])):
            div.decompose()
            tirados += 1
    for sc in sopa.find_all("script", attrs={"type": "application/ld+json"}):
        if '"ItemList"' in sc.get_text() and '"Review"' in sc.get_text():
            sc.decompose()
    limpo = str(sopa)
    item = {"keyword": alvo["title"]["rendered"], "intent": "transactional", "layout": None}
    try:  # pauta de guia de compra da Amazon: usa os dados da fila (palavra-chave e layout)
        import re as _re
        from .storage import read_json as _rj
        fold = lambda t: _re.sub(r"[^a-z0-9]+", "-", str(t).lower().translate(str.maketrans({"ä": "a", "ö": "o", "ü": "u", "ß": "ss"}))).strip("-")  # noqa: E731
        slug = post_url.rstrip("/").split("/")[-1]
        for x in _rj(blog.data_dir / "queue.json", []) + _rj(blog.data_dir / "history.json", []):
            if x.get("layout") and (fold(x.get("keyword")) == slug or x.get("slug") == slug or str(x.get("url", "")).rstrip("/") == post_url.rstrip("/")):
                item = {**item, "keyword": x["keyword"], "layout": x["layout"], "origem": x.get("origem")}
                break
    except Exception:  # noqa: BLE001
        pass
    if str(item.get("origem") or "").startswith("amazon"):  # guia de compra da Amazon: sem botoes de outras redes e sem caracteres de outro idioma
        sopa2 = BeautifulSoup(limpo, "html.parser")
        for a in sopa2.find_all("a", href=re.compile(r"hop\.clickbank\.net|digistore24\.com/redir|buygoods|getdentabiome")):
            if a.decomposed or a.attrs is None:
                continue
            nó = a.find_parent("div", class_=lambda c: bool(c) and any(x.startswith("bap-") for x in c.split()))
            if nó is not None:
                nó.decompose()
            else:
                (a.find_parent("p") or a).decompose()
        limpo = re.sub(r"[\u3400-\u9fff]+", "position", str(sopa2))
        limpo = limpo.replace("Erros comunes", "Errores comunes")
    prod = None
    if produto_id:  # produto do catalogo (ex.: OTTO/Awin): usa os dados do feed no modelo de loja
        from .storage import read_json as _rj2
        prod = next((x for x in _rj2(blog.data_dir / "produtos.json", []) if x.get("id") == produto_id), None)
    novo, modelo = aplicar(blog, item, prod, limpo)
    if not modelo:
        raise RuntimeError("Este site nao esta marcado como site de aluguel (Ajustes > Tipo deste site)")
    wp.update_post(alvo["id"], {"content": novo})
    try:
        wp.session.post(f"{blog.url}/wp-json/autopilot/v1/purge", timeout=60)
    except Exception:  # noqa: BLE001
        pass
    return f"{tirados} blocos antigos trocados pelo modelo '{modelo}'"


def remover_trechos(blog: Blog, alvo: str, trechos: list[str]) -> list[str]:
    """Tira de posts/paginas publicados o paragrafo, item de lista ou etiqueta que contem cada trecho.
    alvo = url do post ou 'todos' (todos os posts e paginas). Para etiquetas curtas (ex.: bairro), so tira se o texto for igual."""
    from bs4 import BeautifulSoup
    from .wordpress import WordPress
    wp = WordPress(blog)
    trechos = [" ".join(t.split()) for t in trechos if t.strip()]
    itens = []
    for tipo in ("posts", "pages"):
        pg = 1
        while True:
            r = wp.session.get(f"{blog.url}/wp-json/wp/v2/{tipo}", params={"per_page": 100, "page": pg, "context": "edit",
                                                                         "_fields": "id,link,content"}, timeout=60)
            if not r.ok or not r.json():
                break
            itens += [(tipo, p) for p in r.json()]
            if len(r.json()) < 100:
                break
            pg += 1
    if alvo != "todos":
        a = alvo.rstrip("/")
        itens = [(t, p) for t, p in itens if p["link"].rstrip("/") == a]
        if not itens:
            return [f"Nao achei {alvo}"]
    feitos = []
    for tipo, p in itens:
        raw = p["content"]["raw"]
        sopa = BeautifulSoup(raw, "html.parser")
        n = 0
        for tr in trechos:
            curto = len(tr) < 40
            for el in list(sopa.find_all(["span", "li", "p"])):
                if el.decomposed or el.attrs is None:
                    continue
                txt = " ".join(el.get_text(" ").split())
                if (curto and re.sub(r"^[^\w]+|[^\w]+$", "", txt) == tr) or (not curto and tr in txt and el.name in ("p", "li")):
                    el.decompose()
                    n += 1
        if n:
            novo = str(sopa)
            wp.session.post(f"{blog.url}/wp-json/wp/v2/{tipo}/{p['id']}", json={"content": novo}, timeout=90).raise_for_status()
            feitos.append(f"{p['link']}: {n} trecho(s) removido(s)")
    try:
        wp.session.post(f"{blog.url}/wp-json/autopilot/v1/purge", timeout=60)
    except Exception:  # noqa: BLE001
        pass
    return feitos or ["Nenhum trecho encontrado"]
