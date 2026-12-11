"""Aluguel de sites (rank & rent): escolher o nicho, montar a estrategia e preparar o site novo.

1. ranking(cidade, nichos): buscas, CPC e dificuldade de cada nicho na cidade -> valor dos cliques por mes.
2. estrategia(nicho, cidade): todas as buscas reais do nicho NA CIDADE (DataForSEO com a localizacao da cidade),
   bairros/regioes, estrutura do site (paginas de servico, de regiao e artigos), dominios .com.br livres
   (consulta oficial do Registro.br) e o valor estimado para negociar o aluguel.

Saida: data/aluguel/nichos-<cidade>.json e data/aluguel/<nicho>-<cidade>.json (o painel le os dois).
"""
from __future__ import annotations

import re
import unicodedata
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime

import requests

from . import dataforseo, llm
from .config import DATA_DIR
from pathlib import Path

from .storage import read_json, write_json

UF = {"AC": "Acre", "AL": "Alagoas", "AP": "Amapa", "AM": "Amazonas", "BA": "Bahia", "CE": "Ceara", "DF": "Federal District",
      "ES": "Espirito Santo", "GO": "Goias", "MA": "Maranhao", "MT": "Mato Grosso", "MS": "Mato Grosso do Sul",
      "MG": "Minas Gerais", "PA": "Para", "PB": "Paraiba", "PR": "Parana", "PE": "Pernambuco", "PI": "Piaui",
      "RJ": "Rio de Janeiro", "RN": "Rio Grande do Norte", "RS": "Rio Grande do Sul", "RO": "Rondonia", "RR": "Roraima",
      "SC": "Santa Catarina", "SP": "Sao Paulo", "SE": "Sergipe", "TO": "Tocantins"}
SIGLA_CIDADE = {"belo horizonte": "bh", "sao paulo": "sp", "rio de janeiro": "rj", "porto alegre": "poa", "brasilia": "df",
                "salvador": "ssa", "curitiba": "cwb", "fortaleza": "fortaleza", "recife": "recife", "goiania": "goiania"}


def slug(t: str) -> str:
    t = unicodedata.normalize("NFKD", t.lower())
    t = "".join(c for c in t if not unicodedata.combining(c))
    return re.sub(r"[^a-z0-9]+", "-", t).strip("-")


def _cidade(cidade: str) -> tuple[str, str, str | None]:
    """'Belo Horizonte, MG' -> ('Belo Horizonte', 'MG', 'bh')"""
    nome, _, uf = cidade.partition(",")
    nome, uf = nome.strip(), uf.strip().upper()[:2]
    return nome, uf, SIGLA_CIDADE.get(slug(nome).replace("-", " "))


def _local(nome: str, uf: str) -> dict:
    """Localizacao da cidade no Google Ads (buscas feitas por quem esta na cidade). Sem UF valida: Brasil inteiro."""
    if uf in UF:
        sem_acento = unicodedata.normalize("NFKD", nome)
        sem_acento = "".join(c for c in sem_acento if not unicodedata.combining(c))
        return {"location_name": f"{sem_acento},State of {UF[uf]},Brazil", "language_code": "pt"}
    return {"location_code": 2076, "language_code": "pt"}


def _volumes(kws: list[str], loc: dict) -> dict[str, dict]:
    rows = dataforseo._post("keywords_data/google_ads/search_volume/live", [{"keywords": kws[:1000], **loc}])
    return {r["keyword"]: {"volume": r.get("search_volume") or 0, "cpc": r.get("cpc") or 0, "concorrencia_ads": r.get("competition")}
            for r in rows if r.get("keyword")}


def ranking(cidade: str, nichos: list[str]) -> dict:
    nome, uf, sigla = _cidade(cidade)
    kws = {}
    for n in nichos:
        n = n.strip().lower()
        if not n:
            continue
        kws[n] = [f"{n} {nome.lower()}"] + ([f"{n} {sigla}"] if sigla else [])
    todos = [dataforseo._limpa_kw(k) for v in kws.values() for k in v]
    vol = _volumes(todos, {"location_code": 2076, "language_code": "pt"})  # "X belo horizonte" no Brasil todo
    try:
        kd = dataforseo.difficulty(todos, "BR", "pt")
    except Exception:  # noqa: BLE001
        kd = {}
    out = []
    for n, ks in kws.items():
        linhas = [{"keyword": k, **vol.get(dataforseo._limpa_kw(k), {"volume": 0, "cpc": 0}), "kd": kd.get(dataforseo._limpa_kw(k))} for k in ks]
        buscas = sum(x["volume"] for x in linhas)
        valor = round(sum(x["volume"] * (x["cpc"] or 0) for x in linhas))
        difs = [x["kd"] for x in linhas if x["kd"] is not None]
        out.append({"nicho": n, "buscas": buscas, "cpc_max": max((x["cpc"] or 0) for x in linhas), "valor_cliques_usd": valor,
                    "dificuldade": max(difs) if difs else None, "palavras": linhas})
    out.sort(key=lambda x: -x["valor_cliques_usd"])
    res = {"cidade": f"{nome}, {uf}" if uf else nome, "atualizado": datetime.now().isoformat(timespec="seconds"), "nichos": out}
    write_json(DATA_DIR / "aluguel" / f"nichos-{slug(nome)}.json", res)
    return res


# ---------------- estrategia ----------------
PLANO = {"type": "object", "properties": {
    "bairros": {"type": "array", "items": {"type": "string"}},
    "servicos": {"type": "array", "items": {"type": "object", "properties": {"titulo": {"type": "string"}, "keyword": {"type": "string"},
                                                                         "descricao": {"type": "string"}}, "required": ["titulo", "keyword", "descricao"]}},
    "regioes": {"type": "array", "items": {"type": "object", "properties": {"titulo": {"type": "string"}, "keyword": {"type": "string"}},
                                           "required": ["titulo", "keyword"]}},
    "artigos": {"type": "array", "items": {"type": "object", "properties": {"titulo": {"type": "string"}, "keyword": {"type": "string"},
                                                                         "intencao": {"type": "string"}}, "required": ["titulo", "keyword", "intencao"]}},
    "dominios": {"type": "array", "items": {"type": "string"}},
    "nome_marca": {"type": "string"},
    "argumento_venda": {"type": "string"},
    "perfil_inquilino": {"type": "string"}},
    "required": ["bairros", "servicos", "regioes", "artigos", "dominios", "nome_marca", "argumento_venda", "perfil_inquilino"]}


def dominio_livre(d: str) -> bool | None:
    """Consulta oficial do Registro.br (RDAP): 404 = livre, 200 = ja registrado."""
    try:
        r = requests.get(f"https://rdap.registro.br/domain/{d}", timeout=20, headers={"Accept": "application/rdap+json"})
        if r.status_code == 404:
            return True
        if r.status_code == 200:
            return False
    except requests.RequestException:
        pass
    return None


def estrategia(nicho: str, cidade: str) -> dict:
    nome, uf, sigla = _cidade(cidade)
    loc = _local(nome, uf)
    n = nicho.strip().lower()
    sementes = [n, f"{n} 24 horas", f"{n} preço", f"{n} perto de mim", f"{n} {nome.lower()}"] + ([f"{n} {sigla}"] if sigla else [])
    ideias = []
    try:  # buscas feitas por pessoas NA cidade
        rows = dataforseo._post("keywords_data/google_ads/keywords_for_keywords/live", [{"keywords": [dataforseo._limpa_kw(s) for s in sementes], **loc,
                                                                                         "sort_by": "search_volume"}])
        ideias = [{"keyword": r["keyword"], "volume": r.get("search_volume") or 0, "cpc": r.get("cpc") or 0}
                  for r in rows if r.get("keyword") and (r.get("search_volume") or 0) >= 10]
    except Exception as e:  # noqa: BLE001
        ideias = []
        erro_ideias = str(e)[:200]
    else:
        erro_ideias = None
    ideias.sort(key=lambda x: -x["volume"])
    ideias = ideias[:150]
    valor = round(sum(i["volume"] * i["cpc"] for i in ideias))
    buscas = sum(i["volume"] for i in ideias)
    plano = llm.structured(
        f"Vou criar um site de geracao de contatos (rank & rent) para o nicho '{nicho}' em {nome} {uf} e depois alugar para uma empresa local.\n"
        f"Buscas reais feitas na cidade (DataForSEO, volume/mes e CPC em US$): {ideias[:80]}\n\n"
        "Monte em portugues do Brasil:\n"
        "- bairros: 20 bairros ou regioes REAIS dentro do municipio (nunca outras cidades da regiao metropolitana), os mais populosos/relevantes.\n"
        "- servicos: 5 a 8 paginas de servico (titulo + palavra-chave das buscas acima + 1 frase).\n"
        "- regioes: 6 a 10 paginas por regiao/bairro (ex.: '<nicho> no <bairro>'), so regioes que fazem sentido.\n"
        "- artigos: 15 artigos de blog que tragam trafego e levem ao contato (duvidas, precos, como resolver, quando chamar profissional).\n"
        "- dominios: 15 dominios .com.br curtos, faceis de falar, com o servico e a cidade (sem marca de terceiros, sem acento).\n"
        "- nome_marca: nome neutro para o site enquanto nao alugar.\n"
        "- argumento_venda: 2 frases para oferecer o site a uma empresa do nicho.\n"
        "- perfil_inquilino: que tipo de empresa procurar e onde achar (ex.: Google Maps, quem anuncia no Google).",
        PLANO, max_tokens=6000, tag="aluguel-estrategia")
    doms = [d.lower().strip() for d in plano.get("dominios") or [] if re.fullmatch(r"[a-z0-9-]+\.com\.br", d.lower().strip())]
    with ThreadPoolExecutor(8) as ex:
        livres = dict(zip(doms, ex.map(dominio_livre, doms)))
    res = {"nicho": nicho, "cidade": f"{nome}, {uf}" if uf else nome, "atualizado": datetime.now().isoformat(timespec="seconds"),
           "buscas_mes": buscas, "valor_cliques_usd": valor, "ideias": ideias, "erro_ideias": erro_ideias,
           "dominios": [{"dominio": d, "livre": livres.get(d)} for d in doms], **{k: v for k, v in plano.items() if k != "dominios"}}
    write_json(DATA_DIR / "aluguel" / f"{slug(nicho)}-{slug(nome)}.json", res)
    idx = read_json(DATA_DIR / "aluguel" / "estrategias.json", [])
    idx = [x for x in idx if x.get("arquivo") != f"{slug(nicho)}-{slug(nome)}.json"]
    idx.insert(0, {"arquivo": f"{slug(nicho)}-{slug(nome)}.json", "nicho": nicho, "cidade": res["cidade"], "buscas_mes": buscas,
                   "valor_cliques_usd": valor, "atualizado": res["atualizado"]})
    write_json(DATA_DIR / "aluguel" / "estrategias.json", idx)
    return res


def atualizar_ideias(blog, forcar: bool = False, max_dias: int = 7) -> str:
    """Renova as buscas reais da cidade (Google Ads, filtradas pela cidade) que alimentam a cobertura e as pautas.
    Pesquisa o servico e os subservicos (pia, ralo, esgoto...), junta com o que ja havia e guarda so o que tem a ver com o nicho."""
    from .pipeline import preferencias
    lead = preferencias(blog).get("lead") or {}
    servico, cidade, uf = (lead.get("servico") or "").strip(), (lead.get("cidade") or "").strip(), (lead.get("uf") or "").strip().upper()
    if not servico or not cidade:
        return "sem servico/cidade configurados"
    arq = DATA_DIR / "aluguel" / f"{slug(servico)}-{slug(cidade)}.json"
    est = read_json(arq, {})
    if not est:
        return "sem estrategia guardada (monte a estrategia primeiro)"
    if not forcar and est.get("ideias_atualizadas"):
        try:
            if (datetime.now() - datetime.fromisoformat(est["ideias_atualizadas"])).days < max_dias:
                return "buscas da cidade ja atualizadas esta semana"
        except ValueError:
            pass
    nome, uf2, sigla = _cidade(f"{cidade}, {uf}")
    loc = _local(nome, uf2)
    antigas = [i for i in est.get("ideias") or [] if i.get("keyword")]
    base = [servico, f"{servico} 24 horas", f"{servico} preço", f"{servico} perto de mim", f"{servico} {nome.lower()}"] + ([f"{servico} {sigla}"] if sigla else [])
    subs = [str(x.get("keyword")) for x in est.get("servicos") or [] if x.get("keyword")] + [str(x.get("keyword")) for x in est.get("regioes") or [] if x.get("keyword")]
    topo = [i["keyword"] for i in sorted(antigas, key=lambda i: -(i.get("volume") or 0))[:20]]
    sementes = list(dict.fromkeys(dataforseo._limpa_kw(k) for k in base + subs + topo if k))
    novas: dict[str, dict] = {}
    erros = []
    for i in range(0, min(len(sementes), 40), 20):
        try:
            rows = dataforseo._post("keywords_data/google_ads/keywords_for_keywords/live",
                                    [{"keywords": sementes[i:i + 20], **loc, "sort_by": "search_volume"}])
        except Exception as e:  # noqa: BLE001
            erros.append(str(e)[:120])
            continue
        for r in rows:
            k = str(r.get("keyword") or "").strip().lower()
            if k and (r.get("search_volume") or 0) >= 10:
                novas[k] = {"keyword": k, "volume": r.get("search_volume") or 0, "cpc": r.get("cpc") or 0}
    if not novas:
        return "nenhuma busca nova (" + (erros[0] if erros else "sem resultado") + ")"
    # so o que tem a ver com o nicho: radical do servico ou termos dos subservicos (pia, ralo, esgoto...)
    cidade_tok = set(slug(nome).split("-")) | {"bh", "mg", "minas", "gerais", "belo", "horizonte"}
    generico = {"de", "do", "da", "em", "para", "com", "por", "24", "horas", "hora", "preco", "perto", "mim", "melhor", "barato", "orcamento"} | cidade_tok
    termos = {t[:6] for k in [servico] + subs for t in slug(k).split("-") if len(t) >= 4 and t not in generico}
    def relevante(k: str) -> bool:
        return any(t[:6] in termos for t in slug(k).split("-") if len(t) >= 4)
    uniao = {i["keyword"].lower(): i for i in antigas}
    from .keywords import local_excluido
    uniao.update({k: v for k, v in novas.items() if relevante(k) and not local_excluido(blog, k)})
    uniao = {k: v for k, v in uniao.items() if not local_excluido(blog, k)}
    ideias = sorted(uniao.values(), key=lambda x: -(x.get("volume") or 0))[:300]
    est.update({"ideias": ideias, "buscas_mes": sum(i.get("volume") or 0 for i in ideias),
                "valor_cliques_usd": round(sum((i.get("volume") or 0) * (i.get("cpc") or 0) for i in ideias)),
                "ideias_atualizadas": datetime.now().isoformat(timespec="seconds"), "ideias_fonte": "google_ads" if google_ads_ativo() else "dataforseo"})
    write_json(arq, est)
    return f"{len(ideias)} buscas da cidade ({len(ideias) - len(antigas)} novas), {est['buscas_mes']} buscas/mes"


def google_ads_ativo() -> bool:
    try:
        from . import google_ads
        return google_ads.enabled()
    except Exception:  # noqa: BLE001
        return False


def pautas_do_site(estrat: dict) -> list[dict]:
    """Transforma a estrategia na fila do site novo: servicos primeiro, depois regioes, depois artigos."""
    vol = {i["keyword"].lower(): i for i in estrat.get("ideias") or []}
    fila = []
    for tipo, lista, cat in (("servico", estrat.get("servicos") or [], "Serviços"), ("regiao", estrat.get("regioes") or [], "Regiões atendidas"),
                             ("artigo", estrat.get("artigos") or [], "Dicas")):
        for x in lista:
            v = vol.get(str(x["keyword"]).lower(), {})
            fila.append({"keyword": x["keyword"], "secondary": [], "intent": "transactional" if tipo != "artigo" else x.get("intencao", "informational"),
                         "article_type": {"servico": "pagina de servico", "regiao": "pagina de regiao", "artigo": "guia"}[tipo],
                         "angle": x.get("descricao") or x["titulo"], "product_id": None, "category": cat, "priority": 1 if tipo == "servico" else 2,
                         "why": f"{tipo} do site de aluguel", "volume": v.get("volume"), "cpc": v.get("cpc"), "layout": "servico" if tipo != "artigo" else None,
                         "added_at": datetime.now().isoformat(timespec="seconds"), "origem": "aluguel"})
    return fila


def palavras_do_artigo(blog, item: dict) -> dict:
    """Palavras-chave de um artigo de site de aluguel: a principal (com buscas/mes e CPC na cidade) e as
    buscas reais da cidade parecidas com ela (mesmo nicho), para o artigo falar do que as pessoas digitam."""
    from .pipeline import preferencias
    lead = preferencias(blog).get("lead") or {}
    cidade, uf = (lead.get("cidade") or "").strip(), (lead.get("uf") or "").strip().upper()
    if not cidade or not item.get("keyword"):
        return {}
    kw = str(item["keyword"])
    arq = DATA_DIR / "aluguel" / f"{slug(lead.get('servico') or '')}-{slug(cidade)}.json"
    ideias = read_json(arq, {}).get("ideias") or []
    por_kw = {str(i.get("keyword", "")).lower(): i for i in ideias if i.get("keyword")}
    p = por_kw.get(kw.lower(), {})
    vol = item.get("volume") if item.get("volume") is not None else p.get("volume")
    cpc = item.get("cpc") if item.get("cpc") is not None else p.get("cpc")
    if vol is None:  # sem dado guardado: uma consulta so para esta palavra
        try:
            chave = dataforseo._limpa_kw(kw)
            v = _volumes([chave], _local(cidade, uf)).get(chave, {})
            vol, cpc = v.get("volume"), v.get("cpc")
        except Exception:  # noqa: BLE001
            pass
    # secundarias: primeiro as que dividem termos com a palavra do artigo (ex.: "gordura"), depois as mais buscadas
    genericos = {"de", "do", "da", "em", "a", "o", "e", "para", "com", "bh", "belo", "horizonte", "desentupidora", "desentupidor", "mg"}
    base = {t for t in slug(kw).split("-") if t and t not in genericos}
    cand = [i for k, i in por_kw.items() if k != kw.lower() and (i.get("volume") or 0) >= 10]
    rel = sorted((i for i in cand if base & {t for t in slug(i["keyword"]).split("-") if t not in genericos}),
                 key=lambda i: -(i.get("volume") or 0))
    ger = sorted((i for i in cand if i not in rel), key=lambda i: -(i.get("volume") or 0))
    sec = (rel[:6] + ger[:2])[:8]
    return {"cidade": cidade, "uf": uf,
            "principal": {"keyword": kw, "volume": vol, "cpc": cpc},
            "secundarias": [{"keyword": i["keyword"], "volume": i.get("volume"), "cpc": i.get("cpc")} for i in sec],
            "fonte": f"DataForSEO (Google Ads), buscas mensais de quem esta em {cidade}"}


def palavras_existentes(blog) -> int:
    """Preenche as palavras-chave dos artigos ja publicados (que foram escritos antes desta funcao)."""
    from .storage import read_json as _rj, write_json as _wj
    n = 0
    hist_arq = blog.data_dir / "history.json"
    hist = _rj(hist_arq, [])
    for arq in sorted((blog.data_dir / "articles").glob("*.json")):
        data = _rj(arq, {})
        if not data or data.get("palavras") or not data.get("keyword"):
            continue
        pal = palavras_do_artigo(blog, {"keyword": data["keyword"]})
        if not pal:
            continue
        data["palavras"] = pal
        _wj(arq, data)
        for h in hist:
            if h.get("slug") == data.get("slug"):
                h["palavras"] = pal
        n += 1
    if n:
        _wj(hist_arq, hist)
    return n


def verificar_dominio(d: str) -> dict:
    """Historico de um dominio antes de comprar: registro atual, se ja existiu (Wayback), paginas no Google,
    posicoes antigas (DataForSEO Labs) e sinais de problema."""
    d = d.lower().strip().replace("https://", "").replace("http://", "").strip("/")
    out: dict = {"dominio": d, "verificado": datetime.now().isoformat(timespec="seconds")}
    try:  # registro atual (Registro.br)
        r = requests.get(f"https://rdap.registro.br/domain/{d}", timeout=20, headers={"Accept": "application/rdap+json"})
        if r.status_code == 404:
            out["registro"] = "livre (nao registrado hoje)"
        elif r.ok:
            j = r.json()
            out["registro"] = "registrado"
            out["eventos"] = {e.get("eventAction"): e.get("eventDate") for e in j.get("events") or []}
            out["status"] = j.get("status")
        else:
            out["registro"] = f"consulta respondeu {r.status_code}"
    except requests.RequestException as e:
        out["registro"] = f"erro: {e}"
    try:  # ja existiu um site nesse endereco? (Internet Archive)
        r = requests.get("https://web.archive.org/cdx/search/cdx", timeout=40,
                         params={"url": d, "matchType": "domain", "output": "json", "fl": "timestamp,original,statuscode", "limit": 2000, "collapse": "urlkey"})
        rows = r.json()[1:] if r.ok and r.text.strip().startswith("[") else []
        out["arquivo_capturas"] = len(rows)
        if rows:
            ts = sorted(x[0] for x in rows)
            out["arquivo_primeira"], out["arquivo_ultima"] = ts[0][:8], ts[-1][:8]
            out["arquivo_exemplos"] = [x[1] for x in rows[:15]]
    except Exception as e:  # noqa: BLE001
        out["arquivo_erro"] = str(e)[:120]
    if dataforseo.enabled():
        try:  # paginas no indice do Google
            rows = dataforseo._post("serp/google/organic/live/regular", [{"keyword": f"site:{d}", "location_code": 2076, "language_code": "pt", "depth": 10}])
            its = [i for i in (rows[0].get("items") or []) if i.get("type") == "organic"] if rows else []
            out["google_indexadas"] = (rows[0].get("se_results_count") if rows else 0) if its else 0
            out["google_exemplos"] = [i.get("url") for i in its[:5]]
        except Exception as e:  # noqa: BLE001
            out["google_erro"] = str(e)[:120]
        try:  # ja ranqueou para alguma coisa? (historico de posicoes)
            rows = dataforseo._post("dataforseo_labs/google/historical_rank_overview/live", [{"target": d, "location_code": 2076, "language_code": "pt"}])
            its = (rows[0].get("items") or []) if rows else []
            hist = []
            for it in its:
                org = (it.get("metrics") or {}).get("organic") or {}
                if org.get("count"):
                    hist.append({"mes": f"{it.get('year')}-{int(it.get('month') or 0):02d}", "palavras": org.get("count"), "trafego": round(org.get("etv") or 0)})
            out["historico_posicoes"] = hist
        except Exception as e:  # noqa: BLE001
            out["historico_erro"] = str(e)[:120]
    sinais = []
    if out.get("arquivo_capturas"):
        sinais.append(f"ja existiu site neste endereco ({out.get('arquivo_primeira')} a {out.get('arquivo_ultima')}): olhe as paginas antigas no web.archive.org")
    ex = " ".join(out.get("arquivo_exemplos") or []).lower()
    if any(w in ex for w in ("casino", "cassino", "bet", "viagra", "porn", "loan", "replica", "pharma")):
        sinais.append("o historico tem paginas de spam (casino/remedios/adulto): evite este dominio")
    if out.get("registro", "").startswith("livre") and not out.get("arquivo_capturas") and not out.get("historico_posicoes"):
        sinais.append("dominio novo: sem historico, sem autoridade e sem penalidade")
    out["conclusao"] = sinais
    write_json(DATA_DIR / "aluguel" / "dominios" / f"{slug(d)}.json", out)
    return out


LANDING = {"type": "object", "properties": {
    "kicker": {"type": "string"}, "titulo": {"type": "string"}, "subtitulo": {"type": "string"},
    "garantias": {"type": "array", "items": {"type": "string"}},
    "servicos": {"type": "array", "items": {"type": "object", "properties": {"titulo": {"type": "string"}, "texto": {"type": "string"},
                                                                         "post": {"type": "integer"}}, "required": ["titulo", "texto", "post"]}},
    "passos": {"type": "array", "items": {"type": "string"}}, "bairros": {"type": "array", "items": {"type": "string"}},
    "faq": {"type": "array", "items": {"type": "object", "properties": {"pergunta": {"type": "string"}, "resposta": {"type": "string"}},
                                       "required": ["pergunta", "resposta"]}},
    "chamada_final": {"type": "string"}, "seo_titulo": {"type": "string"}, "seo_descricao": {"type": "string"}},
    "required": ["kicker", "titulo", "subtitulo", "garantias", "servicos", "passos", "bairros", "faq", "chamada_final", "seo_titulo", "seo_descricao"]}


def criar_landing(blog) -> dict:
    """Cria (ou atualiza) a pagina principal do site de aluguel no estilo landing page e a coloca como pagina inicial."""
    from . import layouts
    from .pipeline import preferencias
    from .wordpress import WordPress
    import html as _h
    pref = preferencias(blog)
    lead = pref.get("lead") or {}
    est = read_json(DATA_DIR / "aluguel" / str(blog.get("estrategia") or "x"), {}) if blog.get("estrategia") else {}
    wp = WordPress(blog)
    posts = wp.session.get(f"{blog.url}/wp-json/wp/v2/posts", params={"per_page": 100, "_fields": "id,link,title"}, timeout=60)
    lista = [{"id": p["id"], "titulo": _h.unescape(p["title"]["rendered"]), "url": p["link"]} for p in (posts.json() if posts.ok else [])]
    servico, cidade = lead.get("servico") or est.get("nicho") or blog.get("niche") or "", lead.get("cidade") or (est.get("cidade") or "").split(",")[0]
    d = llm.structured(
        f"Pagina principal (landing page) de um site de {servico} em {cidade}. Palavra principal: '{servico} em {cidade}' "
        f"e variacoes ({', '.join(i['keyword'] for i in (est.get('ideias') or [])[:15])}).\n"
        f"Paginas ja publicadas no site (id, titulo): {[(p['id'], p['titulo']) for p in lista][:60]}\n"
        f"Bairros: {est.get('bairros') or ''}\n\n"
        "Escreva em portugues do Brasil, direto e confiavel:\n"
        "- kicker curto; titulo com a palavra principal (ex.: 'Desentupidora em BH: pia, vaso, ralo e esgoto'); subtitulo chamando para o WhatsApp.\n"
        "- garantias: 3 frases VERDADEIRAS sem prometer o que depende da empresa (nada de '24 horas', 'X anos', 'garantia de N dias', "
        "preco ou avaliacoes; use 'Orçamento sem compromisso', 'Atendimento em toda a cidade', 'Resposta rápida pelo WhatsApp').\n"
        "- servicos: 4 a 6; em 'post' coloque o id da pagina publicada que fala desse servico, ou 0.\n"
        "- passos: 3. bairros: 12 a 20 reais, so dentro do municipio (nada de cidades vizinhas). faq: 6 perguntas reais com respostas curtas e honestas (preco: 'depende..., peça o orçamento').\n"
        "- chamada_final curta. seo_titulo (ate 60 caracteres) e seo_descricao (ate 155) com a palavra principal.",
        LANDING, max_tokens=5000, tag="aluguel-landing")
    links = {p["id"]: p["url"] for p in lista}
    for s in d.get("servicos") or []:
        s["link"] = links.get(int(s.get("post") or 0))
    conteudo = "<!-- wp:html -->" + layouts.landing("pt", d) + "<!-- /wp:html -->"
    corpo = {"title": d["titulo"], "content": conteudo, "status": "publish",
             "meta": {"rank_math_title": d["seo_titulo"], "rank_math_description": d["seo_descricao"],
                      "rank_math_focus_keyword": f"{servico} {cidade}".strip()}}
    pid = pref.get("landing_page_id")
    if pid:
        r = wp.session.post(f"{blog.url}/wp-json/wp/v2/pages/{pid}", json=corpo, timeout=90)
        if r.status_code == 404:
            pid = None
    if not pid:
        r = wp.session.post(f"{blog.url}/wp-json/wp/v2/pages", json={**corpo, "slug": "inicio"}, timeout=90)
    r.raise_for_status()
    pid = r.json()["id"]
    s = wp.session.post(f"{blog.url}/wp-json/wp/v2/settings", json={"show_on_front": "page", "page_on_front": pid}, timeout=60)
    pref["landing_page_id"] = pid
    write_json(blog.data_dir / "preferencias.json", pref)
    try:
        wp.session.post(f"{blog.url}/wp-json/autopilot/v1/purge", timeout=60)
    except Exception:  # noqa: BLE001
        pass
    return {"id": pid, "url": r.json().get("link"), "pagina_inicial": s.ok, "titulo": d["titulo"]}


def preparar_site(blog) -> list[str]:
    """Tira a cara de WordPress recem-instalado: apaga 'Ola, mundo' e a pagina de exemplo, nome do site, menu do topo com
    Inicio/Servicos/Regioes/Dicas/Orcamento e rodape simples (temas de blocos, ex.: Twenty Twenty-Five), e paginas
    principais duplicadas."""
    from .pipeline import preferencias
    from .wordpress import WordPress
    import html as _h
    wp = WordPress(blog)
    base = f"{blog.url}/wp-json/wp/v2"
    feitos = []
    pref = preferencias(blog)
    lead = pref.get("lead") or {}
    marca = (blog.get("marca") or lead.get("marca") or "").strip()
    if not marca:
        host = blog.url.split("//")[-1].split("/")[0].replace("www.", "").split(".")[0]
        marca = " ".join(w.capitalize() for w in re.sub(r"(bh|sp|rj)$", r" \1", host).split()).replace(" Bh", " BH").replace(" Sp", " SP").replace(" Rj", " RJ")
    servico, cidade = lead.get("servico") or blog.get("niche") or "", lead.get("cidade") or ""
    # 1) conteudo de exemplo do WordPress
    for tipo, nomes in (("posts", ("hello world!", "olá, mundo!", "ola, mundo!")), ("pages", ("sample page", "página exemplo", "pagina exemplo", "privacy policy rascunho"))):
        r = wp.session.get(f"{base}/{tipo}", params={"per_page": 50, "status": "publish,draft", "_fields": "id,title"}, timeout=60)
        for p in (r.json() if r.ok else []):
            if _h.unescape(p["title"]["rendered"]).strip().lower() in nomes:
                wp.session.delete(f"{base}/{tipo}/{p['id']}", timeout=60)
                feitos.append(f"apagado conteudo de exemplo: {p['title']['rendered']}")
    # 2) paginas principais duplicadas (de tentativas anteriores)
    pid = pref.get("landing_page_id")
    r = wp.session.get(f"{base}/pages", params={"per_page": 50, "context": "edit", "_fields": "id,content,title"}, timeout=60)
    for p in (r.json() if r.ok else []):
        if p["id"] != pid and "bap-landing" in ((p.get("content") or {}).get("raw") or ""):
            wp.session.delete(f"{base}/pages/{p['id']}", timeout=60)
            feitos.append(f"pagina principal duplicada apagada: {p['id']}")
    # 3) nome e frase do site
    s = wp.session.post(f"{base}/settings", json={"title": marca, "description": f"{servico.capitalize()} em {cidade}".strip()}, timeout=60)
    if s.ok:
        feitos.append(f"nome do site: {marca}")
    # 4) menu do topo e rodape (so temas de blocos)
    cats = {}
    r = wp.session.get(f"{base}/categories", params={"per_page": 50, "_fields": "name,link"}, timeout=60)
    for c in (r.json() if r.ok else []):
        cats[_h.unescape(c["name"])] = c["link"]
    links = [("Início", "/"), ("Serviços", cats.get("Serviços")), ("Regiões", cats.get("Regiões atendidas")), ("Dicas", cats.get("Dicas")), ("Orçamento", "/#orcamento")]
    links = [(t, u) for t, u in links if u]
    nav = "".join(f'<!-- wp:navigation-link {{"label":"{t}","url":"{u}","kind":"custom"}} /-->' for t, u in links)
    header = ('<!-- wp:group {"align":"full","style":{"spacing":{"padding":{"top":"14px","bottom":"14px","left":"20px","right":"20px"}}},'
              '"layout":{"type":"flex","flexWrap":"wrap","justifyContent":"space-between"}} --><div class="wp-block-group alignfull" '
              'style="padding-top:14px;padding-right:20px;padding-bottom:14px;padding-left:20px"><!-- wp:group {"layout":{"type":"flex","flexWrap":"nowrap"}} --><div class="wp-block-group"><!-- wp:site-logo {"width":200,"shouldSyncIcon":false} /--><!-- wp:site-title {"level":0} /--></div><!-- /wp:group -->'
              '<!-- wp:navigation {"overlayMenu":"mobile","layout":{"type":"flex","justifyContent":"right"}} -->' + nav +
              '<!-- /wp:navigation --></div><!-- /wp:group -->')
    rodape_links = " · ".join(f'<a href="{u}">{t}</a>' for t, u in links if t != "Início")
    footer = ('<!-- wp:group {"align":"full","style":{"spacing":{"padding":{"top":"28px","bottom":"28px","left":"20px","right":"20px"}}},'
              '"layout":{"type":"constrained"}} --><div class="wp-block-group alignfull" style="padding-top:28px;padding-right:20px;'
              'padding-bottom:28px;padding-left:20px"><!-- wp:paragraph --><p><strong>' + _h.escape(marca) + '</strong> · ' +
              _h.escape(f"{servico.capitalize()} em {cidade}".strip()) + ' · Atendimento em toda a cidade</p><!-- /wp:paragraph -->'
              '<!-- wp:paragraph --><p>' + rodape_links + '</p><!-- /wp:paragraph --></div><!-- /wp:group -->')
    r = wp.session.get(f"{base}/template-parts", params={"context": "edit", "per_page": 100, "_fields": "id,slug,area"}, timeout=60)
    for tp in (r.json() if r.ok and isinstance(r.json(), list) else []):
        conteudo = header if tp.get("area") == "header" or tp.get("slug") == "header" else footer if tp.get("area") == "footer" or tp.get("slug") == "footer" else None
        if conteudo and tp.get("slug") in ("header", "footer"):
            u = wp.session.post(f"{base}/template-parts/{tp['id']}", json={"content": conteudo}, timeout=60)
            feitos.append(f"{tp['slug']} do tema: {'ok' if u.ok else u.status_code}")
    if not any("do tema" in f for f in feitos):
        feitos.append("tema classico: menu e rodape ficam como estao (ajuste em Aparencia > Menus se quiser)")
    try:
        wp.session.post(f"{blog.url}/wp-json/autopilot/v1/purge", timeout=60)
    except Exception:  # noqa: BLE001
        pass
    return feitos



def aplicar_logo(blog, qual: str = "") -> list[str]:
    """Poe a logomarca no topo do site. qual: 'inquilino' (a enviada no painel), 'site' (a nossa) ou vazio
    (a do inquilino se existir, senao a nossa; se nao houver nenhuma, cria a nossa)."""
    import mimetypes
    pasta = blog.data_dir
    inq = next((f for f in sorted(pasta.glob("logo_inquilino.*")) if f.suffix.lower() in (".png", ".jpg", ".jpeg", ".webp")), None)
    nossa = pasta / "logo_site.png"
    if qual == "inquilino" and not inq:
        return ["Nenhuma logomarca do inquilino enviada ainda (envie no painel)"]
    usar = inq if (qual == "inquilino" or (not qual and inq)) else nossa
    feitos = []
    if usar == nossa and not nossa.exists():
        from .logo import gerar
        p = read_json(pasta / "preferencias.json", {})
        lead = p.get("lead") or {}
        marca = p.get("marca") or (blog.get("site_name") or blog.url.split("//")[-1].split(".")[0]).replace("-", " ").title()
        gerar(marca, f"{lead.get('servico') or 'servicos'} em {lead.get('cidade') or ''}".strip(), nossa)
        feitos.append(f"logomarca criada: {marca}")
    from .wordpress import WordPress
    wp = WordPress(blog)
    base = f"{blog.url}/wp-json/wp/v2"

    def sobe(f: Path) -> int:
        tipo = mimetypes.guess_type(f.name)[0] or "image/png"
        r = wp.session.post(f"{base}/media", data=f.read_bytes(), timeout=120,
                            headers={"Content-Disposition": f'attachment; filename="{blog.key}-{f.name}"', "Content-Type": tipo})
        r.raise_for_status()
        return r.json()["id"]

    mid = sobe(usar)
    dados = {"site_logo": mid}
    icone = nossa.with_name("logo_site-icone.png")
    if usar == nossa and icone.exists():
        dados["site_icon"] = sobe(icone)
    r = wp.session.post(f"{base}/settings", json=dados, timeout=60)
    feitos.append(("logomarca do inquilino" if usar == inq else "logomarca do site") + (" no topo do site" if r.ok else f": erro {r.status_code} {r.text[:120]}"))
    # garante o bloco de logo no topo (temas de blocos)
    r = wp.session.get(f"{base}/template-parts", params={"context": "edit", "per_page": 100, "_fields": "id,slug,content"}, timeout=60)
    for tp in (r.json() if r.ok and isinstance(r.json(), list) else []):
        raw = ((tp.get("content") or {}).get("raw") or "") if isinstance(tp.get("content"), dict) else ""
        if tp.get("slug") == "header" and raw and "wp:site-logo" not in raw and '<!-- wp:site-title {"level":0} /-->' in raw:
            novo = raw.replace('<!-- wp:site-title {"level":0} /-->', '<!-- wp:group {"layout":{"type":"flex","flexWrap":"nowrap"}} --><div class="wp-block-group">'
                               '<!-- wp:site-logo {"width":200,"shouldSyncIcon":false} /--><!-- wp:site-title {"level":0} /--></div><!-- /wp:group -->', 1)
            u = wp.session.post(f"{base}/template-parts/{tp['id']}", json={"content": novo}, timeout=60)
            feitos.append(f"topo do tema com espaço para a logo: {'ok' if u.ok else u.status_code}")
    p = read_json(pasta / "preferencias.json", {})
    p["logo_atual"] = "inquilino" if usar == inq else "site"
    write_json(pasta / "preferencias.json", p)
    try:
        wp.session.post(f"{blog.url}/wp-json/autopilot/v1/purge", timeout=60)
    except Exception:  # noqa: BLE001
        pass
    return feitos
