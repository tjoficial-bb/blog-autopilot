"""Backlinks sem risco de punicao do Google.

Comprar links, redes de blogs e spam em comentarios violam as regras do Google e podem derrubar o site inteiro.
Por isso o sistema faz tudo o que e seguro de forma automatica e deixa so o "enviar" para voce:

1. Monitorar: quem ja linka para o blog (Bing Webmaster, gratis) e quanto isso cresce semana a semana.
2. Achar oportunidades reais no Google (DataForSEO, centavos): paginas de "links uteis", grupos de autoajuda,
   blogs que aceitam artigo de convidado, no idioma e no tema do blog.
3. Abrir cada pagina, ver se ja linka para o blog e achar o e-mail (contato/Impressum).
4. Escrever o e-mail de contato no idioma certo, sugerindo o artigo do blog que mais combina com a pagina.

Saida: data/<blog>/backlinks.json. O painel guarda o que voce ja enviou em data/<blog>/backlinks_status.json.
"""
from __future__ import annotations

import hashlib
import html as _html
import re
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime
from urllib.parse import urljoin, urlparse

import requests

from . import bing, dataforseo, http, llm
from .concorrencia import _gigante
from .config import Blog
from .storage import log, read_json, registrar, write_json

UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0 Safari/537.36"}

BUSCAS = {
    "de": [('"nützliche links"', "recursos"), ('"weiterführende links"', "recursos"), ("selbsthilfegruppe", "autoajuda"),
           ('"gastbeitrag"', "convidado"), ('"gastartikel"', "convidado")],
    "en": [('"useful resources"', "recursos"), ('"helpful links"', "recursos"), ("support group", "autoajuda"),
           ('"write for us"', "convidado"), ('"guest post"', "convidado")],
    "es": [('"enlaces de interés"', "recursos"), ('"recursos útiles"', "recursos"), ("grupo de apoyo", "autoajuda"),
           ('"escribe para nosotros"', "convidado"), ('"artículo invitado"', "convidado")],
    "pt": [('"links úteis"', "recursos"), ('"sites recomendados"', "recursos"), ('"parceiros"', "recursos"),
           ('"artigo convidado"', "convidado"), ('"escreva para nós"', "convidado")],
    "fr": [('"liens utiles"', "recursos"), ("groupe de soutien", "autoajuda"), ('"article invité"', "convidado")],
}
DIAG: dict = {}
EMAIL = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
CONTATO = re.compile(r'href=["\']([^"\']*(?:kontakt|impressum|contact|contacto|about|ueber-uns|uber-uns|aviso-legal)[^"\']*)["\']', re.I)
RUINS = ("example.", "sentry", "wixpress", "@2x", ".png", ".jpg", ".webp", "noreply", "no-reply", "datenschutz@", "privacy@",
         "company.com", "domain.com", "email.com", "yourname", "yourdomain", "name@", "user@", "test@", "jane@", "john@", "filler@", "godaddy")


def _dom(u: str) -> str:
    d = urlparse(u).netloc.lower()
    return d[4:] if d.startswith("www.") else d


# ---------------- 1) monitorar ----------------
def monitorar(blog: Blog) -> dict:
    if not bing.enabled():
        return {"erro": "Bing nao conectado"}
    site = bing.site_url(blog)
    lc = bing._get("GetLinkCounts", siteUrl=site, page=0) or {}
    paginas = sorted([{"url": l.get("Url"), "links": l.get("Count") or 0} for l in (lc.get("Links") or [])],
                     key=lambda x: -x["links"])
    links, doms = [], Counter()
    for p in paginas[:15]:
        try:
            det = bing._get("GetUrlLinks", siteUrl=site, link=p["url"], page=0) or {}
        except Exception as e:  # noqa: BLE001
            log(blog.data_dir, f"backlinks GetUrlLinks: {e}")
            continue
        for d in det.get("Details") or []:
            de = d.get("Url") or ""
            if _dom(de) and _dom(de) != _dom(blog.url):
                links.append({"de": de, "para": p["url"], "ancora": d.get("AnchorText") or ""})
                doms[_dom(de)] += 1
    return {"total": sum(p["links"] for p in paginas), "paginas": paginas[:30], "links": links[:200],
            "dominios": [{"dominio": d, "links": n} for d, n in doms.most_common(50)]}


# ---------------- 2) achar oportunidades ----------------
def _temas(blog: Blog) -> list[str]:
    # so temas que o blog JA tem artigo publicado (o e-mail precisa apontar para algo que existe)
    temas = []
    seo = read_json(blog.data_dir / "seo.json", {})
    kp = sorted((v for v in (seo.get("kw_principal") or {}).values() if v and v.get("kw")), key=lambda v: -(v.get("vol") or 0))
    for v in kp:
        if len(temas) >= 9:
            break
        if not any(set(v["kw"].split()) & set(t.split()) for t in temas):
            temas.append(v["kw"])
    return temas[:9]


def _url_real(it: dict) -> str | None:
    """O Google as vezes devolve links google.com/url?...: tira o endereco real do link ou do breadcrumb."""
    from urllib.parse import parse_qs, unquote
    url = it.get("url") or ""
    if "google." not in _dom(url):
        return url
    qs = parse_qs(urlparse(url).query)
    for k in ("url", "q", "u", "adurl", "dest"):
        for v in qs.get(k, []):
            v = unquote(v)
            if v.startswith("http") and "google." not in _dom(v):
                return v
    bc = (it.get("breadcrumb") or "").replace("\u203a", "›")
    partes = [x.strip() for x in bc.split("›") if x.strip()]
    if partes and partes[0].startswith("http"):
        base = partes[0].rstrip("/")
        caminho = [x for x in partes[1:] if " " not in x and "..." not in x and "…" not in x]
        return base + ("/" + "/".join(caminho) if caminho and len(caminho) == len(partes) - 1 else "/")
    return None


def _serp_claude(blog: Blog, q: str) -> list[dict]:
    """Sem DataForSEO: a busca na web do proprio Claude (API da Anthropic, ~US$ 0,01 por busca) devolve os enderecos."""
    llm.checar_orcamento()
    resp = llm.client().messages.create(
        model=blog.model, max_tokens=1500, thinking={"type": "disabled"},
        tools=[{"type": blog.get("web_search_tool", "web_search_20250305"), "name": "web_search", "max_uses": 1}],
        messages=[{"role": "user", "content": f"Pesquise exatamente isto no Google e liste so os sites que aparecem: {q}\n"
                                              f"Idioma e pais dos resultados: {blog.language_code} / {blog.country}. Responda 'ok'."}])
    llm.record(resp, blog.model, "backlinks-busca")
    out = []
    for b in resp.content:
        if getattr(b, "type", "") == "web_search_tool_result" and isinstance(getattr(b, "content", None), list):
            for it in b.content:
                u = getattr(it, "url", None)
                if u:
                    out.append({"url": u, "titulo": getattr(it, "title", "") or "", "trecho": ""})
    return out


def _serp(blog: Blog, q: str) -> list[dict]:
    from .concorrencia import _df_ok
    if not (dataforseo.enabled() and _df_ok()):
        return _serp_claude(blog, q)
    rows = dataforseo._post("serp/google/organic/live/regular", [{
        "keyword": q, "location_code": dataforseo.LOCATIONS.get(blog.country.upper(), 2840),
        "language_code": blog.language_code, "depth": 10}])
    out = []
    for it in (rows[0].get("items") or []) if rows else []:
        if it.get("type") == "organic" and it.get("url"):
            url = _url_real(it)
            if not url:
                continue
            out.append({"url": url, "titulo": it.get("title") or "", "trecho": it.get("description") or ""})
    return out


def _abrir(c: dict, meu: str) -> dict:
    """Abre a pagina: ja linka para o blog? tem e-mail? onde fica o contato?"""
    try:
        r = http.get(c["url"], headers=UA, total=20)
        h = r.text
    except requests.RequestException:
        c["erro"] = "nao abriu"
        return c
    low = h.lower()
    c["ja_linka"] = meu in low
    c["links_externos"] = len(set(re.findall(r'href=["\']https?://([^/"\']+)', low)))
    emails = [e for e in EMAIL.findall(_html.unescape(h)) if not any(x in e.lower() for x in RUINS)]
    contato = None
    if not emails:
        m = CONTATO.search(h)
        if m:
            contato = urljoin(c["url"], _html.unescape(m.group(1)))
            try:
                h2 = http.get(contato, headers=UA, total=15).text
                emails = [e for e in EMAIL.findall(_html.unescape(h2).replace("[at]", "@").replace("(at)", "@"))
                          if not any(x in e.lower() for x in RUINS)]
            except requests.RequestException:
                pass
    dom = c["dominio"].split(".")[-2] if "." in c["dominio"] else c["dominio"]
    emails.sort(key=lambda e: (dom not in e.lower(), len(e)))  # prefere e-mail do proprio dominio
    c["email"] = emails[0] if emails else None
    c["contato"] = contato
    return c


EMAIL_SCHEMA = {"type": "object", "properties": {"emails": {"type": "array", "items": {"type": "object", "properties": {
    "i": {"type": "integer"}, "serve": {"type": "boolean"}, "artigo": {"type": "integer"},
    "assunto": {"type": "string"}, "corpo": {"type": "string"}, "motivo": {"type": "string"}},
    "required": ["i", "serve", "artigo", "assunto", "corpo", "motivo"]}}}, "required": ["emails"]}


def _escrever(blog: Blog, cands: list[dict], posts: list[dict]) -> None:
    lista_posts = "\n".join(f"{j}. {p['titulo']}" for j, p in enumerate(posts))
    nome = urlparse(blog.url).netloc.replace("www.", "")
    for k in range(0, len(cands), 8):
        lote = cands[k:k + 8]
        desc = "\n\n".join(f"[{i}] {c['tipo']} | {c['url']}\nTitulo: {c['titulo']}\nTrecho: {c['trecho'][:300]}"
                           for i, c in enumerate(lote))
        try:
            r = llm.structured(
                f"""Voce cuida da divulgacao do blog de saude {blog.url} (idioma {blog.language_code}).
Artigos do blog:
{lista_posts}

Paginas encontradas no Google que podem linkar para o blog:
{desc}

Para cada pagina:
- serve: true so se for um site real e relevante (associacao, grupo de autoajuda, blog do tema, pagina de links uteis,
  blog que aceita artigo de convidado). false para lojas, concorrentes diretos, sites governamentais, foruns, spam.
- artigo: numero do artigo do blog que mais ajuda os leitores DESSA pagina. So guias informativos; nunca review/pagina
  de produto. Se nenhum artigo tem tema proximo ao da pagina, serve=false.
- Prefira sites pequenos e medios (blogs, associacoes, grupos de autoajuda, clinicas locais); serve=false para grandes
  portais, revistas, universidades e hospitais grandes (quase nunca respondem).
- assunto e corpo: e-mail curto (max 120 palavras) no idioma {blog.language_code}, educado, pessoal, citando a pagina deles,
  explicando em 1 frase por que o artigo ajuda os leitores deles, sem bajulacao, sem prometer nada em troca, sem pressa.
  Para 'convidado': ofereca escrever um artigo inedito sobre um tema do blog deles. Assine como "Redaktion {nome}" (ou
  equivalente no idioma: "Editorial {nome}", "Equipo editorial {nome}"). Nunca use nome de pessoa.
- motivo: em portugues, 1 frase.""", EMAIL_SCHEMA, max_tokens=8000, tag="backlinks-email")
        except Exception as e:  # noqa: BLE001
            log(blog.data_dir, f"backlinks e-mails: {e}")
            continue
        for e in r.get("emails", []):
            if 0 <= e["i"] < len(lote):
                c = lote[e["i"]]
                c["serve"] = e["serve"]
                if e["serve"] and 0 <= e["artigo"] < len(posts):
                    c.update({"artigo": posts[e["artigo"]]["url"], "artigo_titulo": posts[e["artigo"]]["titulo"],
                              "assunto": e["assunto"], "corpo": e["corpo"].replace("{url}", posts[e["artigo"]]["url"]),
                              "motivo": e["motivo"]})
                    if posts[e["artigo"]]["url"] not in c["corpo"]:
                        c["corpo"] = c["corpo"].rstrip() + "\n\n" + posts[e["artigo"]]["url"]


def oportunidades(blog: Blog, antigas: dict[str, dict], status: dict[str, str], max_novas: int = 25) -> list[dict]:
    meu = _dom(blog.url)
    bloqueados = {o["dominio"] for o in antigas.values()}  # cada site so uma vez
    conc = read_json(blog.data_dir / "concorrencia.json", {})
    bloqueados |= {c["dominio"] for c in conc.get("concorrentes") or []}
    cands: dict[str, dict] = {}
    from .concorrencia import _df_ok
    sem_df = not (dataforseo.enabled() and _df_ok())
    buscas = [(tema, q, tipo) for tema in _temas(blog)[: (3 if sem_df else 6)] for q, tipo in BUSCAS.get(blog.language_code, BUSCAS["en"])]

    def _uma(b):
        try:
            return b, _serp(blog, f"{b[0]} {b[1]}")
        except Exception as e:  # noqa: BLE001
            log(blog.data_dir, f"backlinks serp '{b[0]} {b[1]}': {e}")
            return b, []
    with ThreadPoolExecutor(4 if sem_df else 8) as ex:  # buscas em paralelo: menos minutos do GitHub
        resultados = list(ex.map(_uma, buscas))
    for (tema, q, tipo), its in resultados:
        for it in its:
            d = _dom(it["url"])
            if d == meu or d in bloqueados or d in cands or _gigante(d) or d.endswith((".gov", ".edu")):
                continue
            cands[d] = {**it, "dominio": d, "tipo": tipo, "tema": tema}
    diag = {"buscas": len(buscas), "resultados": sum(len(x[1]) for x in resultados), "candidatos": len(cands)}
    lista = list(cands.values())[:80]
    with ThreadPoolExecutor(16) as ex:
        lista = list(ex.map(lambda c: _abrir(c, meu), lista))
    diag["abriram"] = sum(1 for c in lista if not c.get("erro"))
    diag["ja_linkam"] = sum(1 for c in lista if c.get("ja_linka"))
    lista = [c for c in lista if not c.get("erro") and not c.get("ja_linka")]
    diag["sem_email_descartados"] = sum(1 for c in lista if not c.get("email"))
    lista = [c for c in lista if c.get("email")]  # so e-mail direto: formulario de contato nao entra
    diag["com_email"] = sum(1 for c in lista if c.get("email"))
    lista.sort(key=lambda c: (not c.get("email"), c["tipo"] != "recursos"))
    lista = lista[:max_novas + 10]
    seo = read_json(blog.data_dir / "seo.json", {})
    nomes = [str(p.get("name") or "").lower() for p in read_json(blog.data_dir / "produtos.json", []) if p.get("name")]
    prod_urls = {str(h.get("url") or "").rstrip("/") for h in read_json(blog.data_dir / "history.json", [])
                 if h.get("article_type") in ("review", "comparativo") or h.get("intent") in ("transactional", "review")}
    posts = [{"url": p["url"], "titulo": _html.unescape(p.get("titulo") or "")} for p in seo.get("posts") or []
             if p["url"].rstrip("/") not in prod_urls and not any(n and n in str(p.get("titulo", "")).lower() for n in nomes)][:120]
    if posts and lista:
        _escrever(blog, lista, posts)
    diag["aprovados_ia"] = sum(1 for c in lista if c.get("serve"))
    DIAG[blog.key] = diag
    novas = []
    for c in lista:
        if not c.get("serve") or not c.get("corpo"):
            continue
        c["id"] = hashlib.md5(c["url"].encode()).hexdigest()[:10]
        c["achado_em"] = date.today().isoformat()
        novas.append(c)
    return novas[:max_novas]


def run(blog: Blog, forcar: bool = False) -> dict:
    anterior = read_json(blog.data_dir / "backlinks.json", {})
    status = read_json(blog.data_dir / "backlinks_status.json", {})
    out: dict = {"atualizado": datetime.now().isoformat(timespec="seconds")}
    try:
        out["monitor"] = monitorar(blog)
    except Exception as e:  # noqa: BLE001
        out["monitor"] = {"erro": str(e)[:200]}
    hist = anterior.get("historico") or []
    m = out["monitor"]
    if "total" in m:
        hist = [h for h in hist if h["data"] != date.today().isoformat()] + [
            {"data": date.today().isoformat(), "links": m["total"], "dominios": len(m["dominios"])}]
    out["historico"] = hist[-52:]
    antigas = {o["id"]: o for o in anterior.get("oportunidades") or []}
    # quem recebeu e-mail e agora aparece linkando = conseguiu
    linkando = {d["dominio"] for d in m.get("dominios") or []}
    for o in antigas.values():
        if o["dominio"] in linkando and status.get(o["id"]) in ("enviado", None):
            status[o["id"]] = "conseguiu"
    novas = []
    if True:  # sem saldo no DataForSEO, a busca usa o Claude com busca na web
        ativas = [o for o in antigas.values() if status.get(o["id"]) not in ("descartado", "conseguiu")]
        if forcar or len([o for o in ativas if status.get(o["id"]) is None]) < 10:  # so busca mais quando a lista esta acabando
            try:
                novas = oportunidades(blog, antigas, status)
            except Exception as e:  # noqa: BLE001
                log(blog.data_dir, f"backlinks oportunidades: {e}")
    # quem ja recebeu e-mail nosso (pela caixa do sistema) nunca mais entra como "novo"
    enviados = {(e.get("email") or "").lower() for e in read_json(blog.data_dir / "backlinks_envios.json", []) if e.get("ok")}
    doms_env = {e.get("dominio") for e in read_json(blog.data_dir / "backlinks_envios.json", []) if e.get("ok")}
    novas = [o for o in novas if (o.get("email") or "").lower() not in enviados and o["dominio"] not in doms_env]
    todas = list(antigas.values()) + novas
    for o in todas:
        if status.get(o["id"]) is None and ((o.get("email") or "").lower() in enviados or o["dominio"] in doms_env):
            status[o["id"]] = "enviado"
    todas = [o for o in todas if o.get("email") or status.get(o["id"]) in ("enviado", "conseguiu")]  # so e-mail direto
    for o in todas:
        o["status"] = status.get(o["id"], o.get("status") or "novo")
    out["diagnostico"] = DIAG.get(blog.key, {})
    out["oportunidades"] = sorted(todas, key=lambda o: (["novo", "enviado", "conseguiu", "descartado"].index(o["status"])
                                                        if o["status"] in ("novo", "enviado", "conseguiu", "descartado") else 9,
                                                        not o.get("email")))[:150]
    write_json(blog.data_dir / "backlinks.json", out)
    write_json(blog.data_dir / "backlinks_status.json", status)
    if novas:
        registrar(blog.data_dir, "backlinks", f"{len(novas)} sites novos que podem linkar para o blog (e-mail pronto)",
                  blog.url, [f"{o['dominio']} ({o['tipo']}) -> {o.get('artigo_titulo')}" for o in novas[:15]])
    return out


def verificar(blog: Blog) -> list[str]:
    """Diario, sem custo: (1) abre a pagina de cada site que recebeu e-mail e ve se ja linka para o blog (link aceito);
    (2) le a caixa de e-mail e anota quem respondeu. Tudo aparece no painel e em Atividade."""
    envios = read_json(blog.data_dir / "backlinks_envios.json", [])
    if not any(e.get("ok") for e in envios):
        return []
    dados = read_json(blog.data_dir / "backlinks.json", {})
    status = read_json(blog.data_dir / "backlinks_status.json", {})
    por_id = {o["id"]: o for o in dados.get("oportunidades") or []}
    meu = _dom(blog.url)
    msgs, novos = [], []
    pend = [por_id[i] for i, st in status.items() if st == "enviado" and i in por_id][:60]
    with ThreadPoolExecutor(8) as ex:
        abertas = list(ex.map(lambda o: _abrir(dict(o), meu), pend))
    conquistas = read_json(blog.data_dir / "backlinks_conquistas.json", [])
    for o in abertas:
        if o.get("ja_linka") and not o.get("erro"):
            status[o["id"]] = "conseguiu"
            conquistas.append({"quando": datetime.now().isoformat(timespec="seconds"), "dominio": o["dominio"], "pagina": o["url"], "artigo": o.get("artigo")})
            novos.append(o)
    if novos:
        write_json(blog.data_dir / "backlinks_status.json", status)
        write_json(blog.data_dir / "backlinks_conquistas.json", conquistas)
        registrar(blog.data_dir, "backlink conseguido", f"{len(novos)} site(s) passaram a linkar para o blog",
                  blog.url, [f"{o['dominio']} -> {o['url']}" for o in novos])
        msgs += [f"LINK CONQUISTADO: {o['dominio']} ({o['url']})" for o in novos]
    # respostas por e-mail
    try:
        from . import email_envio
        cta = email_envio.conta(blog)
        if email_envio.configurado(cta):
            doms = {e["dominio"] for e in envios if e.get("ok")}
            resp = email_envio.respostas(cta, doms)
            antigas = read_json(blog.data_dir / "backlinks_respostas.json", [])
            vistas = {(r["dominio"], r["assunto"], r["data"]) for r in antigas}
            novas = [r for r in resp if (r["dominio"], r["assunto"], r["data"]) not in vistas]
            if novas:
                write_json(blog.data_dir / "backlinks_respostas.json", (antigas + novas)[-200:])
                registrar(blog.data_dir, "backlink: resposta", f"{len(novas)} resposta(s) por e-mail de sites contatados",
                          None, [f"{r['dominio']}: {r['assunto']}" for r in novas])
                msgs += [f"RESPOSTA: {r['dominio']} - {r['assunto']}" for r in novas]
    except Exception as e:  # noqa: BLE001
        msgs.append(f"respostas por e-mail: {type(e).__name__} {str(e)[:100]}")
    return msgs


def enviados_hoje(blog: Blog) -> int:
    hoje = date.today().isoformat()
    return sum(1 for e in read_json(blog.data_dir / "backlinks_envios.json", []) if e.get("ok") and str(e.get("quando", ""))[:10] == hoje)


def enviar(blog: Blog, ids: list[str], limite: int = 25, pausa: tuple[float, float] = (20, 45), teste: str | None = None) -> dict:
    """Envia os e-mails de backlink escolhidos, pela caixa EXCLUSIVA deste site. Nunca repete quem ja recebeu."""
    import random
    import smtplib
    import time
    from . import email_envio
    cta = email_envio.conta(blog)
    out = {"ok": 0, "falhas": 0, "fila": 0, "motivo": ""}
    if not email_envio.configurado(cta):
        out["motivo"] = f"sem caixa de e-mail configurada para {blog.key} (crie o Secret SMTP_PASSWORD_{blog.key.upper()} e informe o endereco nos Ajustes)"
        print(f"[{blog.key}] ENVIO: {out['motivo']}")
        return out
    nome = blog.get("nome_remetente") or blog.url.replace("https://", "").replace("http://", "").strip("/")
    if teste is not None:  # e-mail de teste de verdade, so para a propria caixa (ou o endereco dado)
        dest = teste or cta.usuario
        try:
            smtp = email_envio.conectar(cta)
            m = email_envio.montar(cta, dest, "Teste do sistema de backlinks", "Este e um e-mail de teste do Blog Autopilot. Se voce recebeu, o envio pela caixa do site esta funcionando.", nome="Blog Autopilot", responder_para=cta.usuario)
            smtp.send_message(m)
            print(f"[{blog.key}] TESTE: copia em Enviados ->", email_envio.salvar_enviado(cta, m))
            smtp.quit()
            print(f"[{blog.key}] TESTE: e-mail enviado de {cta.usuario} para {dest}")
        except Exception as e:  # noqa: BLE001
            print(f"[{blog.key}] TESTE FALHOU: {type(e).__name__}: {str(e)[:300]}")
        return out
    dados = read_json(blog.data_dir / "backlinks.json", {})
    st = read_json(blog.data_dir / "backlinks_status.json", {})
    env = read_json(blog.data_dir / "backlinks_envios.json", [])
    ja = {e["email"].lower() for e in env if e.get("ok")}
    todas = {o["id"]: o for o in dados.get("oportunidades") or []}
    fila, pulados = [], []
    for i_ in ids:
        o = todas.get(i_.strip())
        if not o:
            continue
        mail = (o.get("email") or "").strip().lower()
        if not mail or st.get(o["id"]) in ("enviado", "conseguiu", "descartado") or mail in ja or not o.get("assunto") or not o.get("corpo"):
            pulados.append(o.get("dominio"))
            continue
        fila.append(o)
        ja.add(mail)
    fila = fila[:limite]
    out["fila"] = len(fila)
    print(f"[{blog.key}] ENVIO: {len(fila)} e-mails na fila (limite {limite}) por {cta.usuario}, {len(pulados)} pulados (sem e-mail ou ja enviados)")
    agora = lambda: datetime.now().isoformat(timespec="seconds")  # noqa: E731
    for n, o in enumerate(fila, 1):
        try:
            # uma conexao nova por e-mail: a Hostinger derruba a conexao parada durante a pausa entre envios
            for tentativa in (1, 2):
                try:
                    smtp = email_envio.conectar(cta)
                    m = email_envio.montar(cta, o["email"], o["assunto"], o["corpo"], nome=nome, responder_para=cta.usuario)
                    smtp.send_message(m)
                    pst = email_envio.salvar_enviado(cta, m)
                    if pst.startswith("nao"):
                        print(f"[{blog.key}] aviso: {pst}")
                    try:
                        smtp.quit()
                    except Exception:  # noqa: BLE001
                        pass
                    break
                except (smtplib.SMTPServerDisconnected, ConnectionError, OSError):
                    if tentativa == 2:
                        raise
                    time.sleep(5)
            st[o["id"]] = "enviado"
            env.append({"quando": agora(), "id": o["id"], "dominio": o["dominio"], "email": o["email"], "ok": True, "de": cta.usuario})
            out["ok"] += 1
            print(f"[{blog.key}] enviado {n}/{len(fila)}: {o['dominio']} -> {o['email']}")
        except Exception as e:  # noqa: BLE001
            env.append({"quando": agora(), "id": o["id"], "dominio": o["dominio"], "email": o["email"], "ok": False, "erro": str(e)[:150]})
            out["falhas"] += 1
            print(f"[{blog.key}] FALHOU {o['dominio']}: {str(e)[:150]}")
        write_json(blog.data_dir / "backlinks_status.json", st)
        write_json(blog.data_dir / "backlinks_envios.json", env[-500:])
        if n < len(fila):
            time.sleep(random.uniform(*pausa))  # intervalo humano entre envios
    if fila:
        falhas = [e for e in env[-len(fila):] if not e.get("ok")]
        registrar(blog.data_dir, "backlinks enviados", f"{out['ok']} de {len(fila)} e-mails de backlink enviados por {cta.usuario}" + (f" ({len(falhas)} falharam)" if falhas else ""),
                  None, [f"OK: {x['dominio']}" for x in fila if x["id"] not in {f['id'] for f in falhas}] + [f"FALHOU: {f['dominio']} ({f.get('erro','')[:80]})" for f in falhas])
    return out


def enviar_automatico(blog: Blog, limite: int) -> dict:
    """Envio diario automatico (so se ligado nos Ajustes do site): os melhores da lista, ate o limite do dia."""
    resta = limite - enviados_hoje(blog)
    if resta <= 0:
        return {"ok": 0, "motivo": "limite do dia ja atingido"}
    st = read_json(blog.data_dir / "backlinks_status.json", {})
    dados = read_json(blog.data_dir / "backlinks.json", {})
    ids = [o["id"] for o in dados.get("oportunidades") or []
           if o.get("email") and o.get("assunto") and o.get("corpo") and st.get(o["id"]) in (None, "novo")]
    if not ids:
        return {"ok": 0, "motivo": "nenhuma oportunidade nova com e-mail pronto"}
    return enviar(blog, ids[:resta], limite=resta, pausa=(60, 150))
