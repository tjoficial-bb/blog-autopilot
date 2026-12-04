"""Automacoes do dia a dia, ligadas nos Ajustes (todas vem ligadas):

- indexacao_auto: posts que o Google ainda nao indexou -> reenvia o sitemap, avisa o Bing (SubmitUrlBatch) e o
  IndexNow, e (1x por semana) poe links para eles nos posts que ja estao no Google.
- acoes_auto: calcula a acao de cada artigo (melhorar para subir, titulo sem cliques, conteudo recusado pelo Google,
  nota baixa) e melhora 1 artigo por dia, o mais importante primeiro.
- conteudo_auto: toda segunda poe na fila os produtos sem artigo e as palavras sem artigo (concorrentes e Google);
  o diario escreve e publica sozinho.
"""
from __future__ import annotations

import re
from datetime import datetime, timedelta
from typing import Any

from .config import Blog
from .storage import log, read_json, registrar, write_json


def _prefs(blog: Blog) -> dict:
    from .pipeline import preferencias
    return preferencias(blog)


def _on(p: dict, k: str) -> bool:
    return p.get(k) is not False


def _n(u: str) -> str:
    return (u or "").split("#")[0].split("?")[0].rstrip("/").lower()


# ---------------- indexacao ----------------
def indexar_pendentes(blog: Blog, forcar_links: bool = False) -> list[str]:
    from . import bing, seo_data
    from .wordpress import WordPress
    seo = read_json(blog.data_dir / "seo.json", {})
    insp = (seo.get("indexacao") or {}).get("inspecao") or []
    ok = {_n(i["url"]) for i in insp if i.get("veredito") == "PASS"}
    posts = [p.get("url") for p in seo.get("posts") or [] if p.get("url") and "?p=" not in p.get("url")]
    pend = [u for u in posts if _n(u) not in ok]
    est_path = blog.data_dir / "indexacao_auto.json"
    est = read_json(est_path, {})
    hoje = datetime.now().strftime("%Y-%m-%d")
    if not pend:
        est.update({"atualizado": hoje, "pendentes": []})
        write_json(est_path, est)
        return ["Todos os posts verificados estao indexados no Google"]
    feitos = []
    try:
        feitos += seo_data.enviar_sitemap(blog)
    except Exception as e:  # noqa: BLE001
        feitos.append(f"sitemap: {str(e)[:120]}")
    if bing.enabled():
        try:
            feitos.append(bing.enviar_urls(blog, pend))
        except Exception as e:  # noqa: BLE001
            feitos.append(f"Bing: {str(e)[:120]}")
    try:
        r = WordPress(blog).session.post(f"{blog.url}/wp-json/autopilot/v1/indexnow", json={"urls": pend}, timeout=60)
        feitos.append(f"IndexNow: {len(pend)} enderecos" if r.ok else "IndexNow falhou")
    except Exception as e:  # noqa: BLE001
        feitos.append(f"IndexNow: {str(e)[:100]}")
    # links a partir dos posts ja indexados: o jeito que mais ajuda o Google a achar e indexar (1x por semana)
    ult = est.get("links_em") or ""
    if ok and (forcar_links or ult < (datetime.now() - timedelta(days=7)).strftime("%Y-%m-%d")):
        try:
            from . import links_internos
            r = links_internos.run(blog)
            feitos.append(f"links internos: {len(r)} posts indexados agora apontam para os novos")
            est["links_em"] = hoje
        except Exception as e:  # noqa: BLE001
            feitos.append(f"links internos: {str(e)[:120]}")
    hist = est.get("pedidos") or {}
    for u in pend:
        hist.setdefault(u, [])
        if hoje not in hist[u]:
            hist[u] = (hist[u] + [hoje])[-10:]
    est.update({"atualizado": hoje, "pendentes": pend, "pedidos": hist, "ultimo": feitos})
    write_json(est_path, est)
    registrar(blog.data_dir, "indexacao pedida", f"{len(pend)} posts ainda fora do Google: avisos enviados", blog.url, feitos)
    return feitos


# ---------------- acoes por artigo ----------------
def calcular_acoes(blog: Blog) -> list[dict[str, Any]]:
    """Mesma logica da aba Artigos do painel, do lado do sistema. Devolve a lista em ordem de prioridade."""
    seo = read_json(blog.data_dir / "seo.json", {})
    hist = read_json(blog.data_dir / "history.json", [])
    nota = {_n(h.get("url") or ""): float(h["neuron_score"]) for h in hist
            if h.get("url") and str(h.get("neuron_score") or "").replace(".", "", 1).isdigit()}
    criado = {_n(h.get("url") or ""): str(h.get("created_at") or "") for h in hist if h.get("url")}
    insp = {_n(i["url"]): i for i in (seo.get("indexacao") or {}).get("inspecao") or []}
    pags = {_n(p.get("page") or p.get("url") or ""): p for p in seo.get("paginas") or []}
    melhor: dict[str, dict] = {}
    for p in seo.get("palavras") or []:
        u = _n(p.get("url") or "")
        if u and (u not in melhor or (p.get("impressoes") or 0) > (melhor[u].get("impressoes") or 0)):
            melhor[u] = p
    limite = (datetime.now() - timedelta(days=21)).isoformat()
    out = []
    for post in seo.get("posts") or []:
        u = _n(post.get("url") or "")
        if not u or criado.get(u, "") >= limite:  # post novo: o Google ainda esta avaliando
            continue
        i, pg, kw = insp.get(u) or {}, pags.get(u) or {}, melhor.get(u) or {}
        motivos, peso = [], 0.0
        if i and i.get("veredito") != "PASS" and re.search(r"crawled", str(i.get("estado")), re.I):
            motivos.append("o Google leu e não indexou: conteúdo mais completo")
            peso += 50
        pos = kw.get("posicao") or 0
        if 3 < pos <= 20:
            motivos.append(f"posição {round(pos)} para '{kw.get('keyword')}': melhorar para o top 3")
            peso += (kw.get("impressoes") or 0) / max(pos, 1) + 20
        if (pg.get("impressoes") or 0) >= 100 and not pg.get("cliques"):
            motivos.append("muitas impressões e nenhum clique: título e descrição mais atraentes")
            peso += 30
        if u in nota and nota[u] < 70:
            motivos.append(f"nota {round(nota[u])}: melhorar o texto")
            peso += 10
        if motivos:
            out.append({"url": post["url"], "titulo": post.get("titulo"), "motivos": motivos, "peso": round(peso, 1), "tipo": "melhorar"})
    return sorted(out, key=lambda x: -x["peso"])


def aplicar_acoes(blog: Blog, max_por_dia: int = 1) -> list[str]:
    from .refresh import refresh_one
    p = _prefs(blog)
    est_path = blog.data_dir / "acoes.json"
    est = read_json(est_path, {})
    acoes = calcular_acoes(blog)
    feitas = est.get("feitas") or {}
    hoje = datetime.now().strftime("%Y-%m-%d")
    # nao mexe de novo no mesmo post por 30 dias
    rec = (datetime.now() - timedelta(days=30)).strftime("%Y-%m-%d")
    fila = [a for a in acoes if (feitas.get(a["url"]) or "") < rec]
    msgs = []
    n_hoje = sum(1 for d in feitas.values() if d == hoje)
    if _on(p, "acoes_auto"):
        for a in fila[: max(0, int(p.get("melhorias_por_dia", max_por_dia)) - n_hoje)]:
            try:
                rep = refresh_one(blog, a["url"])
                feitas[a["url"]] = hoje
                msgs.append(f"melhorado: {a['titulo']} ({'; '.join(a['motivos'])})")
                registrar(blog.data_dir, "melhoria automatica", f"{a['titulo']}", a["url"], a["motivos"] + [f"rascunho/post {rep.get('wp_id')}"])
            except Exception as e:  # noqa: BLE001
                feitas[a["url"]] = hoje  # nao insiste no mesmo erro todo dia
                msgs.append(f"nao consegui melhorar {a['url']}: {str(e)[:120]}")
                log(blog.data_dir, f"acoes auto {a['url']}: {e}")
    est.update({"atualizado": datetime.now().isoformat(timespec="seconds"), "fila": fila[:50], "feitas": feitas, "ultimo": msgs})
    write_json(est_path, est)
    return msgs or [f"{len(fila)} artigos com ação na fila (1 por dia)" if _on(p, "acoes_auto") else "ações automáticas desligadas"]


# ---------------- conteudo ----------------
def _cobertas(blog: Blog) -> set[str]:
    hist = read_json(blog.data_dir / "history.json", [])
    fila = read_json(blog.data_dir / "queue.json", [])
    seo = read_json(blog.data_dir / "seo.json", {})
    ks = {str(h.get("keyword") or "").lower() for h in hist} | {str(q.get("keyword") or "").lower() for q in fila}
    ks |= {str(v.get("kw") or "").lower() for v in (seo.get("kw_principal") or {}).values()}
    return {k for k in ks if k}


def pendencias(blog: Blog) -> dict[str, Any]:
    """Produtos sem artigo e palavras sem artigo (para o painel e para a fila)."""
    hist = read_json(blog.data_dir / "history.json", [])
    com_artigo = {h.get("product") for h in hist if h.get("product")}
    try:
        prods = [{"id": p.id, "nome": p.name} for p in blog.products if p.id not in com_artigo]
    except Exception:  # noqa: BLE001
        prods = []
    cob = _cobertas(blog)
    palavras = []
    for g in (read_json(blog.data_dir / "concorrencia.json", {}).get("lacunas") or [])[:80]:
        if g["keyword"].lower() not in cob:
            palavras.append({"keyword": g["keyword"], "volume": g.get("volume"), "kd": g.get("kd"), "fonte": "concorrentes", "produto": g.get("produto")})
    seo = read_json(blog.data_dir / "seo.json", {})
    for p in seo.get("palavras") or []:  # o Google ja mostra o site para isso, mas nenhum post e sobre o tema
        k = str(p.get("keyword") or "").lower()
        if k and k not in cob and (p.get("impressoes") or 0) >= 30 and (p.get("posicao") or 0) > 15 and len(k.split()) >= 2:
            palavras.append({"keyword": p["keyword"], "volume": p.get("volume"), "kd": None, "fonte": "google", "impressoes": p.get("impressoes")})
    vistos, uniq = set(), []
    for w in palavras:
        if w["keyword"].lower() not in vistos:
            vistos.add(w["keyword"].lower())
            uniq.append(w)
    return {"produtos_sem_artigo": prods, "palavras_sem_artigo": uniq[:60]}


def encher_fila(blog: Blog, max_palavras: int = 8) -> list[str]:
    p = _prefs(blog)
    pend = pendencias(blog)
    msgs = []
    if not _on(p, "conteudo_auto"):
        write_json(blog.data_dir / "pendencias.json", {**pend, "atualizado": datetime.now().isoformat(timespec="seconds")})
        return ["conteúdo automático desligado"]
    from .areas import area
    if pend["produtos_sem_artigo"] and area(blog) != "aluguel":
        try:
            from .keywords import product_keywords
            novas = product_keywords(blog, per_product=1)
            msgs.append(f"{len(novas)} pautas de produtos sem artigo entraram na frente da fila")
        except Exception as e:  # noqa: BLE001
            msgs.append(f"produtos: {str(e)[:120]}")
    fila = read_json(blog.data_dir / "queue.json", [])
    agora = datetime.now().isoformat(timespec="seconds")
    novas = []
    for w in pend["palavras_sem_artigo"][:max_palavras]:
        novas.append({"keyword": w["keyword"], "secondary": [], "intent": "informational", "article_type": "guia",
                      "angle": "cobrir a busca melhor que os concorrentes", "priority": 2, "added_at": agora,
                      "origem": "palavra sem artigo (" + w["fonte"] + ")", **({"product_id": w["produto"]} if w.get("produto") else {})})
    if novas:
        write_json(blog.data_dir / "queue.json", fila + novas)
        msgs.append(f"{len(novas)} palavras sem artigo entraram na fila")
    write_json(blog.data_dir / "pendencias.json", {**pendencias(blog), "atualizado": agora, "ultimo": msgs})
    if msgs:
        registrar(blog.data_dir, "fila automática", "; ".join(msgs), blog.url, [n["keyword"] for n in novas])
    return msgs or ["nada novo para a fila"]
