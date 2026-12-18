"""Backlinks por LINK QUEBRADO (a abordagem que mais responde: o dono quer consertar a propria pagina).

1. Temas: artigos que o blog ja tem + ideias reais do Planejador de Palavras do Google (volume) -> consultas de busca.
2. Acha paginas de recursos/links uteis do nicho (Google via DataForSEO ou busca do Claude).
3. Abre cada pagina e testa todos os links externos: os que deram 404/410/dominio morto sao os "quebrados".
4. Se um artigo do blog serve MESMO de substituto, escreve o e-mail ("seu link X esta fora do ar; este artigo cobre o mesmo").
Entra em data/<blog>/backlinks.json como tipo `quebrado`, com e-mail direto. Quem envia e voce (o sistema nunca envia por conta propria aqui).
Acao: `links-quebrados [blog]`."""
from __future__ import annotations

import hashlib
import html as _html
import re
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from urllib.parse import urljoin, urlparse

import requests

from . import backlinks as B
from . import google_ads, llm
from .concorrencia import _gigante
from .config import Blog
from .mercados import PAISES
from .storage import log, read_json, registrar, write_json

SOCIAL = ("facebook.", "twitter.", "x.com", "instagram.", "linkedin.", "youtube.", "youtu.be", "pinterest.", "tiktok.", "whatsapp.",
          "google.", "goo.gl", "wa.me", "t.me", "amazon.", "paypal.", "apple.com", "play.google")
SCHEMA = {"type": "object", "properties": {"emails": {"type": "array", "items": {"type": "object", "properties": {
    "i": {"type": "integer"}, "serve": {"type": "boolean"}, "morto": {"type": "integer"}, "artigo": {"type": "integer"},
    "assunto": {"type": "string"}, "corpo": {"type": "string"}, "motivo": {"type": "string"}},
    "required": ["i", "serve", "morto", "artigo", "assunto", "corpo", "motivo"]}}}, "required": ["emails"]}


def _morto(url: str) -> bool:
    """404/410 ou dominio que nao responde. 403/429/5xx NAO contam (pode ser so bloqueio de robo)."""
    try:
        r = requests.head(url, headers=B.UA, timeout=8, allow_redirects=True)
        if r.status_code in (403, 405, 429, 501) or r.status_code >= 500 or r.status_code == 400:
            r = requests.get(url, headers=B.UA, timeout=8, allow_redirects=True, stream=True)
        return r.status_code in (404, 410)
    except requests.exceptions.ConnectionError as e:
        return "Name or service not known" in str(e) or "getaddrinfo" in str(e) or "NameResolution" in str(e)
    except requests.RequestException:
        return False


def _mortos_da_pagina(c: dict) -> dict:
    try:
        h = requests.get(c["url"], headers=B.UA, timeout=15).text
    except requests.RequestException:
        c["erro"] = "nao abriu"
        return c
    meu = urlparse(c["url"]).netloc
    achados: dict[str, str] = {}
    for m in re.finditer(r'<a\s[^>]*href=["\'](https?://[^"\']+)["\'][^>]*>(.*?)</a>', h, re.I | re.S):
        u = _html.unescape(m.group(1)).split("#")[0]
        d = urlparse(u).netloc.lower().replace("www.", "")
        if not d or d == meu.replace("www.", "") or any(s in d for s in SOCIAL):
            continue
        achados.setdefault(u, re.sub(r"\s+", " ", _html.unescape(re.sub(r"<[^>]+>", " ", m.group(2)))).strip()[:80])
    c["total_links"] = len(achados)
    urls = list(achados)[:45]
    with ThreadPoolExecutor(10) as ex:
        res = list(ex.map(_morto, urls))
    c["mortos"] = [{"url": u, "texto": achados[u] or u} for u, m in zip(urls, res) if m][:4]
    return c


def _consultas(blog: Blog) -> list[tuple[str, str]]:
    temas = B._temas(blog)[:5]
    lang = PAISES.get(blog.country, blog.language_code)
    try:   # Planejador de Palavras: o que as pessoas realmente buscam sobre esses temas
        ideias = google_ads.keyword_ideas(temas, blog.country, lang, limit=120)
        ideias = [i["keyword"] for i in sorted(ideias, key=lambda i: -i["volume"]) if i["volume"] >= 100][:8]
    except Exception as e:  # noqa: BLE001
        log(blog.data_dir, f"links-quebrados planejador: {str(e)[:80]}")
        ideias = []
    base = (temas[:3] + ideias[:5])[:7]
    padroes = [q for q, t in B.BUSCAS.get(blog.language_code, B.BUSCAS["en"]) if t == "recursos"][:2]
    return [(t, p) for t in base for p in padroes][:16]


def rodar(blog: Blog, maximo: int = 15) -> list[str]:
    if blog.get("tipo") == "local":
        return ["site local: nao se aplica"]
    meu = B._dom(blog.url)
    anterior = read_json(blog.data_dir / "backlinks.json", {})
    antigas = {o["id"]: o for o in anterior.get("oportunidades") or []}
    bloqueados = {o["dominio"] for o in antigas.values()}
    cands: dict[str, dict] = {}
    for tema, p in _consultas(blog):
        try:
            for it in B._serp(blog, f"{tema} {p}"):
                d = B._dom(it["url"])
                if d == meu or d in bloqueados or d in cands or _gigante(d) or d.endswith((".gov", ".edu")):
                    continue
                cands[d] = {**it, "dominio": d, "tipo": "quebrado", "tema": tema}
        except Exception as e:  # noqa: BLE001
            log(blog.data_dir, f"links-quebrados serp: {str(e)[:80]}")
    lista = list(cands.values())[:110]
    with ThreadPoolExecutor(8) as ex:
        lista = list(ex.map(_mortos_da_pagina, lista))
    com_mortos = [c for c in lista if c.get("mortos") and not c.get("erro")]
    with ThreadPoolExecutor(12) as ex:
        com_mortos = list(ex.map(lambda c: B._abrir(c, meu), com_mortos))
    com_mortos = [c for c in com_mortos if c.get("email") and not c.get("ja_linka") and not c.get("erro")][:maximo + 5]
    log_ = [f"{len(cands)} paginas de recursos, {len(lista)} abertas, {sum(1 for c in lista if c.get('mortos'))} com link morto, "
            f"{len(com_mortos)} com e-mail direto"]
    seo = read_json(blog.data_dir / "seo.json", {})
    posts = [{"url": p["url"], "titulo": _html.unescape(p.get("titulo") or "")} for p in seo.get("posts") or []][:120]
    novas: list[dict] = []
    if posts and com_mortos:
        nome = urlparse(blog.url).netloc.replace("www.", "")
        lp = "\n".join(f"{j}. {p['titulo']}" for j, p in enumerate(posts))
        for k in range(0, len(com_mortos), 6):
            lote = com_mortos[k:k + 6]
            desc = "\n\n".join(f"[{i}] {c['url']}\nTitulo: {c['titulo']}\nLinks fora do ar:\n" +
                               "\n".join(f"  ({m}) texto do link: {x['texto']} -> {x['url']}" for m, x in enumerate(c["mortos"]))
                               for i, c in enumerate(lote))
            try:
                r = llm.structured(
                    f"""Voce faz divulgacao do blog {blog.url} (idioma {blog.language_code}). Artigos do blog:
{lp}

Paginas que tem LINKS QUEBRADOS (confirmados 404/fora do ar):
{desc}

Para cada pagina escolha UM link quebrado (campo morto) e um artigo do blog (campo artigo) que realmente substitui o conteudo
que o link morto prometia (mesmo tema, util ao mesmo leitor). Se nenhum artigo substitui bem, serve=false.
Tambem serve=false para loja, concorrente direto, governo, forum, spam e portal grande.
E-mail (assunto e corpo, max 110 palavras, idioma {blog.language_code}): educado, pessoal, util para ELES: diga que, ao ler a
pagina, viu que o link '<texto do link>' esta fora do ar (cite o endereco), e que o artigo do blog cobre o mesmo assunto e poderia
substitui-lo; sem pressionar e sem prometer nada em troca. Assine "Redaktion {nome}" (ou equivalente no idioma). Nunca nome de pessoa.
motivo: 1 frase em portugues.""", SCHEMA, max_tokens=6000, tag="links-quebrados-email")
            except Exception as e:  # noqa: BLE001
                log(blog.data_dir, f"links-quebrados emails: {str(e)[:80]}")
                continue
            for e in r.get("emails", []):
                if not (0 <= e["i"] < len(lote)) or not e["serve"] or not (0 <= e["artigo"] < len(posts)):
                    continue
                c = lote[e["i"]]
                p = posts[e["artigo"]]
                if not c.get("mortos") or not (0 <= e["morto"] < len(c["mortos"])):
                    continue
                corpo = e["corpo"].replace("{url}", p["url"])
                if p["url"] not in corpo:
                    corpo = corpo.rstrip() + "\n\n" + p["url"]
                c.update({"serve": True, "artigo": p["url"], "artigo_titulo": p["titulo"], "assunto": e["assunto"], "corpo": corpo,
                          "motivo": e["motivo"], "link_morto": c["mortos"][e["morto"]], "id": hashlib.md5(c["url"].encode()).hexdigest()[:10],
                          "achado_em": date.today().isoformat(), "status": "novo"})
                novas.append(c)
    novas = novas[:maximo]
    if novas:
        out = dict(anterior) if anterior else {"atualizado": "", "oportunidades": []}
        out["oportunidades"] = novas + [o for o in out.get("oportunidades", []) if o["id"] not in {n["id"] for n in novas}]
        write_json(blog.data_dir / "backlinks.json", out)
        registrar(blog.data_dir, "backlinks", f"{len(novas)} paginas com link quebrado e e-mail pronto", blog.url,
                  [f"{o['dominio']}: {o['link_morto']['url'][:60]} -> {o['artigo_titulo']}" for o in novas[:10]])
    log_.append(f"[{blog.key}] {len(novas)} oportunidades de link quebrado com e-mail pronto")
    return log_
