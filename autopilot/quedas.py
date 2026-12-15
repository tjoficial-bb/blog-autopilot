"""Alerta de conteudo que perdeu posicao e de oportunidades (posicao 4-15) no Google.
Le data/<site>/posicoes.json (historico de posicao de cada artigo) e grava data/<site>/quedas.json:
  quedas: artigos que pioraram 3+ posicoes (ou sairam do top 30) contra a melhor posicao dos ultimos 21 dias
  oportunidades: artigos nas posicoes 4-15 (um empurrao leva ao topo)
O refresh.py reescreve primeiro os artigos desta lista (nada de gastar a atualizacao em quem ja vai bem)."""
from __future__ import annotations

from datetime import date, timedelta

from .storage import read_json, registrar, write_json


def _n(u: str) -> str:
    return (u or "").split("#")[0].split("?")[0].rstrip("/").lower()


def analisar(blog) -> list[str]:
    est = read_json(blog.data_dir / "posicoes.json", {})
    corte = (date.today() - timedelta(days=21)).isoformat()
    quedas, oport = [], []
    for u, d in est.items():
        hist = [(h[0], h[1]) for h in (d.get("hist") or []) if len(h) == 2]
        if not hist:
            continue
        atual = hist[-1][1]
        recentes = [p for dt, p in hist[:-1] if dt >= corte and p]
        melhor = min(recentes) if recentes else None
        item = {"url": u, "kw": d.get("kw"), "pos": atual, "melhor_21d": melhor}
        if melhor and (atual is None or atual - melhor >= 3):
            quedas.append(item)
        elif atual and 4 <= atual <= 15:
            oport.append(item)
    quedas.sort(key=lambda x: -((x["pos"] or 40) - (x["melhor_21d"] or 0)))
    oport.sort(key=lambda x: x["pos"])
    ant = read_json(blog.data_dir / "quedas.json", {})
    write_json(blog.data_dir / "quedas.json", {"data": date.today().isoformat(), "quedas": quedas[:30], "oportunidades": oport[:30]})
    novas = [q for q in quedas if _n(q["url"]) not in {_n(x["url"]) for x in ant.get("quedas", [])}]
    if novas:
        registrar(blog.data_dir, "queda de posicao", f"{len(novas)} artigo(s) perderam posicao no Google", blog.url,
                  [f"{q['kw']}: de {q['melhor_21d']} para {q['pos'] or 'fora do top 30'}" for q in novas[:10]])
    return [f"quedas: {len(quedas)} em queda, {len(oport)} em oportunidade (4-15)"]


def prioridade(blog) -> dict[str, int]:
    """url normalizada -> prioridade (2 = caiu, 1 = oportunidade) para o refresh."""
    q = read_json(blog.data_dir / "quedas.json", {})
    out = {_n(x["url"]): 1 for x in q.get("oportunidades", [])}
    out.update({_n(x["url"]): 2 for x in q.get("quedas", [])})
    return out
