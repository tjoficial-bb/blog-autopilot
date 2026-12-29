"""Reforco dos posts que o Google leu mas NAO indexou ("Crawled - currently not indexed").

Esse estado pode querer dizer conteudo fraco, curto ou parecido com outro. So reescreve posts curtos (<2.000 palavras);
os longos recebem links internos (no site de cachorros, posts indexados tem 4x mais links recebidos). Reavisar o Google nao resolve:
o post e reescrito/aprofundado (mesmo fluxo de atualizacao, com a trava de qualidade) mantendo a URL, e o Google
volta a olhar quando o robo passa de novo (sitemap com data nova + IndexNow). Poucos por dia, os mais antigos primeiro.
"""
from __future__ import annotations

from datetime import datetime, timedelta

from .config import Blog
from .storage import read_json, registrar, write_json

ESTADOS = ("crawled - currently not indexed",)


def _n(u: str) -> str:
    return (u or "").split("#")[0].split("?")[0].rstrip("/").lower()


def candidatos(blog: Blog) -> list[str]:
    seo = read_json(blog.data_dir / "seo.json", {})
    insp = (seo.get("indexacao") or {}).get("inspecao") or []
    est = read_json(blog.data_dir / "indexacao_auto.json", {})
    feitos = est.get("reforcados") or {}
    limite = (datetime.now() - timedelta(days=60)).strftime("%Y-%m-%d")
    datas = {_n(p.get("url")): p.get("data") or "" for p in seo.get("posts") or []}
    palavras = {_n(p.get("url")): int(p.get("palavras") or 0) for p in seo.get("posts") or []}
    recente = (datetime.now() - timedelta(days=14)).strftime("%Y-%m-%d")
    out = []
    for i in insp:
        if str(i.get("estado") or "").lower() not in ESTADOS:
            continue
        n = _n(i["url"])
        if (feitos.get(n) or "") >= limite or (datas.get(n) or "") >= recente:
            continue
        # texto longo (acima de 2.000 palavras) nao e o problema: o remedio e link interno (links_internos), nao reescrever
        if palavras.get(n, 0) >= 2000:
            continue
        out.append((datas.get(n) or "", i["url"]))
    return [u for _, u in sorted(out)]


def run(blog: Blog, quantos: int = 2, forcar: bool = False) -> list[str]:
    from .refresh import refresh_one
    est_path = blog.data_dir / "indexacao_auto.json"
    est = read_json(est_path, {})
    hoje = datetime.now().strftime("%Y-%m-%d")
    if est.get("reforco_em") == hoje and not forcar:
        return ["reforco de indexacao: ja rodou hoje"]
    msgs, feitos = [], est.get("reforcados") or {}
    cand = candidatos(blog)
    if not cand:
        est["reforco_em"] = hoje
        write_json(est_path, est)
        return ["reforco de indexacao: nenhum post rastreado-e-nao-indexado para reforcar"]
    ok = 0
    for u in cand[:quantos]:
        try:
            rep = refresh_one(blog, post_url=u, publicar=True)
            feitos[_n(u)] = hoje
            ok += 1
            msgs.append(f"reescrito {u} ({rep.get('words')} palavras)")
        except Exception as e:  # noqa: BLE001
            msgs.append(f"erro em {u}: {str(e)[:120]}")
    est.update({"reforco_em": hoje, "reforcados": feitos})
    write_json(est_path, est)
    if ok:
        registrar(blog.data_dir, "reforco de indexacao", f"{ok} posts rastreados e nao indexados foram aprofundados", blog.url, msgs)
        try:
            from . import seo_data
            seo_data.enviar_sitemap(blog)
        except Exception:  # noqa: BLE001
            pass
    return [f"reforco de indexacao: {len(cand)} candidatos, {ok} reforcados"] + msgs
