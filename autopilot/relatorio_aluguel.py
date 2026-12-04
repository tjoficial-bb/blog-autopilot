"""Relatorio de valor de um site de aluguel: o que mostrar para a empresa que vai alugar (ou ja alugou).

Junta:
  - visitas do site (contador proprio do plugin, sem cookie) e de onde vieram (Google, direto, redes...)
  - cliques, impressoes e posicao no Google (Search Console) e as buscas que trouxeram gente
  - contatos: cliques no WhatsApp, no telefone e pedidos pelo formulario
  - quanto esses cliques custariam no Google Ads (cliques x CPC de cada busca, DataForSEO) e o custo por contato equivalente
  - sugestoes de posts para o Perfil da Empresa no Google do inquilino (texto pronto, ele publica no perfil dele)

Saida: data/<blog>/relatorio_valor.json
"""
from __future__ import annotations

from datetime import date, datetime, timedelta

from . import dataforseo, llm
from .config import Blog
from .storage import log, read_json, write_json
from .wordpress import WordPress

POSTS = {"type": "object", "properties": {"posts": {"type": "array", "items": {"type": "object", "properties": {
    "titulo": {"type": "string"}, "texto": {"type": "string"}, "botao": {"type": "string"}, "link": {"type": "string"}},
    "required": ["titulo", "texto", "botao", "link"]}}}, "required": ["posts"]}


def _cpcs(blog: Blog, buscas: list[str]) -> dict[str, float]:
    cache = read_json(blog.data_dir / "cpc_cache.json", {})
    faltam = [b for b in buscas if b not in cache][:300]
    if faltam and dataforseo.enabled():
        try:
            from .aluguel import _cidade, _local
            lead = (read_json(blog.data_dir / "preferencias.json", {}).get("lead") or {})
            cid = lead.get("cidade") or ""
            nome, uf, _ = _cidade(cid + (", " + lead.get("uf") if lead.get("uf") else ""))
            loc = _local(nome, uf) if uf else {"location_code": dataforseo.LOCATIONS.get(blog.country.upper(), 2076), "language_code": blog.language_code}
            rows = dataforseo._post("keywords_data/google_ads/search_volume/live", [{"keywords": [dataforseo._limpa_kw(b) for b in faltam], **loc}])
            achou = {r["keyword"]: float(r.get("cpc") or 0) for r in rows if r.get("keyword")}
            for b in faltam:
                cache[b] = achou.get(dataforseo._limpa_kw(b), 0.0)
            write_json(blog.data_dir / "cpc_cache.json", cache)
        except Exception as e:  # noqa: BLE001
            log(blog.data_dir, f"relatorio: CPC indisponivel ({e})")
    return {b: float(cache.get(b) or 0) for b in buscas}


def run(blog: Blog) -> dict:
    wp = WordPress(blog)
    vis, leads = {}, {}
    try:
        r = wp.session.get(f"{blog.url}/wp-json/autopilot/v1/visitas", timeout=60)
        vis = r.json() if r.ok else {}
        vis = vis if isinstance(vis, dict) else {}  # PHP devolve [] quando ainda nao ha visitas
        write_json(blog.data_dir / "visitas.json", vis)
    except Exception as e:  # noqa: BLE001
        log(blog.data_dir, f"relatorio: visitas {e}")
    try:
        r = wp.session.get(f"{blog.url}/wp-json/autopilot/v1/lead-stats", timeout=60)
        leads = r.json() if r.ok else {}
        leads = leads if isinstance(leads, dict) else {}
        write_json(blog.data_dir / "leads.json", leads)
    except Exception as e:  # noqa: BLE001
        log(blog.data_dir, f"relatorio: contatos {e}")
    seo = read_json(blog.data_dir / "seo.json", {})
    hoje = date.today()
    dias = vis.get("dias") if isinstance(vis.get("dias"), dict) else {}
    ult30 = {d: n for d, n in dias.items() if d >= (hoje - timedelta(days=30)).isoformat()}
    mes = hoje.strftime("%Y-%m")
    st = leads.get("stats") if isinstance(leads.get("stats"), dict) else {}
    m = st.get(mes) or {}
    contatos = {"whatsapp": int(m.get("whatsapp") or 0), "telefone": int(m.get("telefone") or 0), "formulario": int(m.get("form") or 0)}
    contatos["total"] = sum(contatos.values())
    pal = [p for p in seo.get("palavras") or [] if (p.get("cliques") or 0) > 0]
    agg: dict[str, dict] = {}
    for p in pal:
        a = agg.setdefault(p["keyword"], {"busca": p["keyword"], "cliques": 0, "impressoes": 0, "posicao": p.get("posicao")})
        a["cliques"] += p.get("cliques") or 0
        a["impressoes"] += p.get("impressoes") or 0
    cpc = _cpcs(blog, list(agg))
    top = []
    for a in agg.values():
        a["cpc"] = round(cpc.get(a["busca"], 0), 2)
        a["valor"] = round(a["cliques"] * a["cpc"], 2)
        top.append(a)
    top.sort(key=lambda x: -x["valor"])
    valor = round(sum(x["valor"] for x in top), 2)
    tot = seo.get("totais") or {}
    out = {"atualizado": datetime.now().isoformat(timespec="seconds"), "site": blog.url, "periodo": "ultimos 28-30 dias",
           "visitas_30d": sum(ult30.values()), "visitas_dia": [{"data": d, "visitas": n} for d, n in sorted(ult30.items())],
           "fontes_mes": (vis.get("fontes") if isinstance(vis.get("fontes"), dict) else {}).get(mes) or {},
           "paginas_mes": dict(list(((vis.get("paginas") if isinstance(vis.get("paginas"), dict) else {}).get(mes) or {}).items())[:15]),
           "google": {"cliques": tot.get("cliques"), "impressoes": tot.get("impressoes"), "posicao": tot.get("posicao"), "ctr": tot.get("ctr")},
           "contatos_mes": contatos, "contatos_por_mes": {k: (v.get("form", 0) + v.get("whatsapp", 0) + v.get("telefone", 0)) for k, v in st.items()},
           "buscas": top[:25], "valor_anuncios_usd": valor,
           "custo_por_contato_usd": round(valor / contatos["total"], 2) if contatos["total"] else None,
           "posts_publicados": seo.get("posts_publicados")}
    # numeros oficiais do Google Analytics 4 e do Search Console (mais credibilidade com o cliente)
    try:
        from . import ga4
        g4 = ga4.relatorio(blog)
        if g4:
            out["ga4"] = g4
        out["looker"] = ga4.link_looker(blog)
    except Exception as e:  # noqa: BLE001
        log(blog.data_dir, f"relatorio: ga4 {e}")
    gp = blog.get("gsc_property") or ""
    if gp:
        from urllib.parse import quote
        out["search_console_url"] = "https://search.google.com/search-console/performance/search-analytics?resource_id=" + quote(gp, safe="")
    # posts para o Perfil da Empresa no Google do inquilino
    try:
        artigos = [{"titulo": p.get("titulo"), "url": p.get("url")} for p in (seo.get("posts") or [])[:20]]
        lead = (read_json(blog.data_dir / "preferencias.json", {}).get("lead") or {})
        if artigos:
            r = llm.structured(
                f"Empresa de {lead.get('servico')} em {lead.get('cidade')}. Artigos do site: {artigos}\n"
                "Escreva 4 posts curtos (ate 600 caracteres) para o Perfil da Empresa no Google, em portugues do Brasil, cada um "
                "ligado a um artigo (link = url do artigo), com dica util, sem preco inventado, sem promessa exagerada, "
                "botao 'Saiba mais' ou 'Ligar agora'.", POSTS, max_tokens=2500, tag="aluguel-posts")
            out["posts_perfil_google"] = r.get("posts") or []
    except Exception as e:  # noqa: BLE001
        log(blog.data_dir, f"relatorio: posts {e}")
    write_json(blog.data_dir / "relatorio_valor.json", out)
    return out
