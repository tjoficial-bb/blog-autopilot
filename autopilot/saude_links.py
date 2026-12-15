"""Links quebrados (principalmente de afiliado) + auditoria de SEO de cada post + velocidade no celular.

- Testa todos os links dos posts publicados e os links dos produtos cadastrados.
- Afiliado: segue os redirecionamentos e olha a pagina final (oferta encerrada, produto inexistente, erro).
- Conserta sozinho o que e seguro:
    * link interno que redireciona -> troca pelo endereco final
    * link interno quebrado (404) -> tira o link e deixa o texto
    * link de afiliado quebrado -> troca pelo link atual do mesmo produto no catalogo, se esse estiver funcionando
  O resto aparece no painel, com campo para colar o link novo e trocar em todos os posts de uma vez.
- Auditoria por post (gratis): titulo, descricao, H1, imagens sem alt, links internos, schema, tamanho, tempo.
- Velocidade no celular (Google PageSpeed) da home e dos 2 posts com mais impressoes.

Saida: data/<blog>/links.json
"""
from __future__ import annotations

import html as _html
import os
import re
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from urllib.parse import urljoin, urlparse

import requests

from . import http
from .config import ROOT, Blog
from .storage import log, read_json, registrar, write_json
from .wordpress import WordPress

UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) "
                    "Chrome/131.0 Safari/537.36", "Accept-Language": "de,en;q=0.8,es;q=0.6"}

AFILIADO = ("hop.clickbank.net", "clickbank", "digistore24", "checkout-ds24", "ds24.", "buygoods", "maxweb",
            "awin1.com", "amzn.to", "amazon.", "shareasale", "impact.com", "partnerize", "/go/", "/recommends/",
            "/refer/", "/out/", "/link/", "hoplink", "nplink.net", "incorport.com", "bit.ly", "tinyurl.com", "rebrand.ly", "linktr.ee", "aff_id=", "affiliate", "?aff=", "&aff=")

# textos de pagina final que indicam oferta morta (so olhados em links de afiliado)
MORTO = ("product is no longer available", "this product is not available", "product not found", "offer has expired",
         "offer is no longer available", "no longer accepting", "vendor is not active", "account is inactive",
         "produkt ist nicht mehr", "produkt nicht gefunden", "produkt ist derzeit nicht", "angebot ist abgelaufen",
         "nicht mehr erhältlich", "el producto ya no está disponible", "producto no encontrado", "oferta expirada",
         "le produit n'est plus disponible", "produit introuvable", "page not found", "seite nicht gefunden",
         "página no encontrada", "page introuvable")
URL_ERRO = re.compile(r"/(error|errors|404|not[-_]?found|expired|inactive|unavailable)(/|\?|$|\.)", re.I)
BLOQUEIO = {401, 403, 405, 406, 429, 451, 503, 999}  # sites que barram robos: nao e certeza de quebrado


def _tipo(url: str, dominio: str) -> str:
    u = url.lower()
    if any(p in u for p in AFILIADO):
        return "afiliado"
    return "interno" if urlparse(url).netloc.replace("www.", "") == dominio else "externo"


def _links_do_html(content: str, base: str) -> list[tuple[str, str]]:
    out = []
    for m in re.finditer(r'<a\s[^>]*href=["\']([^"\']+)["\'][^>]*>(.*?)</a>', content, flags=re.S | re.I):
        href = _html.unescape(m.group(1)).strip()
        if not href or href.startswith(("#", "mailto:", "tel:", "javascript:", "data:")):
            continue
        texto = re.sub(r"<[^>]+>", "", m.group(2)).strip()[:80]
        out.append((urljoin(base, href), texto))
    return out


_SEM: dict = {}
_SEM_LOCK = threading.Lock()


def _sem(url: str) -> threading.Semaphore:
    """No maximo 2 acessos ao mesmo site ao mesmo tempo (Digistore e cia. barram rajadas com erro 429)."""
    h = urlparse(url).netloc
    with _SEM_LOCK:
        return _SEM.setdefault(h, threading.Semaphore(2 if any(a in h for a in ("ds24", "digistore", "clickbank")) else 4))


_CACHE_AF = ROOT / "data" / "links_afiliado_cache.json"
_CACHE_LOCK = threading.Lock()
_CACHE_DIAS = 14


def checar(url: str, tipo: str, dominio: str) -> dict:
    """Links de afiliado sao abertos no maximo 1 vez a cada 14 dias por oferta (sem a parte ?t=...):
    cada abertura vira 'clique' no painel da rede (NutriProfits mostrou dezenas de cliques falsos nossos)."""
    if tipo == "afiliado":
        base = url.split("?")[0].split("#")[0]
        agora = time.time()
        with _CACHE_LOCK:
            cache = read_json(_CACHE_AF, {})
            c = cache.get(base)
            if c and agora - c.get("ts", 0) < _CACHE_DIAS * 86400:
                return dict(c["res"])
        with _sem(url):
            res = _checar(base, tipo, dominio)
        if res.get("problema") != "site fora do ar":
            with _CACHE_LOCK:
                cache = read_json(_CACHE_AF, {})
                cache[base] = {"ts": agora, "res": res}
                write_json(_CACHE_AF, cache)
        return res
    with _sem(url):
        return _checar(url, tipo, dominio)


def _checar(url: str, tipo: str, dominio: str) -> dict:
    """Abre o link como um navegador e diz se esta ok, quebrado, redirecionando ou bloqueando robos."""
    res = {"status": None, "final": url, "problema": None, "redireciona": False}
    for tentativa in range(4):
        try:
            r = http.get(url, headers=UA, total=25, max_bytes=250_000)
            if r.status_code == 429 and tentativa < 3:  # limite de acessos: espera e tenta de novo
                time.sleep(8 * (tentativa + 1))
                continue
            corpo = r.text.lower() if (tipo == "afiliado" or r.status_code >= 400) else ""
            res["status"], res["final"] = r.status_code, r.url
            res["redireciona"] = r.url.rstrip("/") != url.rstrip("/")
            if r.status_code in (404, 410) or (r.status_code >= 500 and r.status_code not in BLOQUEIO):
                res["problema"] = f"erro {r.status_code}"
            elif r.status_code in BLOQUEIO:
                # 401/403/429: o site barra robos; nao da para afirmar que o link morreu
                res["problema"] = "bloqueia robos"
            elif r.status_code >= 400:
                res["problema"] = f"erro {r.status_code}"
            elif tipo == "afiliado":
                if URL_ERRO.search(urlparse(r.url).path + "?" + urlparse(r.url).query):
                    res["problema"] = "oferta encerrada (página de erro)"
                else:
                    visivel = re.sub(r"<script.*?</script>|<style.*?</style>", " ", corpo, flags=re.S)
                    hit = next((t for t in MORTO if t in visivel), None)
                    if hit:
                        res["problema"] = f"oferta encerrada (\"{hit}\")"
            elif tipo == "interno" and res["redireciona"] and urlparse(r.url).netloc.replace("www.", "") == dominio:
                res["problema"] = "redireciona"
            return res
        except requests.RequestException as e:
            res["problema"] = "site fora do ar" if tentativa >= 1 else None
            res["erro"] = type(e).__name__
            if tentativa >= 1:
                return res
            time.sleep(3)
    return res


def _pid(url: str) -> str | None:
    """Identifica o produto pelo link: Digistore (/redir/<id>/ ou /product/<id>), ClickBank (vendor)."""
    u = url.lower()
    m = re.search(r"(?:/redir/|/product/|/p/|product_id=)(\d{4,})", u)
    if m:
        return "ds:" + m.group(1)
    m = re.search(r"[?&]vendor=([a-z0-9]+)", u) or re.search(r"https?://(?:[a-z0-9]+\.)?([a-z0-9]+)\.hop\.clickbank\.net", u)
    return "cb:" + m.group(1) if m else None


def _auditar(p: dict, dominio: str) -> dict:
    """Checagem de SEO da pagina publicada (o que o Google ve)."""
    url = p["link"]
    probs = []
    try:
        t0 = time.time()
        r = http.get(url, headers=UA, total=40, max_bytes=3_000_000)
        seg = round(time.time() - t0, 1)
        h = r.text
    except requests.RequestException as e:
        return {"url": url, "titulo": _html.unescape(p["title"]["rendered"]), "problemas": [["alta", f"página não abriu ({type(e).__name__})"]], "nota": 0}
    low = h.lower()
    tit = re.search(r"<title[^>]*>(.*?)</title>", h, re.S | re.I)
    tit = _html.unescape(tit.group(1).strip()) if tit else ""
    desc = re.search(r'<meta[^>]+name=["\']description["\'][^>]*content=["\']([^"\']*)', h, re.I) or \
        re.search(r'<meta[^>]+content=["\']([^"\']*)["\'][^>]*name=["\']description', h, re.I)
    desc = _html.unescape(desc.group(1)) if desc else ""
    corpo = p["content"]["rendered"]
    palavras = len(re.sub(r"<[^>]+>", " ", corpo).split())
    h1 = len(re.findall(r"<h1[\s>]", low))
    imgs = re.findall(r"<img\s[^>]*>", corpo, re.I)
    sem_alt = sum(1 for i in imgs if not re.search(r'alt=["\'][^"\']+', i, re.I))
    internos = sum(1 for u, _ in _links_do_html(corpo, url) if urlparse(u).netloc.replace("www.", "") == dominio)
    if r.status_code != 200:
        probs.append(["alta", f"página responde {r.status_code}"])
    if re.search(r'<meta[^>]+name=["\']robots["\'][^>]+noindex', low):
        probs.append(["alta", "página marcada como noindex (o Google não indexa)"])
    if not tit:
        probs.append(["alta", "sem título (title)"])
    elif len(tit) > 65:
        probs.append(["baixa", f"título com {len(tit)} caracteres (o Google corta depois de ~60)"])
    elif len(tit) < 30:
        probs.append(["media", f"título curto ({len(tit)} caracteres): use a palavra principal + um benefício"])
    if not desc:
        probs.append(["media", "sem meta descrição: o Google inventa uma e o CTR cai"])
    elif len(desc) > 165:
        probs.append(["baixa", f"descrição com {len(desc)} caracteres (ideal 120-155)"])
    if h1 == 0:
        probs.append(["media", "sem H1 na página"])
    elif h1 > 1:
        probs.append(["baixa", f"{h1} títulos H1 na página (o ideal é 1)"])
    if palavras < 800:
        probs.append(["media", f"texto curto ({palavras} palavras): conteúdo raso indexa pior"])
    if sem_alt:
        probs.append(["baixa", f"{sem_alt} imagem(ns) sem texto alternativo (alt)"])
    if internos < 2:
        probs.append(["media", f"só {internos} link(s) interno(s): ligue a outros posts do blog"])
    if "application/ld+json" not in low:
        probs.append(["baixa", "sem dados estruturados (schema)"])
    if seg > 3:
        probs.append(["media", f"página demorou {seg}s para responder"])
    kb = round(len(r.content) / 1024)
    if kb > 600:
        probs.append(["baixa", f"HTML pesado ({kb} KB)"])
    peso = {"alta": 25, "media": 10, "baixa": 4}
    nota = max(0, 100 - sum(peso[s] for s, _ in probs))
    return {"url": url, "titulo": _html.unescape(p["title"]["rendered"]), "palavras": palavras, "tempo": seg, "kb": kb,
            "title": tit, "descricao": desc, "links_internos": internos, "imagens_sem_alt": sem_alt,
            "problemas": probs, "nota": nota}


def velocidade(url: str) -> dict:
    """Google PageSpeed Insights (celular). Gratis; com PAGESPEED_API_KEY tem mais cota."""
    params = {"url": url, "strategy": "mobile", "category": "performance"}
    from .config import _segredo
    chave = os.getenv("PAGESPEED_API_KEY", "").strip() or _segredo("PAGESPEED_API_KEY")
    if chave:
        params["key"] = chave
    try:
        r = requests.get("https://www.googleapis.com/pagespeedonline/v5/runPagespeed", params=params, timeout=120)
        if r.status_code == 429:
            return {"url": url, "erro": "limite gratuito do Google PageSpeed atingido; cadastre a chave PAGESPEED_API_KEY"}
        if not r.ok:
            return {"url": url, "erro": f"PageSpeed {r.status_code}"}
        lh = r.json().get("lighthouseResult") or {}
        a = lh.get("audits") or {}
        val = lambda k: (a.get(k) or {}).get("displayValue")  # noqa: E731
        return {"url": url, "nota": round(((lh.get("categories") or {}).get("performance") or {}).get("score", 0) * 100),
                "lcp": val("largest-contentful-paint"), "cls": val("cumulative-layout-shift"),
                "tbt": val("total-blocking-time"), "fcp": val("first-contentful-paint"),
                "dicas": [(a.get(k) or {}).get("title") for k, v in a.items()
                          if (v or {}).get("details", {}).get("type") == "opportunity" and (v.get("score") or 1) < 0.9][:5],
                "auditorias": {k: {"titulo": v.get("title"), "valor": v.get("displayValue"), "nota": v.get("score"),
                                   "itens": [str(i.get("url") or i.get("node", {}).get("snippet") or "")[:160]
                                             for i in ((v.get("details") or {}).get("items") or [])[:4]]}
                               for k, v in a.items() if isinstance(v, dict) and v.get("score") is not None and v.get("score") < 0.9
                               and v.get("scoreDisplayMode") in ("numeric", "binary", "metricSavings")}}
    except Exception as e:  # noqa: BLE001
        return {"url": url, "erro": str(e)[:120]}


def _desfazer_link(raw: str, url: str) -> str:
    """Tira o link e deixa o texto."""
    pat = re.compile(r'<a\s[^>]*href=["\']' + re.escape(url) + r'/?["\'][^>]*>(.*?)</a>', re.S | re.I)
    return pat.sub(r"\1", raw)


def _trocar(raw: str, de: str, para: str) -> str:
    variantes = {de, de.rstrip("/"), de.replace("&", "&amp;")}
    for v in variantes:
        raw = re.sub(r'(href=["\'])' + re.escape(v) + r'/?(["\'])', lambda m: m.group(1) + para + m.group(2), raw)
    return raw


def _pref_parecido(blog: Blog) -> bool:
    from .pipeline import preferencias
    return preferencias(blog).get("trocar_afiliado_parecido") is not False


def _substituto_fonte(blog: Blog, url: str, texto: str, dominio: str) -> str | None:
    """Fonte que saiu do ar: procura na web a pagina nova (mesmo conteudo) ou outra fonte confiavel do mesmo assunto."""
    from . import llm
    try:
        llm.checar_orcamento()
        resp = llm.client().messages.create(
            model=blog.model, max_tokens=1500,
            tools=[{"type": blog.get("web_search_tool", "web_search_20250305"), "name": "web_search", "max_uses": 3}],
            messages=[{"role": "user", "content": (
                f"Este link de fonte num artigo nao funciona mais: {url}\nTexto do link: \"{texto}\"\n"
                "Ache o endereco NOVO da mesma pagina (se o site mudou) ou, se nao existir mais, a melhor pagina equivalente "
                "de uma fonte confiavel (governo, universidade, revista cientifica, organizacao de saude ou orgao oficial) sobre "
                "exatamente o mesmo assunto, no mesmo idioma se possivel. Responda SO com a URL completa na ultima linha, "
                "ou NENHUMA se nao achar.")}])
        llm.record(resp, blog.model, "links-fonte")
        txt = "\n".join(b.text for b in resp.content if getattr(b, "type", "") == "text").strip()
        m = re.findall(r"https?://[^\s<>\"')\]]+", txt.splitlines()[-1] if txt else "")
        if not m:
            return None
        novo = m[-1].rstrip(".,;")
        if novo.rstrip("/") == url.rstrip("/"):
            return None
        r = checar(novo, "externo", dominio)
        return novo if not r.get("problema") or r["problema"] == "bloqueia robos" else None
    except Exception as e:  # noqa: BLE001
        log(blog.data_dir, f"links: substituto de {url}: {e}")
        return None


def _produto_parecido(blog: Blog, texto: str, posts_titulos: list[str], produtos: list[dict], cat: dict) -> dict | None:
    """Oferta de afiliado encerrada sem link novo: escolhe outro produto do blog que combine com o post (ou nenhum)."""
    from . import llm
    ok = [p for p in produtos if p.get("hoplink") and cat.get(_pid(p["hoplink"]) or "-", {}).get("ok", True)]
    if not ok:
        return None
    try:
        r = llm.structured(
            f"Um link de afiliado parou de funcionar (oferta encerrada). Texto do link: \"{texto}\". Posts onde aparece: {posts_titulos[:5]}.\n"
            f"Produtos que ainda funcionam: {[{'i': i, 'nome': p.get('name'), 'temas': p.get('topics', [])[:4]} for i, p in enumerate(ok)]}\n"
            "Escolha o produto que resolve o MESMO problema do leitor. Se nenhum combinar de verdade, devolva -1.",
            {"type": "object", "properties": {"i": {"type": "integer"}}, "required": ["i"]}, model=blog.model, max_tokens=300, tag="links-produto")
        i = r.get("i", -1)
        return ok[i] if 0 <= i < len(ok) else None
    except Exception as e:  # noqa: BLE001
        log(blog.data_dir, f"links: produto parecido: {e}")
        return None


def run(blog: Blog, consertar: bool = True, auditoria: bool = True) -> dict:
    wp = WordPress(blog)
    dominio = urlparse(blog.url).netloc.replace("www.", "")
    posts = wp.all_posts()
    onde: dict[str, list] = {}
    textos: dict[str, str] = {}
    for p in posts:
        for u, t in _links_do_html(p["content"]["rendered"], p["link"]):
            if "/wp-content/" in u or "/wp-json/" in u:
                continue
            ls = onde.setdefault(u, [])
            if not any(x["id"] == p["id"] for x in ls):
                ls.append({"id": p["id"], "titulo": _html.unescape(p["title"]["rendered"]), "url": p["link"]})
            textos.setdefault(u, t)
    produtos = read_json(blog.data_dir / "produtos.json", [])
    for pr in produtos:
        if pr.get("hoplink"):
            onde.setdefault(pr["hoplink"], [])
    tipos = {u: _tipo(u, dominio) for u in onde}
    # links internos que levam a outro dominio (Pretty Links /go/) contam como afiliado
    with ThreadPoolExecutor(12) as ex:
        res = dict(zip(onde, ex.map(lambda u: checar(u, tipos[u], dominio), onde)))
    for u, r in res.items():
        if tipos[u] == "interno" and urlparse(r["final"]).netloc.replace("www.", "") not in ("", dominio):
            tipos[u] = "afiliado"
            if not r.get("problema") or r["problema"] == "redireciona":
                r.update(checar(u, "afiliado", dominio))
    # catalogo: link atual de cada produto e se ele funciona
    cat = {}
    for pr in produtos:
        h = pr.get("hoplink")
        if h and _pid(h):
            cat[_pid(h)] = {"id": pr.get("id"), "nome": pr.get("name"), "link": h, "ok": not res.get(h, {}).get("problema")}
    links, corrigir = [], {}
    n_busca = [0]
    for u, r in res.items():
        item = {"url": u, "tipo": tipos[u], "texto": textos.get(u, ""), "status": r["status"], "final": r["final"],
                "problema": r.get("problema"), "posts": onde[u], "no_catalogo": any(pr.get("hoplink") == u for pr in produtos)}
        if r.get("problema") and onde[u]:
            if tipos[u] == "interno" and r["problema"] == "redireciona" and r["status"] == 200:
                corrigir[u] = ("trocar", r["final"])
                item["conserto"] = f"trocado por {r['final']}"
            elif tipos[u] == "interno" and r["problema"].startswith("erro 4"):
                corrigir[u] = ("tirar", None)
                item["conserto"] = "link tirado (o texto ficou)"
            elif tipos[u] == "externo" and r["problema"] == "redireciona" and r["status"] == 200 and r["final"].startswith("http"):
                corrigir[u] = ("trocar", r["final"])  # fonte que mudou de endereco: aponta direto para o novo
                item["conserto"] = f"trocado pelo endereço novo: {r['final']}"
            elif tipos[u] == "externo" and r["problema"] in ("erro 404", "erro 410", "site fora do ar"):
                sub = _substituto_fonte(blog, u, textos.get(u, ""), dominio) if consertar and n_busca[0] < 15 else None
                n_busca[0] += 1
                if sub:
                    corrigir[u] = ("trocar", sub)
                    item["conserto"] = f"fonte trocada por {sub}"
                else:
                    corrigir[u] = ("tirar", None)  # fonte que nao existe mais: link morto pesa contra o post
                    item["conserto"] = "link tirado (a página não existe mais; o texto ficou)"
            elif tipos[u] == "afiliado" and r["problema"] != "bloqueia robos":
                novo = cat.get(_pid(u) or "-")
                if novo and novo["ok"] and novo["link"].rstrip("/") != u.rstrip("/"):
                    corrigir[u] = ("trocar", novo["link"])
                    item["conserto"] = f"trocado pelo link atual de {novo['nome']}"
                else:
                    par = _produto_parecido(blog, textos.get(u, ""), [x.get("titulo", "") for x in onde[u]], produtos, cat) \
                        if consertar and _pref_parecido(blog) else None
                    if par:
                        corrigir[u] = ("trocar", par["hoplink"])
                        item["conserto"] = f"oferta encerrada: trocado pelo produto parecido {par.get('name')}"
                    else:
                        item["conserto"] = None  # precisa do link novo (painel)
        links.append(item)
    feitos = []
    if consertar and corrigir:
        por_post: dict[int, list] = {}
        for u, acao in corrigir.items():
            for p in onde[u]:
                por_post.setdefault(p["id"], []).append((u, acao))
        for pid, acoes in por_post.items():
            try:
                raw = wp.get_post(pid)["content"]["raw"]
                novo = raw
                for u, (tipo, para) in acoes:
                    novo = _trocar(novo, u, para) if tipo == "trocar" else _desfazer_link(novo, u)
                if novo != raw:
                    wp.update_post(pid, {"content": novo})
                    feitos += [f"post {pid}: {u} -> {para or 'link tirado'}" for u, (_, para) in acoes]
            except Exception as e:  # noqa: BLE001
                log(blog.data_dir, f"links: nao consegui consertar o post {pid}: {e}")
                for it in links:
                    if it["url"] in dict(acoes):
                        it["conserto"] = None
        if feitos:
            try:
                wp.session.post(f"{blog.url}/wp-json/autopilot/v1/purge", timeout=60)
            except Exception:  # noqa: BLE001
                pass
            registrar(blog.data_dir, "links consertados", f"{len(feitos)} links quebrados ou redirecionando consertados",
                      blog.url, feitos)
    for it in links:
        it["corrigido"] = bool(it.get("conserto")) and it["url"] in corrigir and consertar
    out = {"atualizado": datetime.now().isoformat(timespec="seconds"), "posts": len(posts)}
    ruins = [l for l in links if l["problema"] and l["problema"] not in ("bloqueia robos",)]
    out["resumo"] = {"links": len(links), "afiliados": sum(1 for l in links if l["tipo"] == "afiliado"),
                     "quebrados": len(ruins), "afiliados_quebrados": sum(1 for l in ruins if l["tipo"] == "afiliado"),
                     "consertados": sum(1 for l in links if l.get("corrigido")),
                     "precisam_de_voce": sum(1 for l in ruins if not l.get("corrigido"))}
    ordem = {"afiliado": 0, "interno": 1, "externo": 2}
    out["links"] = sorted(links, key=lambda l: (not l["problema"], l["problema"] == "bloqueia robos", ordem[l["tipo"]]))
    if auditoria:
        with ThreadPoolExecutor(6) as ex:
            out["auditoria"] = sorted(ex.map(lambda p: _auditar(p, dominio), posts), key=lambda a: a["nota"])
        seo = read_json(blog.data_dir / "seo.json", {})
        top = [p["page"] for p in sorted(seo.get("paginas") or [], key=lambda p: -(p.get("impressoes") or 0))
               if p.get("page", "").rstrip("/") != blog.url.rstrip("/")][:2]
        if len(top) < 2:
            top += [p["link"] for p in posts[: 2 - len(top)]]
        out["velocidade"] = []
        for u in [blog.url + "/"] + top:
            out["velocidade"].append(velocidade(u))
            time.sleep(2)
    write_json(blog.data_dir / "links.json", out)
    return out


def trocar_link(blog: Blog, de: str, para: str) -> list[str]:
    """Troca um link (ex.: hoplink que parou de funcionar) em todos os posts e no catalogo de produtos."""
    de, para = de.strip(), para.strip()
    if not de or (para and not para.startswith("http")):
        raise ValueError("link novo invalido")
    wp = WordPress(blog)
    feitos = []
    for p in wp.all_posts():
        if de.rstrip("/") not in p["content"]["rendered"].replace("&amp;", "&") and de.rstrip("/") not in p["content"]["rendered"]:
            continue
        raw = wp.get_post(p["id"])["content"]["raw"]
        if para:
            novo = _trocar(raw, de, para).replace(de, para)
        else:  # sem link novo: tira o link e deixa o texto
            novo = _desfazer_link(_desfazer_link(raw, de), de.replace("&", "&amp;"))
        if novo != raw:
            wp.update_post(p["id"], {"content": novo})
            feitos.append(f"{_html.unescape(p['title']['rendered'])}: link {'trocado' if para else 'tirado'}")
    produtos = read_json(blog.data_dir / "produtos.json", [])
    mudou = False
    for pr in produtos:
        if str(pr.get("hoplink", "")).rstrip("/") == de.rstrip("/"):
            pr["hoplink"] = para
            mudou = True
            feitos.append(f"catalogo: {pr.get('name')} agora usa o link novo")
    if mudou:
        write_json(blog.data_dir / "produtos.json", produtos)
    try:
        wp.session.post(f"{blog.url}/wp-json/autopilot/v1/purge", timeout=60)
    except Exception:  # noqa: BLE001
        pass
    # marca como resolvido no relatorio
    rel = read_json(blog.data_dir / "links.json", {})
    for l in rel.get("links") or []:
        if l["url"].rstrip("/") == de.rstrip("/"):
            l["corrigido"], l["conserto"] = True, (f"trocado por {para}" if para else "link tirado (o texto ficou)")
    if rel:
        write_json(blog.data_dir / "links.json", rel)
    registrar(blog.data_dir, "link trocado" if para else "link tirado", f"{de} -> {para or 'sem link'}", blog.url, feitos or ["nenhum post usava esse link"])
    return feitos or ["nenhum post usava esse link"]


def adicionar_link(blog: Blog, post_id: int, url: str, texto: str, nota: str = "") -> list[str]:
    """Poe uma linha com link de afiliado no fim do post (rel sponsored, nova aba)."""
    wp = WordPress(blog)
    raw = wp.get_post(post_id)["content"]["raw"]
    if url in raw:
        return [f"post {post_id}: ja tem o link"]
    bloco = (f'\n<!-- wp:paragraph -->\n<p>{_html.escape(nota)} <a href="{url}" target="_blank" rel="sponsored nofollow noopener">'
             f'{_html.escape(texto)}</a></p>\n<!-- /wp:paragraph -->\n')
    wp.update_post(post_id, {"content": raw.rstrip() + bloco})
    try:
        wp.session.post(f"{blog.url}/wp-json/autopilot/v1/purge", timeout=60)
    except Exception:  # noqa: BLE001
        pass
    return [f"post {post_id}: link adicionado"]
