"""Leva para o site de aluguel os dados do Google (Search Console e Analytics) que alimentam a pagina /stats do cliente."""
from __future__ import annotations

from datetime import datetime

from . import ga4, seo_data
from .config import Blog
from .wordpress import WordPress


def sincronizar(blog: Blog) -> list[str]:
    msgs: list[str] = []
    snap: dict = {"atualizado": datetime.now().isoformat(timespec="seconds"), "gsc": {}, "ga": {}}
    svc = seo_data._gsc()
    prop = blog.get("gsc_property")
    if svc and prop:
        try:
            snap["gsc"] = {
                "queries": sorted(seo_data._gsc_query(svc, prop, ["query"], days=90, limit=150), key=lambda x: -x["cliques"])[:60],
                "paginas": sorted(seo_data._gsc_query(svc, prop, ["page"], days=90, limit=100), key=lambda x: -x["cliques"])[:40],
                "pagina_query": [{"page": x["page"], "query": x["query"], "cliques": x["cliques"], "impressoes": x["impressoes"]}
                                 for x in seo_data._gsc_query(svc, prop, ["page", "query"], days=90, limit=600)],
                "dia": seo_data._gsc_query(svc, prop, ["date"], days=90, limit=100),
            }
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
    try:  # CPC real do Google Ads (DataForSEO), em reais; sem ele o painel usa a estimativa do site
        from .relatorio_aluguel import _cpcs
        top = [x["query"] for x in (snap["gsc"].get("queries") or [])[:15]]
        cp = {k: v for k, v in _cpcs(blog, top).items() if v > 0}
        if cp:
            snap["cpc"] = round(sum(cp.values()) / len(cp) * 5.5, 2)  # DataForSEO devolve dolar
            msgs.append(f"CPC medio estimado: R$ {snap['cpc']}")
    except Exception:  # noqa: BLE001
        pass
    r = WordPress(blog).session.post(f"{blog.url}/wp-json/autopilot/v1/stats-dados", json=snap, timeout=90)
    msgs.append("dados enviados para /stats" if r.ok else f"falha ao enviar ({r.status_code}): atualize o plugin")
    return msgs


def definir_acesso(blog: Blog, kw: str) -> list[str]:
    """kw = 'usuario|senha|mensalidade|ticket' (mensalidade e ticket opcionais; mensalidade e o valor pago pelo cliente, para calcular o retorno)."""
    p = [x.strip() for x in (kw or "").split("|")]
    corpo: dict = {}
    if len(p) >= 2 and p[0] and p[1]:
        corpo.update({"usuario": p[0], "senha": p[1]})
    if len(p) >= 3 and p[2]:
        corpo["mensalidade"] = float(p[2].replace(",", "."))
    if len(p) >= 4 and p[3]:
        corpo["ticket"] = float(p[3].replace(",", "."))
    if not corpo:
        return ["use: usuario|senha[|mensalidade|ticket]"]
    r = WordPress(blog).session.post(f"{blog.url}/wp-json/autopilot/v1/crm-acesso", json=corpo, timeout=60)
    if not r.ok:
        return [f"falhou ({r.status_code}): atualize o plugin"]
    return [f"acesso definido: usuario {r.json().get('usuario')} (senha guardada so em formato protegido)", f"{blog.url}/crm/  e  {blog.url}/stats/"]
