"""Mede o que mudou depois dos titulos novos (Search Console, dia a dia, por pagina) e corrige sozinho.

Para cada post mexido por 'titulos-cliques': compara 14 dias antes x 14 dias depois (pulando 2 dias de adaptacao).
- melhorou: CTR subiu 10% ou mais  -> mantem
- piorou: CTR caiu 25% ou mais, com 150+ impressoes depois e a posicao nao piorou mais de 2 -> volta ao titulo antigo
- sem dados: poucas impressoes -> espera / nao conclui
Grava data/<blog>/impacto.json (o painel e o resumo semanal leem).
"""
from __future__ import annotations

from datetime import date, datetime, timedelta

from .config import Blog
from .storage import read_json, registrar, write_json


def _janela(g: dict, pagina: str, ini: date, fim: date) -> tuple[int, int, float]:
    datas = g.get("datas") or []
    pags = g.get("paginas") or []
    if pagina not in pags:
        return 0, 0, 0.0
    pi = pags.index(pagina)
    a, b = str(ini), str(fim)
    cl = im = 0
    pos = 0.0
    for di, p, c, i, pp in g.get("pag") or []:
        if p == pi and a <= datas[di] <= b:
            cl += c
            im += i
            pos += pp
    return cl, im, (pos / im if im else 0.0)


def avaliar(blog: Blog, reverter: bool = True) -> dict:
    ch = read_json(blog.data_dir / "titulos_cliques.json", {})
    g = read_json(blog.data_dir / "gsc_diario.json", {})
    if not ch or not g.get("pag"):
        return {}
    hoje = date.today()
    ultimo = date.fromisoformat(g.get("ultimo_dia") or str(hoje))
    antes_dados = read_json(blog.data_dir / "impacto.json", {}).get("itens", {})
    itens, rev = {}, []
    for pid, e in ch.items():
        d0 = datetime.fromisoformat(e["quando"]).date()
        url = e["url"]
        ant = antes_dados.get(pid, {})
        if ant.get("estado") == "revertido":
            itens[pid] = ant
            continue
        a_ini, a_fim = d0 - timedelta(days=14), d0 - timedelta(days=1)
        d_ini, d_fim = d0 + timedelta(days=3), d0 + timedelta(days=16)
        if ultimo < d_fim:
            itens[pid] = {"url": url, "estado": "aguardando", "avalia_em": str(d_fim + timedelta(days=1))}
            continue
        c1, i1, p1 = _janela(g, url, a_ini, a_fim)
        c2, i2, p2 = _janela(g, url, d_ini, d_fim)
        ctr1, ctr2 = (c1 / i1 if i1 else 0), (c2 / i2 if i2 else 0)
        est = "sem dados"
        if i1 + i2 >= 60:
            if ctr1 > 0 and ctr2 >= ctr1 * 1.10:
                est = "melhorou"
            elif i2 >= 150 and ctr1 > 0 and ctr2 <= ctr1 * 0.75 and (p2 - p1) <= 2:
                est = "piorou"
            else:
                est = "neutro"
        it = {"url": url, "estado": est, "antes": {"cliques": c1, "impressoes": i1, "ctr": round(ctr1 * 100, 2), "pos": round(p1, 1)},
              "depois": {"cliques": c2, "impressoes": i2, "ctr": round(ctr2 * 100, 2), "pos": round(p2, 1)}, "titulo": e.get("titulo")}
        if est == "piorou" and reverter:
            try:
                from .wordpress import WordPress
                WordPress(blog).update_post(int(pid), {"meta": {"rank_math_title": "", "rank_math_description": "",
                                                                "_yoast_wpseo_title": "", "_yoast_wpseo_metadesc": ""}})
                it["estado"] = "revertido"
                rev.append(url)
            except Exception as ex:  # noqa: BLE001
                it["erro"] = str(ex)[:100]
        itens[pid] = it
    cont = {k: sum(1 for v in itens.values() if v["estado"] == k) for k in ("melhorou", "neutro", "piorou", "revertido", "sem dados", "aguardando")}
    av = [v for v in itens.values() if v.get("antes")]
    tot = {"ctr_antes": round(100 * sum(v["antes"]["cliques"] for v in av) / max(1, sum(v["antes"]["impressoes"] for v in av)), 2),
           "ctr_depois": round(100 * sum(v["depois"]["cliques"] for v in av) / max(1, sum(v["depois"]["impressoes"] for v in av)), 2),
           "avaliados": len(av)}
    out = {"atualizado": datetime.now().isoformat(timespec="minutes"), "resumo": {**cont, **tot}, "itens": itens}
    write_json(blog.data_dir / "impacto.json", out)
    if rev:
        registrar(blog.data_dir, "titulos revertidos", f"{len(rev)} posts voltaram ao titulo antigo (a taxa de cliques caiu depois da mudanca)", blog.url, rev[:10])
    return out
