"""Novidades do dia de cada site (sem IA, so comparacao de dados): cliques e impressoes no Google e no Bing,
paginas que apareceram ou ganharam o primeiro clique, e paginas que entraram no Google.

Guarda o estado anterior em data/<blog>/novidades_estado.json e escreve data/<blog>/novidades.json
({data, itens: [...]}) so com o que MUDOU desde a ultima vez. A tarefa agendada do Claude le esses arquivos
e manda o resumo (com notificacao no celular).
"""
from __future__ import annotations

from datetime import date, datetime, timedelta

from .storage import read_json, write_json


def _soma(linhas, de: str, ate: str, i: int) -> int:
    return int(sum(r[i] for r in linhas if de <= r[0] <= ate))


def calcular(blog) -> list[str]:
    d = blog.data_dir
    est = read_json(d / "novidades_estado.json", {})
    itens: list[str] = []
    novo: dict = {}
    nome = blog.url.replace("https://", "").rstrip("/")

    # Google (Search Console): ultimos 7 dias com dados x 7 anteriores
    g = read_json(d / "gsc_diario.json", {})
    tot = g.get("total") or []
    if tot:
        fim = max(r[0] for r in tot)
        f = date.fromisoformat(fim)
        a7, p7, p14 = fim, (f - timedelta(days=6)).isoformat(), (f - timedelta(days=13)).isoformat()
        ant_fim = (f - timedelta(days=7)).isoformat()
        c7, i7 = _soma(tot, p7, a7, 1), _soma(tot, p7, a7, 2)
        c_ant, i_ant = _soma(tot, p14, ant_fim, 1), _soma(tot, p14, ant_fim, 2)
        novo["gsc"] = {"ate": fim, "cliques7": c7, "impr7": i7}
        if est.get("gsc", {}).get("ate") != fim and (c7 or i7 or c_ant or i_ant):
            if c7 != c_ant or abs(i7 - i_ant) >= max(10, i_ant * 0.2):
                itens.append(f"Google: {c7} cliques e {i7} impressões nos 7 dias até {f.strftime('%d/%m')} "
                             f"(semana anterior: {c_ant} cliques e {i_ant} impressões).")
        # paginas: primeira impressao e primeiro clique
        pags = g.get("paginas") or []
        com_impr, com_clique = set(), set()
        for di, pi, cl, im, _ in g.get("pag") or []:
            if pi < len(pags):
                if im:
                    com_impr.add(pags[pi])
                if cl:
                    com_clique.add(pags[pi])
        novo["paginas_impr"], novo["paginas_clique"] = sorted(com_impr), sorted(com_clique)
        if "paginas_impr" in est:
            for u in sorted(com_clique - set(est.get("paginas_clique", []))):
                itens.append(f"Primeiro clique no Google: {u}")
            novas = sorted(com_impr - set(est.get("paginas_impr", [])))
            if novas:
                itens.append(f"{len(novas)} página(s) começaram a aparecer no Google: " + ", ".join(novas[:5])
                             + (" …" if len(novas) > 5 else ""))

    # Bing
    b = read_json(d / "bing.json", {})
    serie = b.get("serie") or []
    if serie:
        ult = serie[-7:]
        cb, ib = sum(x.get("cliques", 0) for x in ult), sum(x.get("impressoes", 0) for x in ult)
        novo["bing"] = {"ate": serie[-1].get("data"), "cliques7": cb, "impr7": ib}
        ant = est.get("bing", {})
        if ant and ant.get("ate") != novo["bing"]["ate"] and (cb != ant.get("cliques7") or abs(ib - ant.get("impr7", 0)) >= 10):
            itens.append(f"Bing: {cb} cliques e {ib} impressões nos últimos 7 dias (antes: {ant.get('cliques7', 0)} e {ant.get('impr7', 0)}).")

    # Indexacao
    ix = read_json(d / "indexacao_auto.json", {})
    if "pendentes" in ix:
        pend = set(ix.get("pendentes") or [])
        novo["fora"] = sorted(pend)
        if "fora" in est:
            entraram = sorted(set(est["fora"]) - pend)
            if entraram:
                itens.append(f"{len(entraram)} página(s) entraram no Google: " + ", ".join(entraram[:5]) + (" …" if len(entraram) > 5 else ""))
            if len(pend) != len(est["fora"]):
                itens.append(f"Páginas ainda fora do Google: {len(pend)} (antes {len(est['fora'])}).")

    write_json(d / "novidades_estado.json", {**est, **novo, "atualizado": datetime.now().isoformat(timespec="seconds")})
    out = {"site": nome, "data": datetime.now().isoformat(timespec="seconds"), "itens": itens}
    hist = read_json(d / "novidades.json", {}).get("historico", [])
    if itens:
        hist = ([{"data": out["data"], "itens": itens}] + hist)[:60]
    write_json(d / "novidades.json", {**out, "historico": hist})
    return itens
