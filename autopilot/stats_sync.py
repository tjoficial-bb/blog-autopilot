"""Leva para o site de aluguel os dados do Google (Search Console e Analytics) que alimentam a pagina /stats do cliente."""
from __future__ import annotations

from datetime import datetime

from . import ga4, llm, seo_data
from .config import Blog
from .wordpress import WordPress


def _cpc_palavras(blog: Blog, queries: list[str]) -> dict:
    """CPC (R$) de cada palavra: dado real do Google Ads (DataForSEO) quando houver; senao estimativa do mercado feita pela IA e guardada em cache."""
    from .storage import read_json, write_json
    from .storage import read_json as _rj
    # O Planejador do Google Ads devolve o CPC na moeda da busca (reais, no Brasil): cambio 1. Ajustavel em preferencias.json ("cpc_cambio").
    cambio = float(_rj(blog.data_dir / "preferencias.json", {}).get("cpc_cambio") or 1)
    out: dict = {}
    try:
        from .relatorio_aluguel import _cpcs
        for q, v in _cpcs(blog, queries).items():
            if v > 0:
                out[q] = {"cpc": round(v * cambio, 2), "fonte": "google_ads"}
    except Exception:  # noqa: BLE001
        pass
    arq = blog.data_dir / "cpc_estimado.json"
    cache = read_json(arq, {})
    faltam = [q for q in queries if q not in out and q not in cache]
    if faltam:
        try:
            lead = (read_json(blog.data_dir / "preferencias.json", {}).get("lead") or {})
            esq = {"type": "object", "properties": {"itens": {"type": "array", "items": {"type": "object", "properties": {"palavra": {"type": "string"}, "cpc_reais": {"type": "number"}}, "required": ["palavra", "cpc_reais"]}}}, "required": ["itens"]}
            d = llm.structured(
                f"Servico: {lead.get('servico') or blog.get('niche') or 'servico local'}; cidade: {lead.get('cidade') or ''}; pais: {blog.country}. "
                "Estime o custo medio por clique (CPC) no Google Ads, em reais (R$), de cada palavra abaixo para essa cidade. "
                "Use valores realistas de mercado (servicos de urgencia costumam custar entre R$ 3 e R$ 15 por clique; buscas informativas custam menos). "
                "Devolva uma linha por palavra, com a palavra exatamente igual a enviada.\n" + "\n".join(faltam),
                esq, model=blog.model, max_tokens=2500, tag="cpc-estimado")
            for it in d.get("itens", []):
                if it.get("palavra") in faltam and 0 < float(it.get("cpc_reais") or 0) < 200:
                    cache[it["palavra"]] = round(float(it["cpc_reais"]), 2)
            write_json(arq, cache)
        except Exception:  # noqa: BLE001
            pass
    for q in queries:
        if q not in out and cache.get(q):
            out[q] = {"cpc": float(cache[q]), "fonte": "estimativa"}
    return out


def sincronizar(blog: Blog) -> list[str]:
    msgs: list[str] = []
    snap: dict = {"atualizado": datetime.now().isoformat(timespec="seconds"), "gsc": {}, "ga": {}}
    svc = seo_data._gsc()
    prop = blog.get("gsc_property")
    if svc and prop:
        try:
            snap["gsc"] = {
                "queries": sorted(seo_data._gsc_query(svc, prop, ["query"], days=90, limit=150, fresco=True), key=lambda x: -x["cliques"])[:60],
                "paginas": sorted(seo_data._gsc_query(svc, prop, ["page"], days=90, limit=100, fresco=True), key=lambda x: -x["cliques"])[:40],
                "pagina_query": [{"page": x["page"], "query": x["query"], "cliques": x["cliques"], "impressoes": x["impressoes"]}
                                 for x in seo_data._gsc_query(svc, prop, ["page", "query"], days=90, limit=600, fresco=True)],
                "dia": seo_data._gsc_query(svc, prop, ["date"], days=90, limit=100, fresco=True),
            }
            try:  # detalhe por hora (o mesmo da tela "24 horas" do Search Console)
                snap["gsc"]["hora"] = [{"h": x["HOUR"], "cliques": x["cliques"], "impressoes": x["impressoes"]}
                                       for x in seo_data._gsc_query(svc, prop, ["HOUR"], days=3, limit=100, fresco=True, horario=True)]
                snap["gsc"]["queries_24h"] = sorted(seo_data._gsc_query(svc, prop, ["query"], days=2, limit=100, fresco=True), key=lambda x: -x["cliques"])[:30]
                msgs.append(f"Search Console por hora: {sum(x['cliques'] for x in snap['gsc']['hora'])} cliques em {len(snap['gsc']['hora'])} horas")
            except Exception as e:  # noqa: BLE001
                msgs.append(f"Search Console por hora indisponivel: {str(e)[:150]}")
            msgs.append(f"Search Console: {len(snap['gsc']['queries'])} palavras, {len(snap['gsc']['paginas'])} paginas")
        except Exception as e:  # noqa: BLE001
            msgs.append(f"Search Console sem dados: {str(e)[:150]}")
    else:
        msgs.append("Search Console nao configurado para este site")
    try:
        g = ga4.relatorio(blog, 28)
        if g and not g.get("erro"):
            snap["ga"] = g
            msgs.append(f"Analytics: {g.get('sessoes', 0)} sessoes em {g.get('periodo_dias')} dias")
        elif g.get("erro"):
            msgs.append(g["erro"][:150])
    except Exception as e:  # noqa: BLE001
        msgs.append(f"Analytics sem dados: {str(e)[:150]}")
    top = [x["query"] for x in (snap["gsc"].get("queries") or [])[:25]]
    if top:
        cp = _cpc_palavras(blog, top)
        if cp:
            snap["cpc_kw"] = cp
            vals = [v["cpc"] for v in cp.values() if v["cpc"] > 0]
            if vals:
                snap["cpc"] = round(sum(vals) / len(vals), 2)
            msgs.append("amostra CPC: " + ", ".join(f"{k}={v['cpc']}" for k, v in list(cp.items())[:3]))
            msgs.append(f"CPC por palavra: {sum(1 for v in cp.values() if v['fonte'] == 'google_ads')} do Google Ads, {sum(1 for v in cp.values() if v['fonte'] != 'google_ads')} estimados")
    g = snap.get("gsc") or {}
    if g.get("dia") or g.get("hora"):  # copia leve dos dados recentes (inclui hoje) para o Painel mostrar os mesmos cliques do Search Console
        from .storage import write_json as _wj
        _wj(blog.data_dir / "gsc_recente.json", {"atualizado": snap["atualizado"],
            "dia": [{"date": x["date"], "cliques": x["cliques"], "impressoes": x["impressoes"]} for x in g.get("dia", [])],
            "hora": g.get("hora", []), "queries_24h": g.get("queries_24h", [])})
    r = WordPress(blog).session.post(f"{blog.url}/wp-json/autopilot/v1/stats-dados", json=snap, timeout=90)
    msgs.append("dados enviados para /stats" if r.ok else f"falha ao enviar ({r.status_code}): atualize o plugin")
    try:  # confere o que o site guardou
        g = WordPress(blog).session.get(f"{blog.url}/wp-json/autopilot/v1/stats-dados", timeout=60).json()
        sn = g.get("snap") or {}
        ck = sn.get("cpc_kw")
        cf = g.get("cfg") or {}
        msgs.append("conferencia cfg: " + ", ".join(f"{k}={cf.get(k)}" for k in ("cpc", "cpc_padrao", "mensalidade", "ticket", "gestor", "inicio")) + f"; cpc_kw manual: {cf.get('cpc_kw')}")
        qs = ((sn.get("gsc") or {}).get("queries") or [])[:6]
        msgs.append("conferencia palavras: " + " | ".join(f"{x.get('query')}: cliques {x.get('cliques')} cpc_kw={(ck or {}).get(x.get('query'))}" for x in qs))
        msgs.append(f"conferencia: cpc_kw guardado = {type(ck).__name__} com {len(ck) if ck else 0} itens; cpc medio {sn.get('cpc')}; 1a palavra do GSC: {((sn.get('gsc') or {}).get('queries') or [{}])[0].get('query')!r}")
    except Exception as e:  # noqa: BLE001
        msgs.append(f"conferencia falhou: {str(e)[:100]}")
    return msgs


def definir_acesso(blog: Blog, kw: str) -> list[str]:
    """kw = 'usuario|senha|mensalidade|ticket' (mensalidade e ticket opcionais; mensalidade e o valor pago pelo cliente, para calcular o retorno)."""
    p = [x.strip() for x in (kw or "").split("|")]
    corpo: dict = {}
    if len(p) >= 2 and p[0] and p[1]:
        corpo.update({"usuario": p[0], "senha": p[1]})
        if p[0].lower() == "admin":
            corpo["papel"] = "admin"
    if len(p) >= 3 and p[2]:
        corpo["mensalidade"] = float(p[2].replace(",", "."))
    if len(p) >= 4 and p[3]:
        corpo["ticket"] = float(p[3].replace(",", "."))
    if len(p) >= 5 and p[4]:
        corpo["margem"] = float(p[4].replace(",", "."))
    if not corpo:
        return ["use: usuario|senha[|mensalidade|ticket]"]
    r = WordPress(blog).session.post(f"{blog.url}/wp-json/autopilot/v1/crm-acesso", json=corpo, timeout=60)
    if not r.ok:
        return [f"falhou ({r.status_code}): atualize o plugin"]
    return [f"acesso definido: usuario {r.json().get('usuario')} (senha guardada so em formato protegido)", f"{blog.url}/crm/  e  {blog.url}/stats/"]
