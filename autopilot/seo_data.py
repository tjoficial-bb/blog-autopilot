"""Dados de SEO para o painel: Search Console (cliques, impressoes, CTR, posicao, indexacao),
DataForSEO (posicoes no Google e concorrentes) e WordPress (posts, plugins).

Tudo vai para data/<blog>/seo.json. Custo: Search Console e WordPress sao gratis;
DataForSEO ~US$ 0,03 por blog (posicoes) + ~US$ 0,002 por palavra analisada (concorrentes).
"""
from __future__ import annotations

import os
import re
from datetime import date, datetime, timedelta
from typing import Any
from urllib.parse import urlparse

import requests

from . import dataforseo
from .config import ROOT, Blog
from .storage import log, read_json, write_json
from .wordpress import WordPress

# CTR medio esperado por posicao (estudos de mercado, aproximado)
CTR_ESPERADO = {1: .28, 2: .15, 3: .10, 4: .07, 5: .05, 6: .04, 7: .03, 8: .025, 9: .02, 10: .018}


# ---------------- Search Console ----------------
def _gsc(write: bool = False):
    key_path = os.getenv("GSC_SERVICE_ACCOUNT_JSON", "")
    path = key_path if os.path.isabs(key_path) else str(ROOT / key_path)
    if not key_path or not os.path.exists(path):
        return None
    from google.oauth2 import service_account
    from googleapiclient.discovery import build
    scope = "https://www.googleapis.com/auth/webmasters" + ("" if write else ".readonly")
    creds = service_account.Credentials.from_service_account_file(path, scopes=[scope])
    return build("searchconsole", "v1", credentials=creds, cache_discovery=False)


def _gsc_query(svc, prop: str, dims: list[str], days: int = 28, limit: int = 1000, fresco: bool = False, horario: bool = False) -> list[dict]:
    """fresco=True inclui os dias mais recentes (dados ainda provisorios, como a tela de 24 horas do Search Console);
    horario=True pede o detalhe por hora (dimension HOUR; o Google so guarda cerca de 10 dias)."""
    end = date.today() if fresco else date.today() - timedelta(days=2)
    body = {"startDate": str(end - timedelta(days=days - 1)), "endDate": str(end), "dimensions": dims, "rowLimit": limit}
    if horario:
        body["dataState"] = "HOURLY_ALL"
    elif fresco:
        body["dataState"] = "all"
    rows = svc.searchanalytics().query(siteUrl=prop, body=body).execute().get("rows", [])
    return [{**{d: r["keys"][i] for i, d in enumerate(dims)}, "cliques": r["clicks"], "impressoes": r["impressions"],
             "ctr": round(r["ctr"] * 100, 2), "posicao": round(r["position"], 1)} for r in rows]


def search_console(blog: Blog, out: dict) -> bool:
    svc = _gsc(write=True) or _gsc()
    prop = blog.get("gsc_property")
    if not svc or not prop:
        return False
    try:
        dia = _gsc_query(svc, prop, ["date"], days=28)
        anterior = _gsc_query(svc, prop, ["date"], days=56)
    except Exception as e:  # noqa: BLE001
        out["avisos"].append(f"Search Console sem acesso a {prop}: {str(e)[:200]}. Adicione o e-mail da conta de servico como usuario da propriedade.")
        return False
    tot = lambda rows: {"cliques": sum(r["cliques"] for r in rows), "impressoes": sum(r["impressoes"] for r in rows)}
    atual = tot(dia)
    datas_atuais = {r["date"] for r in dia}
    prev = tot([r for r in anterior if r["date"] not in datas_atuais])
    imp = atual["impressoes"] or 1
    out["totais"] = {**atual, "ctr": round(atual["cliques"] / imp * 100, 2),
                     "posicao": round(sum(r["posicao"] * r["impressoes"] for r in dia) / imp, 1),
                     "periodo": "ultimos 28 dias", "anterior": prev}
    out["serie"] = [{"data": r["date"], "cliques": r["cliques"], "impressoes": r["impressoes"]} for r in dia]
    out["paginas"] = sorted(_gsc_query(svc, prop, ["page"], limit=500), key=lambda r: -r["impressoes"])[:100]
    qp = _gsc_query(svc, prop, ["query", "page"], limit=5000)
    out["palavras"] = [{"keyword": r["query"], "url": r["page"], "posicao": r["posicao"], "cliques": r["cliques"],
                        "impressoes": r["impressoes"], "ctr": r["ctr"], "volume": None} for r in
                       sorted(qp, key=lambda r: -r["impressoes"])[:300]]
    # sitemaps (e reenvio, que avisa o Google para reler)
    try:
        sm = svc.sitemaps().list(siteUrl=prop).execute().get("sitemap", [])
        out["indexacao"]["sitemaps"] = [{"url": s["path"], "enviado": s.get("lastSubmitted"), "lido": s.get("lastDownloaded"),
                                         "erros": int(s.get("errors", 0)), "avisos": int(s.get("warnings", 0))} for s in sm]
    except Exception as e:  # noqa: BLE001
        out["avisos"].append(f"Sitemaps: {str(e)[:150]}")
    out["fonte"] = "search_console"
    return True


def _norm_u(u: str) -> str:
    return (u or "").split("#")[0].split("?")[0].rstrip("/").lower()


def inspecionar(blog: Blog, urls: list[str], out: dict, limite: int = 400) -> None:
    """Pergunta ao Google se cada URL esta indexada (limite gratis: 2000/dia por site).

    Pagina com impressoes no Search Console esta no Google: conta como indexada sem gastar inspecao.
    As demais sao inspecionadas (as nunca vistas e as mais antigas primeiro); o resultado anterior de quem
    ficou de fora desta rodada e mantido, para a lista nunca ser cortada em 80 como antes."""
    svc = _gsc()
    if not svc:
        return
    antes = {_norm_u(i["url"]): i for i in ((read_json(blog.data_dir / "seo.json", {}).get("indexacao") or {}).get("inspecao") or [])}
    gsc = read_json(blog.data_dir / "gsc_diario.json", {})
    com_imp = {_norm_u(u) for u in (gsc.get("paginas") or [])}
    res, fila = [], []
    for u in urls:
        n = _norm_u(u)
        if n in com_imp:
            res.append({"url": u, "veredito": "PASS", "estado": "Indexed (tem impressoes no Google)", "ultimo_rastreio": None})
        else:
            fila.append(u)
    # quem nunca foi inspecionado vai primeiro, depois a inspecao mais antiga
    fila.sort(key=lambda u: (_norm_u(u) in antes, (antes.get(_norm_u(u)) or {}).get("checado_em") or ""))
    hoje = datetime.now().strftime("%Y-%m-%d")
    for u in fila[:limite]:
        try:
            r = svc.urlInspection().index().inspect(body={"inspectionUrl": u, "siteUrl": blog.gsc_property}).execute()
            st = r["inspectionResult"]["indexStatusResult"]
            res.append({"url": u, "veredito": st.get("verdict"), "estado": st.get("coverageState"),
                        "ultimo_rastreio": st.get("lastCrawlTime"), "checado_em": hoje})
        except Exception as e:  # noqa: BLE001
            res.append({"url": u, "veredito": "ERRO", "estado": str(e)[:120], "checado_em": hoje})
    for u in fila[limite:]:
        if _norm_u(u) in antes:
            res.append(antes[_norm_u(u)])
    out["indexacao"]["inspecao"] = res


def enviar_sitemap(blog: Blog) -> list[str]:
    svc = _gsc(write=True)
    feitos = []
    if not svc:
        return ["Search Console nao conectado: sitemap nao enviado"]
    for path in ("/sitemap_index.xml", "/wp-sitemap.xml", "/sitemap.xml"):
        u = blog.url + path
        try:
            if requests.get(u, timeout=30, headers={"User-Agent": "Mozilla/5.0"}).status_code == 200:
                svc.sitemaps().submit(siteUrl=blog.gsc_property, feedpath=u).execute()
                feitos.append(f"Sitemap enviado ao Google: {u}")
                break
        except Exception as e:  # noqa: BLE001
            feitos.append(f"Sitemap {u}: {str(e)[:150]}")
    return feitos


# ---------------- DataForSEO (sem Search Console, ou para ver concorrentes) ----------------
def ranked_keywords(blog: Blog, limit: int = 500, motor: str = "google") -> list[dict]:
    """Palavras em que o proprio blog aparece (visao de fora, independente do Search Console)."""
    dominio = urlparse(blog.url).netloc.replace("www.", "")
    rows = dataforseo._post(f"dataforseo_labs/{motor}/ranked_keywords/live", [{
        "target": dominio, "location_code": dataforseo.LOCATIONS.get(blog.country.upper(), 2840),
        "language_code": blog.language_code, "limit": limit,
        "order_by": ["keyword_data.keyword_info.search_volume,desc"]}])
    out = []
    for it in (rows[0].get("items") or []) if rows else []:
        kd = it.get("keyword_data") or {}
        se = (it.get("ranked_serp_element") or {}).get("serp_item") or {}
        out.append({"keyword": kd.get("keyword"), "volume": (kd.get("keyword_info") or {}).get("search_volume"),
                    "kd": (kd.get("keyword_properties") or {}).get("keyword_difficulty"),
                    "posicao": se.get("rank_group"), "url": se.get("url"), "cliques": None, "impressoes": None,
                    "ctr": None, "trafego_estimado": round(se.get("etv") or 0, 1)})
    return out


def concorrentes(blog: Blog, keyword: str, meu_dominio: str) -> list[dict]:
    rows = dataforseo._post("serp/google/organic/live/regular", [{
        "keyword": keyword, "location_code": dataforseo.LOCATIONS.get(blog.country.upper(), 2840),
        "language_code": blog.language_code, "depth": 10}])
    out = []
    for it in (rows[0].get("items") or []) if rows else []:
        if it.get("type") != "organic":
            continue
        dom, url = (it.get("domain") or "").replace("www.", ""), it.get("url")
        if dom.startswith("google."):  # Google agora devolve links /goto: pega o site real pelo breadcrumb
            m = re.match(r"https?://([^/\s›]+)", it.get("breadcrumb") or "")
            dom = (m.group(1) if m else it.get("website_name") or dom).replace("www.", "")
            url = "https://" + dom if m else url
        out.append({"posicao": it.get("rank_group"), "dominio": dom, "titulo": it.get("title"),
                    "url": url, "meu": meu_dominio in dom})
    return out[:10]


# ---------------- WordPress ----------------
def wordpress_info(blog: Blog, out: dict) -> list[dict]:
    wp = WordPress(blog)
    import time as _t
    for tentativa in range(4):  # o site as vezes derruba a conexao: tenta de novo com pausa
        try:
            posts = wp.all_posts()
            break
        except Exception:  # noqa: BLE001
            if tentativa == 3:
                raise
            _t.sleep(20 * (tentativa + 1))
    out["posts_publicados"] = len(posts)
    def _produto_no_texto(html: str) -> str:
        """Id do produto do catalogo cujo link aparece no texto (o historico nem sempre sabe)."""
        low = html.lower()
        for pr in blog.products:
            hl = (pr.hoplink or "").lower().split("?")[0].rstrip("/")
            if hl and hl.replace("https://", "").replace("http://", "") in low:
                return pr.id
        return ""
    out["posts"] = [{"id": p["id"], "url": p["link"], "titulo": p["title"]["rendered"], "data": p["date"][:10],
                     "palavras": len(str(p["content"]["rendered"]).split()),
                     "produto": _produto_no_texto(str(p["content"]["rendered"]))} for p in posts]
    try:
        r = wp.session.get(f"{blog.url}/wp-json/wp/v2/plugins", params={"_fields": "plugin,name,status,version"}, timeout=60)
        if r.ok:
            out["plugins"] = [{"nome": p["name"], "ativo": p["status"] == "active", "versao": p.get("version")} for p in r.json()]
    except Exception:  # noqa: BLE001
        pass
    try:
        ns = requests.get(f"{blog.url}/wp-json/", timeout=60, headers={"User-Agent": "Mozilla/5.0"}).json().get("namespaces", [])
        out["helper_instalado"] = "autopilot/v1" in ns
    except Exception:  # noqa: BLE001
        out["helper_instalado"] = None
    try:
        out["indexacao"]["robots_bloqueia"] = "Disallow: /\n" in requests.get(f"{blog.url}/robots.txt", timeout=30).text
        home = requests.get(blog.url, timeout=30, headers={"User-Agent": "Mozilla/5.0"}).text.lower()
        out["indexacao"]["noindex_no_site"] = 'name="robots" content="noindex' in home or "content='noindex" in home
    except Exception:  # noqa: BLE001
        pass
    return posts


def status(blog: Blog) -> dict:
    """Checagem rapida e gratis (roda no fim de toda execucao): posts, plugins, plugin helper, bloqueios."""
    out: dict[str, Any] = {"atualizado": datetime.now().isoformat(timespec="seconds"), "indexacao": {}}
    try:
        wordpress_info(blog, out)
        out.pop("posts", None)
    except Exception as e:  # noqa: BLE001
        out["erro"] = str(e)[:200]
    try:
        r = requests.get(f"{blog.url}/wp-json/autopilot/v1/ping", timeout=30, headers={"User-Agent": "Mozilla/5.0"})
        out["helper_versao"] = r.json().get("version") if r.ok else None
    except Exception:  # noqa: BLE001
        out["helper_versao"] = None
    write_json(blog.data_dir / "status.json", out)
    return out


# ---------------- Oportunidades ----------------
def oportunidades(blog: Blog, out: dict, max_concorrentes: int = 5) -> None:
    ops = []
    pal = out.get("palavras") or []
    # 1) quase no topo: posicao 4-20 com buscas/impressoes -> melhorar o post para subir
    quase = [p for p in pal if p.get("posicao") and 4 <= p["posicao"] <= 20]
    quase.sort(key=lambda p: -((p.get("impressoes") or 0) + (p.get("volume") or 0)))
    vistos = set()
    for p in quase:
        if p["url"] in vistos:
            continue
        vistos.add(p["url"])
        ops.append({"tipo": "quase_topo", "keyword": p["keyword"], "url": p["url"], "posicao": p["posicao"],
                    "impressoes": p.get("impressoes"), "volume": p.get("volume"),
                    "acao": f"Esta em {p['posicao']:.0f}o. Melhorar o post com os termos e perguntas que os concorrentes "
                            f"do topo cobrem, resposta direta no inicio e FAQ. Subir para o top 3 pode multiplicar os cliques."})
        if len(vistos) >= 10:
            break
    # 1b) ainda longe (21-100) mas com buscas: o Google ja liga o post ao tema
    for p in sorted([p for p in pal if p.get("posicao") and p["posicao"] > 20 and (p.get("volume") or 0) >= 100],
                    key=lambda p: -(p.get("volume") or 0)):
        if p["url"] in vistos:
            continue
        vistos.add(p["url"])
        ops.append({"tipo": "longe", "keyword": p["keyword"], "url": p["url"], "posicao": p["posicao"], "volume": p.get("volume"),
                    "acao": f"O Google ja associa o post a '{p['keyword']}' ({p['volume']} buscas/mes), mas na posicao {p['posicao']}. "
                            "Uma reescrita completa focada nessa palavra, com o que o top 10 cobre, pode trazer o post para a 1a pagina."})
        if len(vistos) >= 15:
            break
    # 2) CTR baixo: aparece bem mas pouca gente clica -> titulo e descricao mais chamativos
    for p in pal:
        pos = round(p.get("posicao") or 99)
        if p.get("ctr") is not None and pos <= 10 and (p.get("impressoes") or 0) >= 100 \
                and p["ctr"] / 100 < CTR_ESPERADO.get(pos, .02) * 0.5:
            ops.append({"tipo": "ctr_baixo", "keyword": p["keyword"], "url": p["url"], "posicao": p["posicao"],
                        "impressoes": p["impressoes"], "ctr": p["ctr"],
                        "acao": f"CTR de {p['ctr']}% e o esperado na posicao {pos} e ~{CTR_ESPERADO.get(pos, .02)*100:.0f}%. "
                                "Reescrever titulo SEO e meta descricao com beneficio claro, numero ou ano."})
    # 3) posts sem nenhuma impressao (Google nao mostra) -> conferir indexacao / melhorar
    if out.get("fonte") == "search_console":
        com_imp = {p["page"] for p in out.get("paginas", [])}
        for p in out.get("posts", []):
            if p["url"] not in com_imp:
                ops.append({"tipo": "sem_trafego", "keyword": None, "url": p["url"], "posicao": None,
                            "acao": "Nenhuma impressao em 28 dias. Pedir indexacao e, se ja indexado, melhorar o conteudo."})
    # concorrentes das melhores oportunidades
    if dataforseo.enabled():
        dom = urlparse(blog.url).netloc.replace("www.", "")
        for op in [o for o in ops if o["tipo"] in ("quase_topo", "longe")][:max_concorrentes]:
            try:
                op["concorrentes"] = concorrentes(blog, op["keyword"], dom)
            except Exception as e:  # noqa: BLE001
                log(blog.data_dir, f"concorrentes '{op['keyword']}': {e}")
                break
    out["oportunidades"] = ops[:40]


def run(blog: Blog, inspecionar_urls: bool = True) -> dict:
    out: dict[str, Any] = {"blog": blog.key, "atualizado": datetime.now().isoformat(timespec="seconds"),
                           "fonte": "nenhuma", "avisos": [], "indexacao": {}}
    try:
        wordpress_info(blog, out)
    except Exception as e:  # noqa: BLE001
        out["avisos"].append(f"WordPress: {str(e)[:200]}")
    gsc_ok = search_console(blog, out)
    if gsc_ok:
        try:
            gsc_diario(blog)
        except Exception as e:  # noqa: BLE001
            log(blog.data_dir, f"gsc diario: {e}")
    if not gsc_ok and not out["avisos"]:
        out["avisos"].append("Search Console ainda nao conectado: posicoes vindas do DataForSEO (estimativa, sem cliques/CTR).")
    if dataforseo.enabled():
        try:
            rk = ranked_keywords(blog)
            out["ranking_dataforseo"] = rk
            try:  # mesma visao no Bing (so alguns paises tem dados)
                out["ranking_bing_dataforseo"] = ranked_keywords(blog, 300, "bing")
            except Exception as e:  # noqa: BLE001
                log(blog.data_dir, f"DataForSEO Bing (sem dados neste pais, ignorado): {str(e)[:120]}")
            if gsc_ok:  # junta volume real de busca nas palavras do Search Console
                vol = {r["keyword"]: r["volume"] for r in rk}
                faltam = [p["keyword"] for p in out["palavras"] if p["keyword"] not in vol][:300]
                if faltam:
                    try:
                        vol.update(dataforseo.search_volume(faltam, blog.country, blog.language_code))
                    except Exception as e:  # noqa: BLE001
                        out["avisos"].append(f"Volume de busca: {str(e)[:120]}")
                for p in out["palavras"]:
                    p["volume"] = vol.get(p["keyword"])
            else:
                out["palavras"] = rk
                out["fonte"] = "dataforseo"
        except Exception as e:  # noqa: BLE001
            out["avisos"].append(f"DataForSEO: {str(e)[:200]}")
    from . import bing
    if bing.enabled():
        try:
            b = bing.run(blog)
            out["bing"] = {"cliques": b["totais"]["cliques"], "impressoes": b["totais"]["impressoes"]}
        except Exception as e:  # noqa: BLE001
            out["avisos"].append(f"Bing: {str(e)[:200]}")
    else:
        out["avisos"].append("Bing ainda nao conectado: crie a chave de API no Bing Webmaster e salve no GitHub como BING_API_KEY.")
    # palavra principal de cada artigo (historico, melhor busca no Google ou o comeco do titulo) + buscas/mes
    try:
        import html as _h
        hist = {}
        for h in read_json(blog.data_dir / "history.json", []):
            if h.get("keyword") and not h.get("refreshed_post"):
                for k in (h.get("url"), h.get("slug")):
                    if k:
                        hist[str(k).rstrip("/")] = h["keyword"]
        melhor = {}
        for p in sorted(out.get("palavras") or [], key=lambda p: -(p.get("impressoes") or p.get("volume") or 0)):
            melhor.setdefault(p["url"].rstrip("/"), p["keyword"])
        principal = {}
        for p in out.get("posts") or []:
            u = p["url"].rstrip("/")
            slug = u.split("/")[-1]
            kw = hist.get(u) or hist.get(slug) or melhor.get(u) or re.split(r"[:–?|]", _h.unescape(p.get("titulo") or ""))[0].strip()
            principal[p["url"]] = kw.lower()[:80]
        vols = {}
        if dataforseo.enabled() and principal:
            vols = dataforseo.search_volume(sorted(set(principal.values())), blog.country, blog.language_code)
        out["kw_principal"] = {u: {"kw": k, "vol": vols.get(k)} for u, k in principal.items()}
    except Exception as e:  # noqa: BLE001
        out["avisos"].append(f"Palavra principal: {str(e)[:150]}")
    oportunidades(blog, out)
    if gsc_ok and inspecionar_urls:
        # todos os posts publicados (endereco real, nao ?p=), os mais antigos primeiro: sao os que ja deviam estar no Google
        posts = sorted(out.get("posts") or [], key=lambda p: p.get("data") or "")
        urls = [p["url"] for p in posts if p.get("url") and "?p=" not in p["url"]]
        inspecionar(blog, urls, out)
    write_json(blog.data_dir / "seo.json", out)
    return out


def indexar(blog: Blog) -> list[str]:
    """Avisa Google (sitemap) e Bing/IndexNow (via plugin helper) sobre todos os posts publicados."""
    feitos = enviar_sitemap(blog)
    wp = WordPress(blog)
    urls = [p["link"] for p in wp.all_posts()]
    from . import bing
    if bing.enabled():
        try:
            feitos.append(bing.enviar_urls(blog, urls))
        except Exception as e:  # noqa: BLE001
            feitos.append(f"Bing: {str(e)[:150]}")
    r = wp.session.post(f"{blog.url}/wp-json/autopilot/v1/indexnow", json={"urls": urls}, timeout=60)
    if r.ok:
        feitos.append(f"IndexNow (Bing, ChatGPT Search, Copilot, Yandex): {len(urls)} enderecos enviados")
    else:
        feitos.append("IndexNow nao enviado: instale a versao 1.5 do plugin Blog Autopilot Helper")
    from .storage import registrar
    registrar(blog.data_dir, "indexacao pedida", f"{len(urls)} posts avisados ao Google e ao Bing", blog.url, feitos)
    return feitos


def gsc_diario(blog: Blog, dias: int = 90) -> dict | None:
    """Dados do Search Console dia a dia (total, por pagina e por busca) para o relatorio filtrar por periodo
    (24 horas, 7, 28 dias, 3 meses ou datas escolhidas). Inclui os dias mais recentes (dados ainda frescos do Google)."""
    svc = _gsc(write=True) or _gsc()
    prop = blog.get("gsc_property")
    if not svc or not prop:
        return None
    fim = date.today()
    ini = fim - timedelta(days=dias - 1)

    def q(dims, limite=25000):
        body = {"startDate": str(ini), "endDate": str(fim), "dimensions": dims, "rowLimit": limite, "dataState": "all"}
        return svc.searchanalytics().query(siteUrl=prop, body=body).execute().get("rows", [])

    datas, pags, cons = [], [], []
    idx = lambda lista, v: lista.index(v) if v in lista else (lista.append(v) or len(lista) - 1)
    total = [[r["keys"][0], r["clicks"], r["impressions"], round(r["position"] * r["impressions"], 1)] for r in q(["date"])]
    for d, *_ in total:
        idx(datas, d)
    pag = [[idx(datas, r["keys"][0]), idx(pags, r["keys"][1]), r["clicks"], r["impressions"], round(r["position"] * r["impressions"], 1)]
           for r in q(["date", "page"])]
    con = [[idx(datas, r["keys"][0]), idx(cons, r["keys"][1]), r["clicks"], r["impressions"], round(r["position"] * r["impressions"], 1)]
           for r in q(["date", "query"]) if r["impressions"] > 0]
    out = {"atualizado": datetime.now().isoformat(timespec="seconds"), "de": str(ini), "ate": str(fim),
           "ultimo_dia": max((t[0] for t in total), default=None), "datas": datas, "paginas": pags, "consultas": cons,
           "total": total, "pag": pag, "q": con}
    write_json(blog.data_dir / "gsc_diario.json", out)
    return out
