"""Reparos por artigo, manuais (botoes do painel) e automaticos:
  cta|<url>|<id do produto ou auto>   liga um produto ao artigo e poe os CTAs (meio, caixa e final)
  meta|<url>                          titulo SEO (ate 60) e meta descricao (ate 155) novos, so o que aparece no Google
  reparos                             automatico: ate N artigos sem produto/CTA e N sem titulo/meta por rodada
Produto 'auto': escolhe no catalogo do blog (assunto + checagem de encaixe); se nada serve, procura nas ofertas ja
coletadas (ClickBank do blog) e, se achar uma que serve e tiver link, acrescenta ao catalogo; senao sugere ofertas."""
from __future__ import annotations

import html as _h
import json
import re
from pathlib import Path
from datetime import date, datetime

from . import cta, llm
from .config import Blog
from .produtos_em_artigos import AFF, LANG, _antes_do_h2, _envolve
from .storage import read_json, registrar, write_json
from .wordpress import WordPress

FIT = {"type": "object", "properties": {"fit": {"type": "boolean"}, "reason": {"type": "string"}}, "required": ["fit", "reason"]}


def _post(wp: WordPress, blog: Blog, url: str) -> dict | None:
    mid = re.search(r"[?&]p=(\d+)", url)
    if mid:
        return wp.get_post(int(mid.group(1)))
    a = url.rstrip("/")
    for p in wp.all_posts():
        if p["link"].rstrip("/") == a:
            return wp.get_post(p["id"])
    return None


def _catalogo(blog: Blog):
    extra = {p["id"]: p for p in read_json(blog.data_dir / "produtos.json", [])}
    return [p for p in blog.products if p.hoplink and not extra.get(p.id, {}).get("precisa_aprovacao")]


def _fit(titulo: str, pr) -> bool:
    try:
        v = llm.structured(
            f"Article title: '{titulo}'. Candidate product to recommend at the end: '{pr.name}' ({'; '.join(pr.selling_points[:3])}; topics: {', '.join(pr.topics[:6])}). "
            "Answer fit=true ONLY if a reader of this article would naturally want this exact product, the article's subject is the same health need, "
            "the article is not itself a review of a different named product, and the article is not about pets or animals unless the product is for pets. "
            "If unsure, fit=false.", FIT, max_tokens=300, tag="cta-fit")
        return bool(v.get("fit"))
    except Exception:  # noqa: BLE001
        return False


def _auto(blog: Blog, titulo: str, texto: str):
    low = (titulo + " " + texto).lower()
    ranque = sorted(((sum(low.count(t.lower()) for t in pr.topics), pr) for pr in _catalogo(blog)), key=lambda x: -x[0])
    for sc, pr in ranque[:3]:
        if sc < 3:
            break
        if _fit(titulo, pr):
            return pr
    return None


def _externo(blog: Blog, titulo: str) -> tuple[object | None, list[str]]:
    """Procura nas ofertas ja coletadas. Devolve (produto novo ja no catalogo | None, sugestoes)."""
    sug: list[str] = []
    try:
        vend = read_json(blog.data_dir / "clickbank_vendedores.json", {})
        nick = (read_json(blog.data_dir / "preferencias.json", {}) or {}).get("clickbank_nickname") or "mourabh"
    except Exception:  # noqa: BLE001
        vend, nick = {}, "mourabh"
    nomes = list(vend)
    if nomes:
        try:
            r = llm.structured(f"Article title: '{titulo}'. Offers: {nomes}. Pick the single offer a reader of this article would naturally want, or empty string if none truly fits (same health need, not a pet product for a human article).",
                               {"type": "object", "properties": {"oferta": {"type": "string"}}, "required": ["oferta"]}, max_tokens=200, tag="cta-externo")
            o = (r.get("oferta") or "").strip()
            if o in vend:
                pid = "cb-" + vend[o]
                arq = blog.data_dir / "produtos.json"
                prods = read_json(arq, [])
                if not any(p.get("id") == pid for p in prods):
                    prods.append({"id": pid, "name": o, "network": "clickbank", "hoplink": f"http://{nick}.{vend[o]}.hop.clickbank.net", "tracking_param": "tid",
                                  "topics": [w for w in re.split(r"\W+", titulo.lower()) if len(w) > 4][:6], "selling_points": [f"ClickBank offer: {o}"], "guarantee": "", "offer": "",
                                  "nicho": "", "risco": "Use wellness language only; no cure claims (FTC); disclose affiliate link", "precisa_aprovacao": False,
                                  "link_verificado": False, "metrics": {"auto": True}, "selecionado_em": date.today().isoformat()})
                    write_json(arq, prods)
                from .config import load_blogs  # noqa: PLC0415
                novo = next((p for p in load_blogs()[blog.key].products if p.id == pid), None)
                if novo:
                    return novo, []
        except Exception as e:  # noqa: BLE001
            sug.append(f"(busca externa falhou: {str(e)[:80]})")
    for arq in ("buygoods", "digistore24", "drcash"):
        d = read_json(Path(f"data/ofertas/{arq}.json"), {})
        for o in (d.get("ofertas", []) if isinstance(d, dict) else [])[:40]:
            n = str(o.get("nome") or o.get("name") or "")
            if n and any(w in titulo.lower() for w in re.split(r"\W+", str(o.get("nicho", "")).lower()) if len(w) > 4):
                sug.append(f"{arq}: {n} ({o.get('nicho', '')}) - precisa do seu link de afiliado")
    return None, sug[:4]


def _inserir(blog: Blog, wp: WordPress, p: dict, prod) -> bool:
    lang = blog.language_code
    titulo = _h.unescape(re.sub(r"<[^>]+>", "", p["title"]["rendered"]))
    copy = llm.structured(
        f"Escreva os textos de CTA, em {LANG.get(lang, 'ingles')}, para o artigo '{titulo}', recomendando o produto '{prod.name}' "
        f"(pontos: {'; '.join(prod.selling_points[:4]) or 'veja a pagina oficial'}). Regras: linguagem de bem-estar, SEM prometer cura ou tratamento, "
        f"sem inventar numeros, precos, descontos ou estudos, sem urgencia falsa; tom honesto e util; botoes curtos.",
        cta.CTA_COPY_SCHEMA, max_tokens=1500, tag="cta-retro")
    raw = p["content"]["raw"]
    url = prod.link(p["slug"])
    ad = cta.LABELS.get(lang, cta.LABELS["en"])["ad"]
    novo = raw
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
        return False
    wp.update_post(p["id"], {"content": novo})
    return True


def ligar(blog: Blog, url: str, pid: str = "auto") -> list[str]:
    """Liga produto + CTA a UM artigo. pid = id do catalogo ou 'auto'."""
    if blog.key == "desentupebh":
        return ["site de aluguel: sem CTA de afiliado"]
    wp = WordPress(blog)
    p = _post(wp, blog, url)
    if not p:
        return [f"post nao encontrado: {url}"]
    raw = p["content"]["raw"]
    titulo = _h.unescape(re.sub(r"<[^>]+>", "", p["title"]["rendered"]))
    if "bap-cta" in raw and pid == "auto":
        return [f"{url}: ja tem CTA"]
    texto = re.sub(r"<[^>]+>", " ", raw)
    sug: list[str] = []
    if pid and pid != "auto":
        prod = next((x for x in blog.products if x.id == pid), None)
        if not prod:
            return [f"produto '{pid}' nao esta no catalogo de {blog.key}"]
    else:
        prod = _auto(blog, titulo, texto)
        if not prod:
            prod, sug = _externo(blog, titulo)
    if not prod:
        return [f"{url}: nenhum produto do catalogo combina com este artigo"] + [f"  sugestao: {s}" for s in sug] + \
               ["  (ligue um produto na mao pelo painel, ou peca para buscar novos produtos do tema)"]
    ok = _inserir(blog, wp, p, prod)
    hist = read_json(blog.data_dir / "history.json", [])
    for h in hist:
        if str(h.get("wp_id")) == str(p["id"]) or str(h.get("url", "")).rstrip("/") == p["link"].rstrip("/"):
            h["product"] = prod.id
    write_json(blog.data_dir / "history.json", hist)
    if ok:
        registrar(blog.data_dir, "CTA ligado ao artigo", titulo, p["link"], [f"produto: {prod.name}"])
    return [f"{p['link']} -> {prod.name} ({'CTAs inseridos' if ok else 'nada a inserir'})"]


def meta(blog: Blog, url: str) -> list[str]:
    from . import titulos
    return titulos.melhorar(blog, refazer=True, limite=1, so_url=url)


def automatico(blog: Blog, limite: int = 3) -> list[str]:
    """Rodada automatica: artigos sem CTA/produto e artigos sem titulo/meta proprios."""
    out: list[str] = []
    if blog.key != "desentupebh" and _catalogo(blog):
        wp = WordPress(blog)
        feitos = read_json(blog.data_dir / "reparos_auto.json", {"cta": {}, "meta": {}})
        n = 0
        for p in wp.all_posts():
            if n >= limite:
                break
            rend = (p.get("content") or {}).get("rendered", "")
            if AFF.search(rend) or "bap-cta" in rend or "bap-lx" in rend or "bap-amz" in rend or str(p["id"]) in feitos["cta"]:
                continue
            feitos["cta"][str(p["id"])] = datetime.now().isoformat(timespec="seconds")  # tenta uma vez por artigo
            n += 1
            try:
                out += ligar(blog, p["link"], "auto")
            except Exception as e:  # noqa: BLE001
                out.append(f"{p['link']}: erro {str(e)[:80]}")
        write_json(blog.data_dir / "reparos_auto.json", feitos)
    try:
        from . import titulos
        out += titulos.melhorar(blog, refazer=False, limite=limite * 4)  # so os que ainda nao tem titulo/meta feitos
    except Exception as e:  # noqa: BLE001
        out.append(f"titulos: {str(e)[:100]}")
    return out


BOTOES = ("bap-cta", "bap-lx-btn", "bap-amz", "bap-hr-go", "bap-btn", "bap-sticky")


def _tem_botao(rend: str) -> bool:
    return any(m in rend for m in BOTOES)


def _tem_cta(rend: str) -> bool:
    return bool(AFF.search(rend) or any(m in rend for m in ("bap-cta", "bap-lx", "bap-amz", "bap-pfoto", "bap-figure", "bap-hm")))


def sem_botao(blog: Blog) -> list[str]:
    """Artigos com link de afiliado mas SEM botao de CTA (so link solto no texto)."""
    if blog.key == "desentupebh" or not _catalogo(blog):
        return ["site sem afiliado"]
    wp = WordPress(blog)
    tot = 0
    sem = []
    for p in wp.all_posts():
        tot += 1
        rend = (p.get("content") or {}).get("rendered", "")
        if not _tem_botao(rend):
            titulo = _h.unescape(re.sub(r"<[^>]+>", "", p["title"]["rendered"]))
            sem.append(f"  - {titulo[:60]} | {p['link']} | tags: " + ",".join(sorted(set(re.findall(r'bap-[a-z]+(?:-[a-z]+)?', rend)))[:6]))
    return [f"{len(sem)} de {tot} artigos sem botao de CTA"] + sem[:60]


def sem_cta(blog: Blog, corrigir: bool = False, limite: int = 15) -> list[str]:
    """Auditoria: artigos publicados sem nenhum CTA/link de afiliado. Com corrigir, liga produto + CTA (ate `limite` por rodada)."""
    if blog.key == "desentupebh" or not _catalogo(blog):
        return ["site sem afiliado: nada a fazer"]
    wp = WordPress(blog)
    sem = []
    total = 0
    for p in wp.all_posts():
        total += 1
        rend = (p.get("content") or {}).get("rendered", "")
        if not _tem_cta(rend):
            sem.append(p)
    out = [f"{len(sem)} de {total} artigos sem CTA/link de afiliado"]
    feitos = 0
    sem_produto: list[str] = []
    for p in sem:
        titulo = _h.unescape(re.sub(r"<[^>]+>", "", p["title"]["rendered"]))
        if not corrigir:
            out.append(f"  - {titulo[:70]} | {p['link']}")
            continue
        if feitos >= limite:
            break
        try:
            r = ligar(blog, p["link"], "auto")
        except Exception as e:  # noqa: BLE001
            r = [f"{p['link']}: erro {str(e)[:80]}"]
        feitos += 1
        if any("nenhum produto" in x for x in r):
            sem_produto.append(f"{titulo[:60]} | {p['link']}")
        else:
            out += r
    if corrigir:
        out.append(f"processados {feitos}; sem produto no catalogo: {len(sem_produto)}")
        out += [f"  sem produto: {s}" for s in sem_produto[:30]]
        out.append(f"faltam {max(0, len(sem) - feitos)} para as proximas rodadas")
    return out


def corrigir_botao(blog: Blog, limite: int = 25) -> list[str]:
    """Liga produto + botoes de CTA nos artigos que so tem link solto (ou nada). Tenta uma vez por artigo."""
    if blog.key == "desentupebh" or not _catalogo(blog):
        return ["site sem afiliado"]
    wp = WordPress(blog)
    feitos = read_json(blog.data_dir / "reparos_auto.json", {"cta": {}, "meta": {}})
    tent = feitos.setdefault("botao", {})
    ok = sem_prod = erro = 0
    out: list[str] = []
    fila = [p for p in wp.all_posts() if not _tem_botao((p.get("content") or {}).get("rendered", "")) and str(p["id"]) not in tent]
    for p in fila[:limite]:
        tent[str(p["id"])] = datetime.now().isoformat(timespec="seconds")
        try:
            r = ligar(blog, p["link"], "auto")
        except Exception as e:  # noqa: BLE001
            erro += 1
            out.append(f"  erro {p['link']}: {str(e)[:80]}")
            continue
        if any("nenhum produto" in x for x in r):
            sem_prod += 1
        elif any("CTAs inseridos" in x for x in r):
            ok += 1
            out += r
    write_json(blog.data_dir / "reparos_auto.json", feitos)
    out.insert(0, f"botoes ligados: {ok}; sem produto que combine: {sem_prod}; erros: {erro}; faltam {max(0, len(fila) - limite)}")
    return out


def desfazer_botao(blog: Blog, urls: list[str]) -> list[str]:
    """Tira os blocos de CTA (bap-cta) inseridos pelo reparo automatico em artigos onde o produto nao combinou."""
    wp = WordPress(blog)
    out = []
    for u in urls:
        p = _post(wp, blog, u)
        if not p:
            out.append(f"post nao encontrado: {u}")
            continue
        raw = p["content"]["raw"]
        novo, n = _tirar_cta(raw)
        if n and novo != raw:
            wp.update_post(p["id"], {"content": novo})
            hist = read_json(blog.data_dir / "history.json", [])
            for h in hist:
                if str(h.get("wp_id")) == str(p["id"]):
                    h.pop("product", None)
            write_json(blog.data_dir / "history.json", hist)
        out.append(f"{u}: {n} blocos removidos")
    return out


def _tirar_cta(raw: str) -> tuple[str, int]:
    """Remove os <div class="bap-cta ..."> (com divs aninhados) e os comentarios wp:html que os envolvem."""
    n = 0
    while True:
        m = re.search(r'<div class="bap-cta[^"]*"', raw)
        if not m:
            break
        i, depth, pos = m.start(), 0, m.start()
        fim = None
        for tag in re.finditer(r"<div\b|</div>", raw[i:]):
            depth += 1 if tag.group(0) != "</div>" else -1
            if depth == 0:
                fim = i + tag.end()
                break
        if fim is None:
            break
        ini = i
        pre = re.search(r"(?:<!-- wp:html -->\s*)(?:<p style=\"font-size:12px;color:#78716c;margin:0\">[^<]*</p>)?$", raw[:ini])
        if pre:
            ini = pre.start()
        pos_ = re.match(r"\s*<!-- /wp:html -->\n?", raw[fim:])
        if pos_:
            fim += pos_.end()
        elif pre:
            ini = i
        raw = raw[:ini] + raw[fim:]
        n += 1
    return raw, n


_REV_RX = re.compile(r"(?i)(test|testbericht|review|bewertung|erfahrung|opini[oó]n|opiniones|rese[nñ]a|avis|vale a pena|an[aá]lise|avalia)")
_NOTA_RX = re.compile(r"(?:^|[\s(:])(\d(?:[.,]\d)?)\s*(?:/|von|out of|de|sur)\s*(5|10)\b", re.I)


def rico(blog: Blog) -> list[str]:
    """Auditoria de resultados enriquecidos: video, FAQ, passo a passo, review/estrelas por artigo publicado."""
    wp = WordPress(blog)
    tot = vid = faq = cta = rev = nota = 0
    sem_nota: list[str] = []
    sem_video: list[str] = []
    for p in wp.all_posts():
        tot += 1
        rend = (p.get("content") or {}).get("rendered", "")
        titulo = _h.unescape(re.sub(r"<[^>]+>", "", p["title"]["rendered"]))
        txt = re.sub(r"<[^>]+>", " ", rend)
        if "bap-video" in rend or "VideoObject" in rend:
            vid += 1
        else:
            sem_video.append(p["link"])
        if re.search(r"(?i)faq|h[aä]ufige fragen|preguntas frecuentes|perguntas frequentes|frequently asked|<details", rend):
            faq += 1
        if "bap-cta" in rend:
            cta += 1
            if _REV_RX.search(titulo):
                rev += 1
                if _NOTA_RX.search(txt):
                    nota += 1
                else:
                    sem_nota.append(f"  - {titulo[:60]} | {p['link']}")
    out = [f"{tot} artigos | com video {vid} ({tot - vid} sem) | com FAQ {faq} | com botao de produto {cta}",
           f"posts de teste/review com botao: {rev} | com nota X/5 no texto (elegiveis a estrelas): {nota} | sem nota: {rev - nota}"]
    return out + sem_nota[:25]
