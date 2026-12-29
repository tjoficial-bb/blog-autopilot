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


TODOS_OS_DIAS = list(range(7))
# tarefa -> (chave liga/desliga, chave antiga de fallback, dias padrao)
TAREFAS = {
    "palavras": ("palavras_auto", "conteudo_auto", [0]),
    "produtos": ("produtos_auto", "conteudo_auto", [0]),
    "melhorar": ("acoes_auto", None, TODOS_OS_DIAS),
    "indexar": ("indexacao_auto", None, TODOS_OS_DIAS),
    "reforcar": ("reforco_indexacao_auto", None, TODOS_OS_DIAS),
    "links": ("semanal_links", None, [0]),
    "temas": ("temas_auto", None, [0]),
    "velocidade": ("velocidade_auto", None, [0]),
    "concorrentes": ("concorrentes_auto", None, [0]),
}


def concorrentes_aluguel(blog: Blog, max_palavras: int = 3) -> list[str]:
    """Le o topo do Google na cidade para as palavras principais do site (as 3 de mais busca) e diz o que mudou."""
    from . import modelos_aluguel
    from .pipeline import preferencias
    lead = preferencias(blog).get("lead") or {}
    cidade = f"{lead.get('cidade', '')}, {lead.get('uf', '')}"
    fila = sorted(read_json(blog.data_dir / "queue.json", []), key=lambda x: -(x.get("volume") or 0))
    out = []
    for kw in [x["keyword"] for x in fila if x.get("keyword")][:max_palavras]:
        a = modelos_aluguel.analisar(blog, kw, cidade)
        ev = modelos_aluguel.evolucao(blog, kw)
        out.append(f"{kw}: minha posicao {a['minha_posicao'] or 'fora do top 10'}; " + ("; ".join(ev.get("mudancas", [])[:5]) or "sem mudanca no top 10"))
    return out


def ligada(p: dict, tarefa: str) -> bool:
    k, antiga, _ = TAREFAS[tarefa]
    if k in p:
        return p[k] is not False
    return p.get(antiga) is not False if antiga else True


def dias(p: dict, tarefa: str) -> list[int]:
    d = p.get(f"{tarefa}_dias")
    return [int(x) for x in d] if isinstance(d, list) else TAREFAS[tarefa][2]


def hoje_e_dia(p: dict, tarefa: str, hoje: int) -> bool:
    return ligada(p, tarefa) and hoje in dias(p, tarefa)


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
    dias_links = 2 if len(pend) > 20 else 7  # muitos posts fora do Google: renova os links internos a cada 2 dias
    if ok and (forcar_links or ult < (datetime.now() - timedelta(days=dias_links)).strftime("%Y-%m-%d")):
        try:
            from . import links_internos
            r = links_internos.run(blog)
            feitos.append(f"links internos: {len(r)} posts atualizados com links para posts relacionados")
            if r:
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


def aplicar_acoes(blog: Blog, max_por_dia: int = 1, forcar: bool = False) -> list[str]:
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
    if forcar or ligada(p, "melhorar"):
        qtd = max(1, min(15, int(p.get("melhorias_por_dia", max_por_dia))))
        for a in fila[: (max_por_dia if forcar else max(0, qtd - n_hoje))]:
            try:
                rep = refresh_one(blog, a["url"])
                feitas[a["url"]] = hoje
                msgs.append(f"melhorado: {a['titulo']} ({'; '.join(a['motivos'])})")
                registrar(blog.data_dir, "melhoria automatica", f"{a['titulo']}", a["url"], a["motivos"] + [f"rascunho/post {rep.get('wp_id')}"])
            except Exception as e:  # noqa: BLE001
                # erro: nao fica 30 dias sem tentar; tenta de novo em 3 dias (28 dias atras + 30 = 2 dias, usamos 27)
                feitas[a["url"]] = (datetime.now() - timedelta(days=27)).strftime("%Y-%m-%d")
                msgs.append(f"nao consegui melhorar {a['url']}: {str(e)[:120]}")
                log(blog.data_dir, f"acoes auto {a['url']}: {e}")
    est.update({"atualizado": datetime.now().isoformat(timespec="seconds"), "fila": fila[:50], "feitas": feitas, "ultimo": msgs})
    write_json(est_path, est)
    return msgs or [f"{len(fila)} artigos com ação na fila" if ligada(p, "melhorar") else "ações automáticas desligadas"]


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


def encher_fila(blog: Blog, max_palavras: int | None = None, palavras: bool = True, produtos: bool = True) -> list[str]:
    """Poe na fila as palavras e/ou os produtos sem artigo (chamado pelo agendamento do Piloto automatico ou pelo botao)."""
    p = _prefs(blog)
    pend = pendencias(blog)
    msgs = []
    from .areas import area
    if produtos and pend["produtos_sem_artigo"] and area(blog) != "aluguel":
        try:
            from .keywords import product_keywords
            novas_p = product_keywords(blog, per_product=1)
            msgs.append(f"{len(novas_p)} pautas de produtos sem artigo entraram na frente da fila")
        except Exception as e:  # noqa: BLE001
            msgs.append(f"produtos: {str(e)[:120]}")
    novas = []
    if palavras:
        qtd = max_palavras if max_palavras is not None else max(1, min(30, int(p.get("palavras_qtd", 8))))
        fila = read_json(blog.data_dir / "queue.json", [])
        agora = datetime.now().isoformat(timespec="seconds")
        for w in pendencias(blog)["palavras_sem_artigo"][:qtd]:
            novas.append({"keyword": w["keyword"], "secondary": [], "intent": "informational", "article_type": "guia",
                          "angle": "cobrir a busca melhor que os concorrentes", "priority": 2, "added_at": agora,
                          "origem": "palavra sem artigo (" + w["fonte"] + ")", **({"product_id": w["produto"]} if w.get("produto") else {})})
        if novas:
            write_json(blog.data_dir / "queue.json", fila + novas)
            msgs.append(f"{len(novas)} palavras sem artigo entraram na fila")
    write_json(blog.data_dir / "pendencias.json", {**pendencias(blog), "atualizado": datetime.now().isoformat(timespec="seconds"), "ultimo": msgs})
    if msgs:
        registrar(blog.data_dir, "fila automática", "; ".join(msgs), blog.url, [n["keyword"] for n in novas])
    return msgs or ["nada novo para a fila"]


def rodar_agenda(blog: Blog, hoje: int) -> list[str]:
    """Chamado pelo diario: roda cada automacao nos dias escolhidos no Piloto automatico."""
    p = _prefs(blog)
    out = []
    if hoje_e_dia(p, "indexar", hoje):
        out += ["indexação: " + m for m in indexar_pendentes(blog)]
    if hoje_e_dia(p, "reforcar", hoje) and p.get("tipo_site") != "aluguel":
        try:
            from . import reforco_indexacao
            out += ["reforco: " + m for m in reforco_indexacao.run(blog, quantos=int(p.get("reforco_por_dia") or 2))]
        except Exception as e:  # noqa: BLE001
            out.append(f"reforco: erro {str(e)[:150]}")
    if (p.get("lead") or {}).get("ativo"):  # site de aluguel: atualiza todo dia os dados do Google para a pagina /stats do cliente
        try:
            from . import stats_sync
            out += ["stats: " + m for m in stats_sync.sincronizar(blog)]
        except Exception as e:  # noqa: BLE001
            out.append(f"stats: {str(e)[:100]}")
    if hoje_e_dia(p, "palavras", hoje) or hoje_e_dia(p, "produtos", hoje):
        out += ["fila: " + m for m in encher_fila(blog, palavras=hoje_e_dia(p, "palavras", hoje), produtos=hoje_e_dia(p, "produtos", hoje))]
    else:  # mantem a lista do painel em dia
        write_json(blog.data_dir / "pendencias.json", {**pendencias(blog), "atualizado": datetime.now().isoformat(timespec="seconds")})
    if hoje_e_dia(p, "links", hoje):
        try:
            from . import saude_links
            o = saude_links.run(blog, consertar=p.get("consertar_links", True))
            r = o["resumo"]
            out.append(f"links: {r['links']} testados, {r['quebrados']} com problema, {r['consertados']} consertados, {r['precisam_de_voce']} precisam de você")
        except Exception as e:  # noqa: BLE001
            out.append(f"links: erro {str(e)[:150]}")
    if hoje_e_dia(p, "temas", hoje) and p.get("tipo_site") != "aluguel":
        try:
            out += ["temas: " + m for m in temas_auto(blog, int(p.get("temas_por_semana") or 2))]
        except Exception as e:  # noqa: BLE001
            out.append(f"temas: erro {str(e)[:150]}")
    if hoje_e_dia(p, "velocidade", hoje):
        try:
            out += ["velocidade: " + m for m in velocidade_auto(blog)]
        except Exception as e:  # noqa: BLE001
            out.append(f"velocidade: erro {str(e)[:150]}")
    if p.get("tipo_site") == "aluguel" and hoje_e_dia(p, "concorrentes", hoje):  # 1x por semana: quem esta no topo na cidade
        try:
            out += ["concorrentes: " + m for m in concorrentes_aluguel(blog)]
        except Exception as e:  # noqa: BLE001
            out.append(f"concorrentes: erro {str(e)[:150]}")
    if p.get("tipo_site") == "aluguel":  # buscas reais da cidade: paginas que faltam (semanal) e paginas que melhorar (diario)
        try:
            from . import aluguel as _alu, cobertura
            out.append("buscas da cidade: " + _alu.atualizar_ideias(blog))   # Google Ads por cidade, 1x por semana
            cobertura.calcular(blog)
            # pautas vindas da demanda real da cidade: repoe sempre que acabam (a fila geral pode ter outros temas)
            demanda = [q for q in read_json(blog.data_dir / "queue.json", []) if str(q.get("origem", "")).startswith("aluguel")]
            if hoje_e_dia(p, "palavras", hoje) and len(demanda) < 8:
                out += ["cobertura: " + m for m in cobertura.completar(blog)]
            if hoje_e_dia(p, "melhorar", hoje):
                out += ["cobertura: " + m for m in cobertura.enriquecer(blog, max_por_dia=1)]
        except Exception as e:  # noqa: BLE001
            out.append(f"cobertura: erro {str(e)[:150]}")
    try:  # prontidao para o AdSense (so consulta o site; as paginas obrigatorias sao criadas pelo botao do painel)
        from . import adsense_pronto
        r = adsense_pronto.check(blog)
        faltam = [i["rotulo"] for i in r["itens"] if not i["ok"]]
        out.append(f"adsense: {r['publicados']} de {r['meta']} artigos, {r['pct']}% dos requisitos" + (f"; falta: {'; '.join(faltam[:4])}" if faltam else "; pronto"))
    except Exception as e:  # noqa: BLE001
        out.append(f"adsense: erro {str(e)[:120]}")
    if hoje_e_dia(p, "melhorar", hoje):
        out += ["melhoria: " + m for m in aplicar_acoes(blog)]
    else:
        aplicar_acoes(blog, max_por_dia=0, forcar=True)  # so atualiza a lista
    return out


def temas_auto(blog: Blog, por_semana: int = 2) -> list[str]:
    """Aprova sozinho os melhores temas vizinhos (colados no nucleo primeiro, depois os de mais busca),
    marca como 'aprovado automatico' e ja abre as pautas. Se nao houver sugestao pendente, pede novas."""
    from . import temas
    from .keywords import expandir_nicho
    t = read_json(blog.data_dir / "temas.json", {})
    pend = [x for x in t.get("propostas", []) if x.get("status") == "proposta"]
    msgs = []
    if not pend:
        t = temas.propor(blog)
        pend = [x for x in t.get("propostas", []) if x.get("status") == "proposta"]
        msgs.append(f"{len(pend)} temas novos sugeridos")
    pend.sort(key=lambda x: (x.get("distancia", 2), -(x.get("buscas") or 0)))
    escolhidos = [x["categoria"] for x in pend[:max(0, por_semana)]]
    if not escolhidos:
        return msgs or ["nenhum tema novo"]
    temas.decidir(blog, escolhidos, "ativo", automatico=True)
    nichos = read_json(blog.data_dir / "nichos.json", [])
    for nc in nichos:
        if nc.get("feito") or nc.get("categoria") not in escolhidos:
            continue
        try:
            its = expandir_nicho(blog, nc["categoria"], nc["seeds"], int(nc.get("n", 8)), nc.get("descricao", ""))
            nc["feito"], nc["pautas"] = True, [i["keyword"] for i in its]
        except Exception as e:  # noqa: BLE001
            log(blog.data_dir, f"temas_auto {nc['categoria']}: {e}")
    write_json(blog.data_dir / "nichos.json", nichos)
    registrar(blog.data_dir, "tema aprovado automático", f"{len(escolhidos)} temas vizinhos ativados com pautas na fila", blog.url, escolhidos)
    return msgs + [f"aprovado automático: {', '.join(escolhidos)}"]


def velocidade_auto(blog: Blog) -> list[str]:
    """Mede no PageSpeed (inicio + 2 posts), liga no plugin as correcoes que resolvem o que ele apontou,
    confere se o site continua abrindo (senao desfaz) e grava o antes/depois em velocidade.json."""
    from . import saude_links
    from .wordpress import WordPress
    wp = WordPress(blog)
    try:
        posts = wp.session.get(f"{blog.url}/wp-json/wp/v2/posts", params={"per_page": 2, "_fields": "link"}, timeout=60).json()
    except Exception:  # noqa: BLE001
        posts = []
    res = [saude_links.velocidade(u) for u in [blog.url + "/"] + [p["link"] for p in posts if isinstance(p, dict)]]
    ant = read_json(blog.data_dir / "velocidade.json", {})
    aud = {}
    for v in res:
        for k, a in (v.get("auditorias") or {}).items():
            aud.setdefault(k, []).extend(a.get("itens") or [])
    flags, motivos = {}, []
    if "cache-insight" in aud or "uses-long-cache-ttl" in aud:
        flags["cache_estatico"] = True
        motivos.append("arquivos sem cache longo: cache de 1 ano para CSS, JS, fontes e imagens")
    js = [u for u in aud.get("render-blocking-insight", []) + aud.get("render-blocking-resources", []) if ".js" in u and "jquery" not in u]
    if js:
        flags["defer_js"] = True
        motivos.append(f"{len(set(js))} scripts travando a abertura: carregam depois (defer)")
    if any("gravatar.com" in u for us in aud.values() for u in us):
        flags["sem_gravatar"] = True
        motivos.append("avatar do Gravatar atrasando: removido")
    aplicado = (ant.get("correcoes") or {}).get("ligadas", {})
    novos = {k: v for k, v in flags.items() if not aplicado.get(k)}
    msgs = [f"{v['url'].replace(blog.url, '') or '/'}: nota {v.get('nota', v.get('erro'))}" for v in res]
    if novos:
        r = wp.session.post(f"{blog.url}/wp-json/autopilot/v1/velocidade", json=novos, timeout=60)
        ok = r.ok
        if ok:  # o site continua abrindo?
            try:
                h = wp.session.get(blog.url + "/?z=vel", timeout=60)
                ok = h.status_code == 200 and "</html>" in h.text.lower()
            except Exception:  # noqa: BLE001
                ok = False
            if not ok:
                wp.session.post(f"{blog.url}/wp-json/autopilot/v1/velocidade", json={k: False for k in novos}, timeout=60)
                msgs.append("correção desfeita: o site não abriu bem depois dela")
        if ok:
            aplicado = {**aplicado, **novos}
            msgs.append("corrigido automaticamente: " + "; ".join(motivos))
            registrar(blog.data_dir, "velocidade automática", "Correções de velocidade aplicadas pelo PageSpeed", blog.url, motivos)
        elif not r.ok:
            msgs.append(f"plugin sem a rota de velocidade ({r.status_code}): atualize o plugin")
    else:
        msgs.append("nada novo para corrigir" + (" (correções já ligadas: " + ", ".join(aplicado) + ")" if aplicado else ""))
    write_json(blog.data_dir / "velocidade.json", {"atualizado": datetime.now().isoformat(timespec="seconds"), "paginas": res,
                                                   "antes": [{"url": p.get("url"), "nota": p.get("nota")} for p in ant.get("paginas", [])],
                                                   "correcoes": {"ligadas": aplicado, "motivos": motivos if novos else (ant.get("correcoes") or {}).get("motivos", [])}})
    return msgs
