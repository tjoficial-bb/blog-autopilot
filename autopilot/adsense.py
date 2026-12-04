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
RPM_BASE = {"US": 12.0, "GB": 10.0, "DE": 9.0, "FR": 6.0, "ES": 4.0, "MX": 2.5, "BR": 1.8}
CPC_REF = {"US": 1.0, "GB": 0.9, "DE": 0.8, "FR": 0.6, "ES": 0.5, "MX": 0.3, "BR": 0.25}
IDIOMA = {"US": "en", "GB": "en", "DE": "de", "FR": "fr", "ES": "es", "MX": "es", "BR": "pt"}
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
        "Google nao resolve em uma linha. EVITE: saude/remedios e financas (Google exige autoridade, dificil para site novo), "
        "noticias, celebridades, temas adultos, apostas e cripto. A 'nicho' e a semente de busca no idioma do pais.",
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
        except Exception as e:  # noqa: BLE001
            print(f"[{pais}] {n}: erro {str(e)[:150]}")
    res = {"pais": pais, "idioma": idioma, "atualizado": datetime.now().isoformat(timespec="seconds"),
           "nichos": sorted(por_nome.values(), key=lambda x: -x.get("nota", 0))}
    write_json(arq, res)
    return res
