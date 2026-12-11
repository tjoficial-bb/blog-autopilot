"""Site de aluguel: cruza as buscas reais da cidade (volume/mes) com as paginas e artigos do site.

- calcular(blog): para cada busca real diz se ja tem pagina/artigo (e qual), se esta na fila ou se falta pagina.
  Grava data/<site>/cobertura.json (o painel mostra na aba Nicho e estrategia).
- completar(blog): poe na fila (na frente) paginas de servico, de regiao e artigos para as buscas que ainda
  nao tem pagina, as de mais volume primeiro.
- enriquecer(blog): reescreve paginas/artigos ja publicados que deixam de responder buscas reais da cidade
  (as variacoes que a pagina nao menciona), no maximo N por dia, sem repetir o mesmo por 30 dias.
"""
from __future__ import annotations

import html as _html
import re
from datetime import datetime, timedelta

from .aluguel import slug
from .config import DATA_DIR
from .storage import read_json, write_json

ARQ = "cobertura.json"
LIGACAO = {"de", "do", "da", "dos", "das", "em", "no", "na", "nos", "nas", "a", "o", "e", "para", "com", "um", "uma", "ao", "por", "perto", "mim", "me"}
INFORMATIVAS = ("como ", "o que", "preco", "preço", "quanto", "porque", "por que", "caseir", "garrafa", "dicas", "passo", "funciona", "diferenca", "diferença")


def _radical(t: str) -> str:
    if len(t) > 3 and t.endswith("s"):  # plural: pias -> pia
        t = t[:-1]
    return t[:7] if len(t) > 7 else t


def _tokens(texto: str, ignorar: set[str] | None = None) -> frozenset[str]:
    ig = ignorar or set()
    ts = [t for t in slug(texto).split("-") if t and t not in LIGACAO and not t.isdigit()]
    return frozenset(_radical(t) for t in ts if t not in ig and _radical(t) not in ig)


def _contexto(blog) -> dict:
    from .pipeline import preferencias
    lead = preferencias(blog).get("lead") or {}
    arq = str(blog.get("estrategia") or "")
    est = read_json(DATA_DIR / "aluguel" / arq, {}) if arq else {}
    if not est and lead.get("servico") and lead.get("cidade"):
        est = read_json(DATA_DIR / "aluguel" / f"{slug(lead['servico'])}-{slug(lead['cidade'])}.json", {})
    cidade = (lead.get("cidade") or (est.get("cidade") or "").split(",")[0]).strip()
    return {"est": est, "lead": lead, "cidade": cidade, "servico": lead.get("servico") or est.get("nicho") or ""}


def _ignorar(ctx: dict) -> set[str]:
    """Palavras que nao diferenciam uma pagina de outra: a cidade, a sigla e termos de contato."""
    ig = {"bh", "mg", "horizont", "belo", "perto", "preco", "24", "horas", "24h", "empresa", "org"}
    ig |= {_radical(t) for t in slug(ctx["cidade"]).split("-") if t}
    return ig


def _paginas(blog) -> list[dict]:
    """Paginas e artigos do site: publicados (historico) e na fila."""
    out, vistos = [], set()
    for h in read_json(blog.data_dir / "history.json", []):
        if h.get("refreshed_post") or not h.get("keyword"):
            continue
        k = str(h["keyword"]).lower()
        if k in vistos:
            continue
        vistos.add(k)
        out.append({"keyword": h["keyword"], "titulo": h.get("h1") or h.get("title") or h["keyword"], "url": h.get("url"),
                    "tipo": h.get("article_type") or "", "estado": "publicada", "slug": h.get("slug")})
    for q in read_json(blog.data_dir / "queue.json", []):
        k = str(q.get("keyword") or "").lower()
        if k and k not in vistos:
            vistos.add(k)
            out.append({"keyword": q["keyword"], "titulo": q.get("angle") or q["keyword"], "url": None,
                        "tipo": q.get("article_type") or "", "estado": "na fila", "slug": None})
    return out


def _rotulo_tipo(t: str) -> str:
    t = (t or "").lower()
    return "serviço" if "servico" in t else "região" if "regiao" in t else "artigo"


def _regioes(ctx: dict) -> set[str]:
    est = ctx["est"]
    nomes = list(est.get("bairros") or [])
    for r in est.get("regioes") or []:
        nomes.append(r.get("titulo") or "")
    return {n for n in (slug(x) for x in nomes) if n}


def _e_regiao(kw: str, regs: set[str]) -> bool:
    s = slug(kw)
    return any(re.search(rf"(^|-){re.escape(r)}($|-)", s) for r in regs if r not in ("centro",)) or bool(re.search(r"(^|-)(centro|zona|regiao)(-|$)", s))


def calcular(blog) -> dict:
    ctx = _contexto(blog)
    ideias = [i for i in (ctx["est"].get("ideias") or []) if i.get("keyword")]
    if not ideias:
        return {}
    ig = _ignorar(ctx)
    paginas = _paginas(blog)
    for p in paginas:
        p["_t"] = _tokens(p["keyword"], ig)
    nucleo = _tokens(ctx["servico"], set())  # a palavra do servico sozinha = pagina inicial
    regs = _regioes(ctx)
    linhas = []
    for i in ideias:
        t = _tokens(i["keyword"], ig)
        achada, folga = None, 9
        for p in paginas:
            if p["keyword"].lower() == i["keyword"].lower():  # a propria palavra da pagina
                achada, folga = p, -1
                break
        for p in paginas:
            if folga == -1:
                break
            # a busca e uma variacao da pagina quando tem as mesmas palavras que diferenciam (sobrando ate 1 termo comum)
            if p["_t"] == t or (p["_t"] and p["_t"] <= t and len(t - p["_t"]) <= 1 and p["_t"] != nucleo) or (t and t <= p["_t"] and len(p["_t"] - t) <= 0):
                f = len(t ^ p["_t"])
                if f < folga or (f == folga and p["estado"] == "publicada"):
                    achada, folga = p, f
        if achada is None and (not t or t <= nucleo):
            situacao, pagina = "inicio", {"titulo": "Página inicial", "url": f"{blog.url.rstrip('/')}/", "tipo": "inicial"}
        elif achada is not None:
            situacao = "coberta" if achada["estado"] == "publicada" else "fila"
            pagina = {"titulo": achada["titulo"], "url": achada["url"], "tipo": _rotulo_tipo(achada["tipo"]), "keyword": achada["keyword"]}
        else:
            situacao, pagina = "lacuna", None
        kwl = i["keyword"].lower()
        sug = None
        if situacao == "lacuna":
            sug = "região" if _e_regiao(i["keyword"], regs) else "artigo" if any(x in kwl for x in INFORMATIVAS) or kwl.startswith("desentupir") else "serviço"
        linhas.append({"keyword": i["keyword"], "volume": i.get("volume") or 0, "cpc": i.get("cpc") or 0, "situacao": situacao,
                       "pagina": pagina, "sugestao": sug})
    tot = sum(x["volume"] for x in linhas) or 1
    resumo = {
        "buscas": len(linhas), "volume_total": sum(x["volume"] for x in linhas),
        "coberta": sum(x["volume"] for x in linhas if x["situacao"] in ("coberta", "inicio")),
        "fila": sum(x["volume"] for x in linhas if x["situacao"] == "fila"),
        "lacuna": sum(x["volume"] for x in linhas if x["situacao"] == "lacuna"),
        "n_lacuna": sum(1 for x in linhas if x["situacao"] == "lacuna"),
    }
    resumo["pct_coberta"] = round(100 * resumo["coberta"] / tot)
    # por pagina: busca principal, variacoes que ela cobre e volume somado (o que a pagina "disputa")
    por_pagina: dict[str, dict] = {}
    for x in linhas:
        pg = x["pagina"]
        if not pg or not pg.get("url") or x["situacao"] != "coberta":
            continue
        d = por_pagina.setdefault(pg["url"], {"url": pg["url"], "titulo": pg["titulo"], "tipo": pg["tipo"], "keyword": pg.get("keyword"), "buscas": []})
        d["buscas"].append({"keyword": x["keyword"], "volume": x["volume"], "cpc": x["cpc"]})
    for d in por_pagina.values():
        d["buscas"].sort(key=lambda b: -b["volume"])
        d["volume_total"] = sum(b["volume"] for b in d["buscas"])
    res = {"atualizado": datetime.now().isoformat(timespec="seconds"), "cidade": ctx["cidade"], "servico": ctx["servico"],
           "resumo": resumo, "buscas": sorted(linhas, key=lambda x: -x["volume"]),
           "paginas": sorted(por_pagina.values(), key=lambda d: -d["volume_total"])}
    anterior = read_json(blog.data_dir / ARQ, {})
    for k in ("enriquecidas", "ultimo"):
        if anterior.get(k):
            res[k] = anterior[k]
    res["a_enriquecer"] = [{"url": f["url"], "titulo": f["titulo"], "faltam": len(f["sem"]), "volume": f["volume"],
                            "sem": [b["keyword"] for b in f["sem"][:8]]} for f in faltando(blog, res)]
    write_json(blog.data_dir / ARQ, res)
    return res


MARCAS = {"type": "object", "properties": {"descartar": {"type": "array", "items": {"type": "string"}}}, "required": ["descartar"]}


def _sem_marcas(kws: list[str], servico: str, cidade: str) -> list[str]:
    """Tira buscas que sao o nome de OUTRA empresa ou nao combinam com o servico (nao se cria pagina para elas)."""
    if not kws:
        return kws
    try:
        from . import llm
        r = llm.structured(
            f"Site de {servico} em {cidade}. Das buscas abaixo, liste em 'descartar' as que sao nome/marca de outra empresa "
            f"(ex.: franquias, concorrentes), site de terceiros, ou que nao tem a ver com o servico. Mantenha as que sao servico, "
            f"problema, regiao ou duvida de quem precisa do servico.\n{kws}", MARCAS, max_tokens=800, tag="cobertura-marcas")
        ruins = {str(x).lower() for x in r.get("descartar") or []}
        return [k for k in kws if k.lower() not in ruins]
    except Exception:  # noqa: BLE001
        return kws


def completar(blog, max_novas: int = 6, volume_minimo: int = 30) -> list[str]:
    """Poe na fila as paginas que faltam para as buscas reais ainda sem pagina (de mais volume para menos)."""
    cob = calcular(blog)
    if not cob:
        return ["sem buscas reais guardadas (monte a estrategia primeiro)"]
    ctx = _contexto(blog)
    ig = _ignorar(ctx)
    fila = read_json(blog.data_dir / "queue.json", [])
    grupos: dict[frozenset, dict] = {}
    from .keywords import local_excluido
    for b in cob["buscas"]:  # ordenadas por volume
        if b["situacao"] != "lacuna" or b["volume"] < volume_minimo or local_excluido(blog, b["keyword"]):
            continue
        t = _tokens(b["keyword"], ig) or frozenset([slug(b["keyword"])])
        g = grupos.get(t)
        if g is None:
            grupos[t] = {"principal": b, "variacoes": [], "volume": b["volume"]}
        else:
            g["variacoes"].append(b)
            g["volume"] += b["volume"]
    novos, agora = [], datetime.now().isoformat(timespec="seconds")
    ordem = sorted(grupos.values(), key=lambda x: -x["volume"])[: max_novas * 3]
    bons = set(_sem_marcas([g["principal"]["keyword"] for g in ordem], ctx["servico"], ctx["cidade"]))
    for g in [g for g in ordem if g["principal"]["keyword"] in bons][:max_novas]:
        b = g["principal"]
        tipo = b["sugestao"] or "serviço"
        cidade = ctx["cidade"]
        titulo = b["keyword"].strip().capitalize()
        novos.append({
            "keyword": b["keyword"], "secondary": [v["keyword"] for v in g["variacoes"][:6]],
            "intent": "informational" if tipo == "artigo" else "transactional",
            "article_type": {"serviço": "pagina de servico", "região": "pagina de regiao", "artigo": "guia"}[tipo],
            "angle": f"{titulo} em {cidade}: responder as buscas reais da cidade ({g['volume']} buscas/mes somando as variacoes)",
            "product_id": None, "category": {"serviço": "Serviços", "região": "Regiões atendidas", "artigo": "Dicas"}[tipo],
            "priority": 1, "why": "busca real da cidade sem pagina", "volume": b["volume"], "cpc": b["cpc"],
            "layout": "servico" if tipo != "artigo" else None, "added_at": agora, "origem": "aluguel-cobertura"})
    if novos:
        write_json(blog.data_dir / "queue.json", novos + fila)
        calcular(blog)
    msgs = [f"{n['article_type']}: {n['keyword']} ({n['volume']} buscas/mes)" for n in novos]
    return msgs or ["todas as buscas reais com volume ja tem pagina ou estao na fila"]


def _sem_ligacao(t: str) -> str:
    return " " + " ".join(w for w in t.split() if w not in LIGACAO) + " "


def _texto(blog, slug_: str | None) -> str:
    if not slug_:
        return ""
    f = blog.data_dir / "articles" / f"{slug_}.html"
    if not f.exists():
        return ""
    t = re.sub(r"<[^>]+>", " ", f.read_text(encoding="utf-8", errors="ignore"))
    return _sem_ligacao(slug(_html.unescape(t)).replace("-", " "))


def faltando(blog, cob: dict | None = None) -> list[dict]:
    """Paginas publicadas que nao mencionam variacoes reais que cobrem (ordem: mais volume perdido)."""
    cob = cob or read_json(blog.data_dir / ARQ, {}) or calcular(blog)
    por_url = {h.get("url"): h for h in read_json(blog.data_dir / "history.json", []) if h.get("url")}
    out = []
    for p in cob.get("paginas") or []:
        h = por_url.get(p["url"]) or {}
        texto = _texto(blog, h.get("slug"))
        if not texto:
            continue
        sem = [b for b in p["buscas"] if _sem_ligacao(slug(b["keyword"]).replace("-", " ")) not in texto]
        vol = sum(b["volume"] for b in sem)
        if len(sem) >= 2 or vol >= 100:
            out.append({"url": p["url"], "titulo": p["titulo"], "keyword": p.get("keyword") or h.get("keyword"), "sem": sem, "volume": vol})
    return sorted(out, key=lambda x: -x["volume"])


def enriquecer(blog, max_por_dia: int = 2, forcar: bool = False, so_url: str = "") -> list[str]:
    from .refresh import refresh_one
    cob = calcular(blog)
    if not cob:
        return ["sem buscas reais guardadas"]
    est = cob.get("enriquecidas") or {}
    rec = (datetime.now() - timedelta(days=30)).strftime("%Y-%m-%d")
    hoje = datetime.now().strftime("%Y-%m-%d")
    if so_url:  # botao "melhorar esta pagina": so ela, sem esperar os 30 dias
        fila = [f for f in faltando(blog, cob) if f["url"].rstrip("/") == so_url.rstrip("/")]
        forcar = True
        max_por_dia = 1
    else:
        fila = [f for f in faltando(blog, cob) if (est.get(f["url"]) or "") < rec]
    msgs = []
    ja_hoje = sum(1 for d in est.values() if d == hoje)
    for f in fila[: max(0, max_por_dia - (0 if forcar else ja_hoje))]:
        lista = "\n".join(f"- {b['keyword']} ({b['volume']} buscas/mes)" for b in f["sem"][:10])
        plano = (f"Buscas reais feitas em {cob['cidade']} que ESTA pagina deve responder e que o texto atual ainda nao menciona:\n{lista}\n"
                 "Inclua cada uma com naturalidade (titulos H2 ou perguntas da FAQ e nos paragrafos), com informacao util e concreta; "
                 "mantenha a palavra principal e o que ja esta bom.")
        try:
            refresh_one(blog, f["url"], palavra=f["keyword"], plano_extra=plano)
            est[f["url"]] = hoje
            msgs.append(f"enriquecida: {f['titulo']} (+{len(f['sem'])} buscas, {f['volume']}/mes)")
        except Exception as e:  # noqa: BLE001
            est[f["url"]] = (datetime.now() - timedelta(days=27)).strftime("%Y-%m-%d")  # tenta de novo em 3 dias
            msgs.append(f"nao consegui enriquecer {f['url']}: {str(e)[:120]}")
    cob = read_json(blog.data_dir / ARQ, cob)
    cob["enriquecidas"], cob["ultimo"] = est, msgs
    write_json(blog.data_dir / ARQ, cob)
    calcular(blog)
    return msgs or [f"{len(fila)} paginas com buscas reais ainda nao mencionadas"]
