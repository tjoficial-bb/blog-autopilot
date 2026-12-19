"""Prontidao para o AdSense: meta de artigos e requisitos que o Google costuma exigir para aprovar um site.

- publicados(blog): quantos posts estao no ar.
- ritmo(blog, prefs): quantos artigos escrever hoje. Abaixo da meta (padrao 30) o sistema escreve mais por dia
  e nao respeita os dias da semana ate chegar la.
- check(blog): confere os requisitos e grava data/<site>/adsense_pronto.json (o painel mostra a lista).
- criar_paginas(blog): cria as paginas obrigatorias que faltam (Sobre, Privacidade, Termos/Aviso, Contato).
  Impressum (Alemanha) nao e criada sozinha: exige nome e endereco reais.
"""
from __future__ import annotations

import re
from datetime import datetime
from statistics import median

import requests

from . import llm
from .aluguel import slug as slug_de
from .storage import read_json, write_json

META_PADRAO = 30
MAX_POR_DIA_NA_META = 8
UA = {"User-Agent": "Mozilla/5.0 (compatible; blog-autopilot/1.0)"}

PAGINAS = {
    "sobre": {"rx": r"about|sobre|ueber-uns|uber-uns|quienes-somos|nosotros|a-propos|qui-sommes|equipe|equipo|team|o-nas|o nas",
              "nome": {"pt": "Sobre nós", "en": "About Us", "de": "Über uns", "es": "Quiénes somos", "fr": "À propos", "pl": "O nas", "it": "Chi siamo"}},
    "contato": {"rx": r"contact|contato|kontakt|contacto",
                "nome": {"pt": "Contato", "en": "Contact", "de": "Kontakt", "es": "Contacto", "fr": "Contact", "pl": "Kontakt", "it": "Contatti"}},
    "privacidade": {"rx": r"privacy|privacidade|datenschutz|privacidad|confidentialite|politica-de-priv|prywatnosci|prywatności",
                    "nome": {"pt": "Política de Privacidade", "en": "Privacy Policy", "de": "Datenschutzerklärung",
                             "es": "Política de Privacidad", "fr": "Politique de confidentialité", "pl": "Polityka prywatności", "it": "Informativa sulla privacy"}},
    "termos": {"rx": r"terms|termos|disclaimer|aviso-legal|haftungsausschluss|nutzungsbedingungen|terminos|condiciones|mentions|aviso|regulamin|zastrzezenia|zastrzeżenia",
               "nome": {"pt": "Termos de Uso e Aviso Legal", "en": "Terms of Use and Disclaimer", "de": "Nutzungsbedingungen und Haftungsausschluss",
                        "es": "Términos de Uso y Aviso Legal", "fr": "Conditions d'utilisation et avertissement", "pl": "Regulamin i zastrzeżenia prawne", "it": "Termini di utilizzo e avvertenze legali"}},
}
PAGINAS["afiliados"] = {"rx": r"affiliate|afiliad|divulga|ujawnienie|trasparenza|werbehinweis|partnerlinks|transparence",
                        "nome": {"pt": "Divulgação de Afiliados", "en": "Affiliate Disclosure", "de": "Affiliate-Hinweis", "es": "Divulgación de Afiliados",
                                 "fr": "Transparence et liens d'affiliation", "pl": "Ujawnienie linków afiliacyjnych", "it": "Trasparenza e link di affiliazione"}}
PAGINAS["cookies"] = {"rx": r"cookie",
                      "nome": {"pt": "Política de Cookies", "en": "Cookie Policy", "de": "Cookie-Richtlinie", "es": "Política de Cookies",
                               "fr": "Politique de cookies", "pl": "Polityka cookies", "it": "Cookie Policy"}}
IMPRESSUM = {"rx": r"impressum", "nome": {"de": "Impressum"}}
MENTIONS = {"rx": r"mentions-l", "nome": {"fr": "Mentions légales"}}
UE = {"DE", "AT", "FR", "ES", "PL", "IT", "NL", "PT", "BE", "IE", "SE", "DK", "FI", "CZ", "SK", "BG", "HR", "RO", "HU", "GB", "CH", "NO"}
LEI = {  # obrigacoes por pais que entram no texto das paginas
    "DE": "Alemanha: DSGVO/GDPR, TDDDG (consentimento de cookies antes de analytics e anuncios), Impressum separado; autoridade: Datenschutzbehörde do estado.",
    "AT": "Austria: DSGVO/GDPR, TKG 2021 (cookies com consentimento); autoridade: Datenschutzbehörde (DSB).",
    "CH": "Suica: nDSG/FADP (lei de protecao de dados de 2023) e, para visitantes da UE, GDPR; autoridade: EDOB/PFPDT.",
    "FR": "Franca: RGPD e Loi Informatique et Libertes, diretrizes de cookies da CNIL (aceitar e recusar com o mesmo destaque); autoridade: CNIL; direito de definir diretivas post-mortem; mentions legales (LCEN) em pagina propria.",
    "ES": "Espanha: RGPD e LOPDGDD, LSSI-CE (aviso legal e cookies, guia da AEPD); autoridade: AEPD; direito de reclamacao.",
    "PL": "Polonia: RODO (GDPR) e a lei de telecomunicacoes (consentimento para cookies); autoridade: UODO (Urzad Ochrony Danych Osobowych).",
    "IT": "Italia: GDPR e Codice Privacy; linhas-guia de cookies do Garante; autoridade: Garante per la protezione dei dati personali.",
    "MX": "Mexico: LFPDPPP (Ley Federal de Proteccion de Datos Personales en Posesion de los Particulares); documento chamado Aviso de Privacidad, com finalidades, direitos ARCO (acesso, retificacao, cancelamento, oposicao) e como exerce-los; autoridade: Secretaria Anticorrupcion y Buen Gobierno.",
    "US": "Estados Unidos: CCPA/CPRA para residentes da California (direito de saber, apagar e de nao vender/compartilhar dados), CalOPPA, COPPA (site nao e para menores de 13) e FTC (divulgacao clara de links de afiliado).",
    "BR": "Brasil: LGPD, bases legais, direitos do titular e encarregado; autoridade: ANPD.",
    "GB": "Reino Unido: UK GDPR e PECR (consentimento de cookies); autoridade: ICO.",
}
LANG_NOME = {"pt": "portugues do Brasil", "en": "English", "de": "Deutsch", "es": "espanol", "fr": "francais", "pl": "polski", "it": "italiano"}
SCHEMA = {"type": "object", "properties": {"titulo": {"type": "string"}, "html": {"type": "string"}}, "required": ["titulo", "html"]}


def exigidas_do_blog(blog) -> dict:
    """Paginas obrigatorias deste site: as de sempre + afiliados + cookies (UE/UK/CH) + Impressum (DE/AT/CH) + mentions legales (FR)."""
    pais = (blog.country or "").upper()
    ex = {k: v for k, v in PAGINAS.items() if k not in ("afiliados", "cookies")}
    ex["afiliados"] = PAGINAS["afiliados"]
    if pais in UE:
        ex["cookies"] = PAGINAS["cookies"]
    if blog.language_code == "de" or pais in ("DE", "AT", "CH"):
        ex["impressum"] = IMPRESSUM
    if pais == "FR":
        ex["mentions"] = MENTIONS
    return ex


def meta(blog, prefs: dict | None = None) -> int:
    from .pipeline import preferencias
    p = prefs if prefs is not None else preferencias(blog)
    try:
        return max(0, int(p.get("meta_artigos", META_PADRAO)))
    except (TypeError, ValueError):
        return META_PADRAO


def publicados(blog) -> int:
    """Posts publicados no site (consulta o WordPress; se nao der, usa o ultimo status ou o historico)."""
    try:
        r = requests.get(f"{blog.url}/wp-json/wp/v2/posts", params={"per_page": 1, "status": "publish", "_fields": "id"}, headers=UA, timeout=30)
        if r.ok and r.headers.get("X-WP-Total"):
            return int(r.headers["X-WP-Total"])
    except Exception:  # noqa: BLE001
        pass
    st = read_json(blog.data_dir / "status.json", {})
    if st.get("posts_publicados") is not None:
        return int(st["posts_publicados"])
    return sum(1 for h in read_json(blog.data_dir / "history.json", []) if not h.get("refreshed_post") and h.get("url"))


def ritmo(blog, prefs: dict, base: int) -> tuple[int, bool, int, int]:
    """(artigos para hoje, abaixo da meta?, publicados, meta). Abaixo da meta: ate 4 por dia, todos os dias."""
    m, pub = meta(blog, prefs), publicados(blog)
    if pub >= m:
        return base, False, pub, m
    return max(base, min(MAX_POR_DIA_NA_META, m - pub)), True, pub, m


def _get(url: str, **kw):
    try:
        return requests.get(url, headers=UA, timeout=30, **kw)
    except Exception:  # noqa: BLE001
        return None


def _paginas_wp(blog) -> list[dict]:
    out = []
    for pg in (1, 2):
        r = _get(f"{blog.url}/wp-json/wp/v2/pages", params={"per_page": 100, "page": pg, "status": "publish", "_fields": "id,slug,title,link"})
        if not r or not r.ok:
            break
        lote = r.json()
        out += lote
        if len(lote) < 100:
            break
    return out


def _acha(paginas: list[dict], rx: str) -> dict | None:
    for p in paginas:
        txt = f"{p.get('slug', '')} {(p.get('title') or {}).get('rendered', '')}".lower()
        if re.search(rx, txt):
            return p
    return None


def check(blog) -> dict:
    lang = blog.language_code
    prefs = read_json(blog.data_dir / "preferencias.json", {})
    m, pub = meta(blog, prefs), publicados(blog)
    hist = [h for h in read_json(blog.data_dir / "history.json", []) if not h.get("refreshed_post") and h.get("words")]
    palavras = [int(h["words"]) for h in hist[-40:]]
    itens = [{"id": "artigos", "rotulo": f"{m} artigos publicados", "ok": pub >= m,
              "detalhe": f"{pub} no ar" + ("" if pub >= m else f"; faltam {m - pub} (o sistema escreve até {MAX_POR_DIA_NA_META} por dia até chegar lá)"),
              "peso": 3}]
    if palavras:
        med = int(median(palavras))
        curtos = sum(1 for w in palavras if w < 600)
        itens.append({"id": "tamanho", "rotulo": "Artigos com conteúdo de verdade (mais de 800 palavras)", "ok": med >= 800 and curtos == 0,
                      "detalhe": f"mediana de {med} palavras; {curtos} artigo(s) com menos de 600", "peso": 1})
    paginas = _paginas_wp(blog)
    exigidas = exigidas_do_blog(blog)
    for k, cfg in exigidas.items():
        p = _acha(paginas, cfg["rx"])
        nome = cfg["nome"].get(lang) or cfg["nome"].get("en")
        auto = k not in ("impressum", "mentions") and not (k == "contato" and not prefs.get("email_contato"))
        itens.append({"id": "pg_" + k, "rotulo": f"Página: {nome}", "ok": bool(p),
                      "detalhe": (p or {}).get("link") or ("falta" + ("" if auto else (" (informe o e-mail de contato)" if k == "contato" else " (precisa do seu nome e endereço reais: crie à mão)"))),
                      "peso": 2, "criavel": auto and not p})
    home = _get(blog.url + "/")
    html = home.text if home is not None and home.ok else ""
    itens.append({"id": "https", "rotulo": "Site em HTTPS", "ok": blog.url.startswith("https://"), "detalhe": blog.url, "peso": 1})
    if html:
        noindex = bool(re.search(r"<meta[^>]+name=['\"]robots['\"][^>]+noindex", html, re.I))
        itens.append({"id": "noindex", "rotulo": "Site aberto para o Google (sem noindex)", "ok": not noindex,
                      "detalhe": "a página inicial pede para não indexar: desmarque 'Desencorajar mecanismos de busca' em Configurações > Leitura" if noindex else "ok", "peso": 3})
        links = [p for p in paginas if _acha([p], "|".join(c["rx"] for c in exigidas.values()))]
        ligadas = sum(1 for p in links if (p.get("link") or "") and p["link"].rstrip("/") in html)
        itens.append({"id": "menu", "rotulo": "Páginas obrigatórias ligadas no menu ou no rodapé", "ok": bool(links) and ligadas >= max(1, len(links) - 1),
                      "detalhe": f"{ligadas} de {len(links)} aparecem na página inicial; coloque no menu ou rodapé (Aparência > Menus)", "peso": 1})
    rb = _get(blog.url + "/robots.txt")
    if rb is not None and rb.ok:
        bloqueia = bool(re.search(r"user-agent:\s*\*\s*(?:\r?\n\s*(?:#.*)?)*disallow:\s*/\s*(?:\r?\n|$)", rb.text, re.I))
        itens.append({"id": "robots", "rotulo": "robots.txt não bloqueia o site", "ok": not bloqueia, "detalhe": "bloqueia tudo" if bloqueia else "ok", "peso": 2})
    sm = next((u for u in ("/sitemap_index.xml", "/wp-sitemap.xml", "/sitemap.xml") if (_get(blog.url + u) or type("x", (), {"ok": False})()).ok), None)
    itens.append({"id": "sitemap", "rotulo": "Mapa do site (sitemap) disponível", "ok": bool(sm), "detalhe": (blog.url + sm) if sm else "não encontrei", "peso": 1})
    itens.append({"id": "autor", "rotulo": "Autor e equipe definidos", "ok": bool(blog.get("author_name")), "detalhe": str(blog.get("author_name") or "defina nos ajustes"), "peso": 1})
    total = sum(i["peso"] for i in itens)
    ok = sum(i["peso"] for i in itens if i["ok"])
    res = {"atualizado": datetime.now().isoformat(timespec="seconds"), "publicados": pub, "meta": m, "pct": round(100 * ok / total) if total else 0,
           "pronto": all(i["ok"] for i in itens), "itens": itens,
           "lembretes": ["Domínio com alguns meses de vida e tráfego já ajudam na aprovação.",
                         "Depois de aprovado: coloque o arquivo ads.txt na raiz do site (o AdSense mostra a linha).",
                         "Sites que falam de saúde precisam de aviso legal claro e conteúdo sem promessa de cura.",
                         "Para visitantes da Europa e do Reino Unido, use um aviso de cookies com consentimento antes de ligar os anúncios."]}
    write_json(blog.data_dir / "adsense_pronto.json", res)
    return res


def _texto_pagina(blog, chave: str, lang: str, nome: str) -> dict:
    prefs = read_json(blog.data_dir / "preferencias.json", {})
    afiliado = bool(blog.get("affiliate_disclosure"))
    saude = bool(blog.get("medical_disclaimer")) or bool(re.search(r"sa[uú]de|health|gesund|salud|sant[eé]|medic|natural|remed", str(blog.get("niche") or ""), re.I))
    email = str(prefs.get("email_contato") or "").strip()
    guia = {
        "sobre": "Quem somos: uma equipe editorial sobre o tema, a missao do site, como os artigos sao pesquisados e revisados, o compromisso com "
                 "informacao clara e honesta, e como falar com a equipe. Sem inventar pessoas, formacao, premios, numeros ou anos de experiencia.",
        "privacidade": "Politica de privacidade completa: dados coletados (ip, navegador, paginas vistas, comentarios), cookies, Google Analytics, Google AdSense: "
                       "fornecedores terceiros, inclusive o Google, usam cookies para veicular anuncios com base em visitas anteriores; o cookie de publicidade "
                       "permite ao Google e parceiros mostrar anuncios; o usuario pode desativar a personalizacao em https://adssettings.google.com ; links externos; "
                       "direitos do usuario (LGPD, GDPR ou lei do pais do site), retencao, seguranca, criancas, alteracoes da politica e contato.",
        "termos": "Termos de uso e aviso legal: conteudo informativo, nao substitui aconselhamento profissional"
                  + (" (medico: nao diagnostica nem trata, procure um profissional de saude)" if saude else "")
                  + "; precisao e atualizacao; links externos; propriedade intelectual e direitos autorais; limitacao de responsabilidade; "
                  + ("divulgacao de afiliados: o site pode receber comissao por links sem custo extra ao leitor; " if afiliado else "") + "publicidade (Google AdSense).",
        "contato": f"Pagina de contato curta e amigavel: convite para escrever, e-mail {email}, prazo de resposta de alguns dias uteis, o que o site nao faz "
                   "(nao da diagnostico nem aconselhamento individual).",
        "afiliados": "Divulgacao de afiliados e transparencia: o site participa de programas de afiliados e pode receber comissao quando o leitor compra "
                     "pelos links, sem custo extra; isso nao altera a opiniao editorial nem o preco; como os produtos sao escolhidos; links marcados "
                     "(rel sponsored/nofollow); produtos de saude sao suplementos/bem-estar, sem promessa de cura; contato para duvidas. Cite a regra local de divulgacao de publicidade.",
        "cookies": "Politica de cookies: o que sao, categorias (necessarios, estatisticas/Google Analytics, publicidade/Google AdSense, afiliados), duracao tipica, "
                   "como aceitar, recusar ou mudar o consentimento a qualquer momento (banner do site e configuracoes do navegador), cookies de terceiros, "
                   "link https://adssettings.google.com e https://policies.google.com/technologies/partner-sites, e contato.",
    }[chave]
    lei = LEI.get((blog.country or "").upper(), "")
    if lei and chave in ("privacidade", "cookies", "termos", "afiliados"):
        guia += "\nObrigacoes locais que a pagina deve respeitar e citar corretamente (sem inventar artigos de lei): " + lei
    r = llm.structured(
        f"Escreva a pagina '{nome}' do site {blog.url} (tema: {blog.get('niche') or 'conteudo informativo'}) em {LANG_NOME.get(lang, lang)}, "
        f"pais {blog.country}. Tom: {blog.get('tone') or 'claro e confiavel'}.\n{guia}\n"
        "Regras: HTML simples (h2, p, ul, li, a), 350 a 700 palavras, sem placeholders entre colchetes, sem dados inventados, "
        "sem nome de empresa que nao esteja aqui; data de atualizacao: " + datetime.now().strftime("%d/%m/%Y") + ".",
        SCHEMA, max_tokens=4000, tag="adsense-pagina")
    return {"titulo": r.get("titulo") or nome, "html": r["html"]}


def criar_paginas(blog) -> list[str]:
    from .wordpress import WordPress
    lang = blog.language_code
    res = check(blog)
    msgs = []
    wp = WordPress(blog)
    # confere de novo com o login (inclui rascunhos) para nunca duplicar uma pagina que ja existe
    r0 = wp.session.get(f"{blog.url}/wp-json/wp/v2/pages", params={"per_page": 100, "status": "publish,draft,pending,private", "_fields": "id,slug,title,link,status"}, timeout=60)
    if not r0.ok:
        return [f"não consegui ler as páginas do site ({r0.status_code}); nada foi criado"]
    existentes = r0.json()
    for it in res["itens"]:
        if not it["id"].startswith("pg_") or it["ok"] or not it.get("criavel"):
            continue
        chave = it["id"][3:]
        ex = _acha(existentes, PAGINAS[chave]["rx"])
        if ex:
            if ex.get("status") in ("draft", "pending", "private") and ex.get("id"):
                rp = wp.session.post(f"{blog.url}/wp-json/wp/v2/pages/{ex['id']}", json={"status": "publish"}, timeout=60)
                msgs.append(f"{it['rotulo']}: rascunho publicado ({ex.get('link')})" if rp.ok else f"{it['rotulo']}: não consegui publicar o rascunho (HTTP {rp.status_code})")
            else:
                msgs.append(f"{it['rotulo']}: já existe; não criei outra")
            continue
        nome = PAGINAS[chave]["nome"].get(lang) or PAGINAS[chave]["nome"]["en"]
        try:
            d = _texto_pagina(blog, chave, lang, nome)
            slug = slug_de(nome)
            r = wp.session.post(f"{blog.url}/wp-json/wp/v2/pages", json={"title": d["titulo"], "content": d["html"], "status": "publish", "slug": slug}, timeout=90)
            r.raise_for_status()
            msgs.append(f"página criada: {d['titulo']} ({r.json().get('link')})")
        except Exception as e:  # noqa: BLE001
            msgs.append(f"{nome}: não consegui criar ({str(e)[:120]})")
    try:  # Impressum (DE/AT/CH) e Mentions legales (FR): so com os dados reais de config/empresa.json
        from . import legal
        emp = legal.empresa()
        if emp:
            if "impressum" in exigidas_do_blog(blog):
                msgs += legal.impressum(blog, {**emp, "email": emp.get("email")}, publicar=True)
            if "mentions" in exigidas_do_blog(blog):
                msgs += legal.mentions(blog)
    except Exception as e:  # noqa: BLE001
        msgs.append(f"página da empresa: erro ({str(e)[:120]})")
    try:
        msgs.append(ligar_rodape(blog))
    except Exception as e:  # noqa: BLE001
        msgs.append(f"rodapé: erro ({str(e)[:100]})")
    check(blog)
    return msgs


def ligar_rodape(blog) -> str:
    """Poe as paginas obrigatorias (sobre, contato, privacidade, termos...) em um rodape legal, via plugin."""
    from .wordpress import WordPress
    exigidas = exigidas_do_blog(blog)
    paginas = _paginas_wp(blog)
    links = []
    for k, cfg in exigidas.items():
        p = _acha(paginas, cfg["rx"])
        if p and p.get("link"):
            nome = ((p.get("title") or {}).get("rendered") if isinstance(p.get("title"), dict) else None) or cfg["nome"].get(blog.language_code) or cfg["nome"]["en"]
            links.append({"t": re.sub(r"<[^>]+>", "", nome), "u": p["link"]})
    if not links:
        return "nenhuma página obrigatória encontrada para ligar"
    wp = WordPress(blog)
    ajustados = 0
    for l, p in zip(links, [x for x in (_acha(paginas, c["rx"]) for c in exigidas.values()) if x and x.get("link")]):
        if "page_id=" in (l["u"] or ""):  # rascunho antigo sem endereco amigavel: poe /nome-da-pagina/
            rs = wp.session.post(f"{blog.url.rstrip('/')}/wp-json/wp/v2/pages/{p['id']}", json={"slug": slug_de(l["t"])}, timeout=60)
            if rs.ok:
                l["u"] = rs.json().get("link") or l["u"]; ajustados += 1
    r = wp.session.post(f"{blog.url.rstrip('/')}/wp-json/autopilot/v1/ajustes", json={"acao": "rodape", "links": links}, timeout=90)
    return f"rodapé com {len(links)} páginas legais, {ajustados} endereço(s) arrumado(s): " + ", ".join(l["u"] for l in links) + f" (HTTP {r.status_code})" if r.ok else f"não consegui ligar o rodapé (HTTP {r.status_code}); atualize o plugin"
