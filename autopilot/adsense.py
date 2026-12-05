"""Area 'ativo': blogs para ganhar com AdSense e, se quiser, vender depois (Flippa, Motion Invest, Empire Flippers...).

pesquisar(pais, idioma, nichos): para cada nicho, puxa as buscas reais (DataForSEO) e calcula:
  - palavras faceis (dificuldade <= 25 e >= 100 buscas/mes) e o volume delas
  - CPC medio ponderado (quanto o anunciante paga: indica o RPM do AdSense)
  - trafego possivel em ~12 meses (10% do volume das 150 faceis de mais busca, cada uma limitada a 30 mil)
  - receita AdSense estimada por mes e valor de venda estimado (2,3x a 4,7x o lucro anual: Flippa 1o sem/2026)
Saida: data/adsense/nichos-<PAIS>.json (o painel le).
Tudo e ESTIMATIVA para comparar nichos entre si, nao promessa de ganho.
"""
from __future__ import annotations

from datetime import datetime
from typing import Any

from . import dataforseo, llm
from .config import DATA_DIR
from .storage import read_json, write_json

# RPM tipico do AdSense em blog de conteudo (US$ por 1.000 visitas) e CPC de referencia por pais: estimativas de mercado
RPM_BASE = {"US": 12.0, "CH": 11.0, "GB": 10.0, "CA": 9.0, "AU": 9.0, "DE": 9.0, "IE": 8.0, "NL": 7.0, "AT": 7.0, "NZ": 7.0,
            "FR": 6.0, "ES": 4.0, "MX": 2.5, "BR": 1.8}
CPC_REF = {"US": 1.0, "CH": 1.0, "GB": 0.9, "CA": 0.85, "AU": 0.85, "DE": 0.8, "IE": 0.8, "NL": 0.65, "AT": 0.7, "NZ": 0.7,
           "FR": 0.6, "ES": 0.5, "MX": 0.3, "BR": 0.25}
IDIOMA = {"US": "en", "GB": "en", "CA": "en", "AU": "en", "IE": "en", "NZ": "en", "DE": "de", "AT": "de", "CH": "de",
          "NL": "nl", "FR": "fr", "ES": "es", "MX": "es", "BR": "pt"}
dataforseo.LOCATIONS.update({"CA": 2124, "AU": 2036, "IE": 2372, "NZ": 2554, "AT": 2040, "CH": 2756, "NL": 2528})
MULT_MEDIO, MULT_TOP = 2.32, 4.68  # Flippa H1/2026: sites de conteudo, x lucro anual

SUGERIR = {"type": "object", "properties": {"nichos": {"type": "array", "items": {"type": "object", "properties": {
    "nicho": {"type": "string", "description": "semente de 1 ou 2 palavras no idioma do pais, o termo amplo do nicho (ex.: 'zimmerpflanzen', 'hundeerziehung'); nada de frases"},
    "por_que": {"type": "string", "description": "em portugues, 1 frase"}}, "required": ["nicho", "por_que"]}}},
    "required": ["nichos"]}


def sugerir(pais: str, n: int = 15) -> list[dict[str, str]]:
    r = llm.structured(
        f"Sugira {n} nichos para blogs de conteudo monetizados com Google AdSense no pais {pais} "
        f"(idioma {IDIOMA.get(pais, 'en')}), pensando em revender o site depois em marketplaces como Flippa e Motion Invest.\n"
        "Criterios: muitas buscas informativas e perenes (como fazer, guias, ideias, problemas do dia a dia), "
        "concorrencia fraca (forums e blogs pequenos no topo), anunciantes pagando bem (casa, jardim, pets, reforma, "
        "hobbies, culinaria, viagem nacional, carros/manutencao, educacao, ferramentas), e temas que a resposta da IA do "
        "Google nao resolve em uma linha. INCLUA obrigatoriamente pelo menos 3 nichos de RECEITAS (ex.: receitas de airfryer, "
        "pao caseiro, sobremesas, marmitas, receitas por ingrediente) e pelo menos 3 de REMEDIOS CASEIROS e bem-estar natural "
        "(ex.: cha para dor de garganta, remedios caseiros para tosse, para azia, para dor de cabeca), pois dao muito volume; "
        "o resto variado. EVITE: financas, noticias, celebridades, temas adultos, apostas e cripto. "
        "A 'nicho' e a semente de busca no idioma do pais.",
        SUGERIR, max_tokens=4000, tag="adsense-sugerir")
    return r.get("nichos", [])


def _avaliar(nicho: str, pais: str, idioma: str) -> dict[str, Any]:
    ideas = dataforseo.opportunities([nicho], pais, idioma, top=300)
    faceis = [i for i in ideas if (i.get("difficulty") if i.get("difficulty") is not None else 50) <= 25 and i["volume"] >= 100]
    vol_total = sum(i["volume"] for i in ideas)
    vol_faceis = sum(i["volume"] for i in faceis)
    pesos = [(i.get("cpc") or 0, i["volume"]) for i in ideas if i.get("cpc")]
    cpc = round(sum(c * v for c, v in pesos) / max(1, sum(v for _, v in pesos)), 2) if pesos else 0.0
    rpm = round(RPM_BASE.get(pais, 5.0) * min(max((cpc or CPC_REF.get(pais, 0.5)) / CPC_REF.get(pais, 0.5), 0.5), 2.5), 2)
    # realista para um blog novo em ~12 meses: ate 150 palavras faceis (as de mais busca), cada uma limitada a
    # 30 mil buscas, com ~10% dos cliques (posicao media entre 3 e 8)
    top = sorted((min(i["volume"], 30000) for i in faceis), reverse=True)[:150]
    trafego = int(sum(top) * 0.10)
    receita = round(trafego / 1000 * rpm, 2)
    kd_med = round(sum((i.get("difficulty") or 50) for i in ideas[:50]) / max(1, len(ideas[:50])))
    # nota 0-100: receita possivel (log) e facilidade
    import math
    nota = round(min(100, max(0, 18 * math.log10(max(receita, 1) + 1) * 2.2 + (40 - min(kd_med, 40)) * 0.9)))
    return {"nicho": nicho, "palavras": len(ideas), "faceis": len(faceis), "buscas_total": vol_total,
            "buscas_faceis": vol_faceis, "cpc": cpc, "rpm": rpm, "dificuldade_media": kd_med,
            "trafego_12m": trafego, "receita_mes": receita, "valor_venda": [round(receita * 12 * MULT_MEDIO), round(receita * 12 * MULT_TOP)],
            "exemplos": [{"keyword": i["keyword"], "volume": i["volume"], "kd": i.get("difficulty"), "cpc": i.get("cpc")} for i in faceis[:12]],
            "nota": nota}


def pesquisar(pais: str, nichos: list[str] | None = None) -> dict[str, Any]:
    pais = (pais or "US").upper()
    idioma = IDIOMA.get(pais, "en")
    motivos = {}
    if not nichos:
        sug = sugerir(pais)
        nichos = [s["nicho"] for s in sug]
        motivos = {s["nicho"]: s["por_que"] for s in sug}
    arq = DATA_DIR / "adsense" / f"nichos-{pais}.json"
    atual = read_json(arq, {"pais": pais, "nichos": []})
    por_nome = {x["nicho"].lower(): x for x in atual.get("nichos", [])}
    for n in nichos[:20]:
        try:
            r = _avaliar(n.strip(), pais, idioma)
            r["por_que"] = motivos.get(n, por_nome.get(n.lower(), {}).get("por_que", ""))
            r["atualizado"] = datetime.now().isoformat(timespec="seconds")
            por_nome[n.lower()] = r
            if not r["palavras"]:
                print(f"[{pais}] {n}: sem dados (semente longa demais?)")
                continue
            print(f"[{pais}] {n}: nota {r['nota']} | {r['faceis']} faceis ({r['buscas_faceis']} buscas) | CPC {r['cpc']} | "
                  f"~US$ {r['receita_mes']}/mes | venda US$ {r['valor_venda'][0]}-{r['valor_venda'][1]}")
        except dataforseo.LimiteDataForSEO as e:
            print(f"[{pais}] {e}")
            break
        except Exception as e:  # noqa: BLE001
            print(f"[{pais}] {n}: erro {str(e)[:150]}")
    res = {"pais": pais, "idioma": idioma, "atualizado": datetime.now().isoformat(timespec="seconds"),
           "nichos": sorted(por_nome.values(), key=lambda x: -x.get("nota", 0))}
    write_json(arq, res)
    if pais in ("US", "GB"):
        try:
            com_clickbank(pais)
        except Exception as e:  # noqa: BLE001
            print(f"[{pais}] ClickBank: {e}")
    try:
        extras(pais)
    except Exception as e:  # noqa: BLE001
        print(f"[{pais}] extras: {e}")
        res = read_json(arq, res)
    return res


# --- ClickBank no mesmo blog: o trafego do AdSense tambem vende infoproduto do nicho ---
CB_SCHEMA = {"type": "object", "properties": {"produtos": {"type": "array", "items": {"type": "object", "properties": {
    "nome": {"type": "string"},
    "vendor": {"type": "string", "description": "o ID do vendedor no ClickBank (aparece no hoplink como vendor=...); vazio se nao souber"},
    "o_que_e": {"type": "string", "description": "em portugues, 1 frase: o que o produto entrega"},
    "gravity": {"type": "number", "description": "gravity no marketplace do ClickBank, 0 se nao souber"},
    "comissao": {"type": "string", "description": "ex.: 'US$ 40 por venda' ou '75%'; vazio se nao souber"},
    "pagina": {"type": "string", "description": "URL da pagina de vendas, vazio se nao souber"},
    "risco": {"type": "string", "description": "em portugues: promessa exagerada, tema sensivel etc.; vazio se ok"}},
    "required": ["nome", "vendor", "o_que_e", "gravity", "comissao", "pagina", "risco"]}}}, "required": ["produtos"]}


def clickbank_para(nicho: str, pais: str = "US") -> list[dict[str, Any]]:
    """Procura na web produtos do ClickBank que combinam com o nicho (sem API: o ClickBank nao tem busca publica)."""
    notas = ""
    try:
        llm.checar_orcamento()
        resp = llm.client().messages.create(
            model="claude-haiku-5-5", max_tokens=4000,
            tools=[{"type": "web_search_20250305", "name": "web_search", "max_uses": 2}],
            messages=[{"role": "user", "content": f"Find ClickBank marketplace products (digital products, courses, guides) that fit the niche "
                       f"'{nicho}' for an English blog in {pais}. For each: product name, vendor ID (the 'vendor=' in hoplinks), gravity, "
                       "average commission, sales page URL. Prefer high gravity and products that are useful, not miracle claims."}])
        llm.record(resp, "claude-haiku-5-5", "adsense-clickbank")
        notas = "\n".join(b.text for b in resp.content if getattr(b, "type", "") == "text")
    except Exception as e:  # noqa: BLE001
        return [{"nome": "", "erro": str(e)[:150]}]
    r = llm.structured("Organize os produtos do ClickBank destas notas (so os que aparecem nelas, nao invente):\n\n" + notas,
                       CB_SCHEMA, max_tokens=3000, tag="adsense-clickbank")
    return [p for p in r.get("produtos", []) if p.get("nome")][:6]


def com_clickbank(pais: str, qtd: int = 6) -> None:
    """Acrescenta produtos do ClickBank aos melhores nichos ja pesquisados (so paises de lingua inglesa)."""
    arq = DATA_DIR / "adsense" / f"nichos-{pais.upper()}.json"
    d = read_json(arq, {})
    for n in sorted(d.get("nichos", []), key=lambda x: -(x.get("receita_mes") or 0))[:qtd]:
        if n.get("clickbank"):
            continue
        n["clickbank"] = clickbank_para(n["nicho"], pais)
        print(f"[{pais}] {n['nicho']}: ClickBank ->", ", ".join(f"{p['nome']} ({p.get('vendor') or '?'})" for p in n["clickbank"]))
    write_json(arq, d)


# --- Extras para decidir: nomes de dominio livres, perenidade, risco e por onde comecar ---
EXTRA_SCHEMA = {"type": "object", "properties": {
    "perene": {"type": "integer", "description": "1 a 5: quanto o tema continua buscado por anos (5 = sempre)"},
    "sazonal": {"type": "string", "description": "em portugues: meses de pico, ou 'o ano todo'"},
    "concorrencia_marcas": {"type": "string", "description": "em portugues, 1 frase: sites grandes/marcas no topo do Google?"},
    "trafego_extra": {"type": "string", "description": "em portugues: outras fontes de trafego boas (Pinterest, YouTube...)"},
    "primeiros_artigos": {"type": "array", "items": {"type": "string"}, "description": "5 titulos em ingles/idioma do pais para comecar"},
    "dominios": {"type": "array", "items": {"type": "string"}, "description": "12 nomes de marca .com curtos (2 palavras no maximo, sem hifen, sem a palavra-chave exata), so o nome sem .com"},
}, "required": ["perene", "sazonal", "concorrencia_marcas", "trafego_extra", "primeiros_artigos", "dominios"]}


def _livre(dominio: str) -> bool | None:
    """RDAP oficial do .com: 404 = livre. None se nao deu para saber."""
    import requests
    try:
        r = requests.get(f"https://rdap.verisign.com/com/v1/domain/{dominio}", timeout=20)
        return True if r.status_code == 404 else False if r.status_code == 200 else None
    except Exception:  # noqa: BLE001
        return None


def extras(pais: str, qtd: int = 8) -> None:
    arq = DATA_DIR / "adsense" / f"nichos-{pais.upper()}.json"
    d = read_json(arq, {})
    nichos = sorted(d.get("nichos", []), key=lambda x: -(x.get("receita_mes") or 0))[:qtd]
    for n in nichos:
        if n.get("extras"):
            continue
        r = llm.structured(
            f"Nicho de blog AdSense '{n['nicho']}' no pais {pais}. Busca: {n['buscas_faceis']} buscas/mes faceis, CPC US$ {n['cpc']}. "
            f"Exemplos de buscas: {', '.join(x['keyword'] for x in n.get('exemplos', [])[:8])}.\n"
            "Avalie e sugira nomes de marca para o dominio (memoraveis, que um comprador do site valorize; nada de nomes de marcas existentes).",
            EXTRA_SCHEMA, max_tokens=2500, tag="adsense-extras")
        livres = []
        for nome in r.get("dominios", [])[:12]:
            nome = "".join(ch for ch in nome.lower() if ch.isalnum())
            if nome and len(livres) < 6 and _livre(nome + ".com"):
                livres.append(nome + ".com")
        r["dominios_livres"] = livres
        r.pop("dominios", None)
        n["extras"] = r
        print(f"[{pais}] {n['nicho']}: perene {r['perene']}/5 | {r['sazonal']} | livres: {', '.join(livres) or 'nenhum'}")
    # por onde comecar: receita estimada + ClickBank + perenidade - concorrencia
    for n in d.get("nichos", []):
        e = n.get("extras") or {}
        cb = len([p for p in n.get("clickbank", []) if p.get("vendor")])
        n["prioridade"] = round((n.get("receita_mes") or 0) ** 0.5 * (0.6 + 0.1 * (e.get("perene") or 3)) + cb * 8, 1)
    write_json(arq, d)
