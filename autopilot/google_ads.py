"""Google Ads API (Planejador de Palavras-chave): ideias, volume, CPC e concorrencia de anuncios.

E o "carro-chefe" da pesquisa de palavras: gratis, e o mesmo dado que o DataForSEO revende.
O DataForSEO fica so para o que o Google nao entrega (dificuldade de SEO e SERP).

Entra com a MESMA conta de servico do Search Console (GSC_SERVICE_ACCOUNT_JSON), que precisa:
  1) estar como usuario na conta de gerente do Google Ads (Admin > Acesso e seguranca);
  2) ter a API do Google Ads ativada no projeto do Cloud, com acesso "Exploracao" ou melhor.
Configuracao (sem segredos): config/google_ads.json
  {"ativo": true, "customer_id": "9342372527", "login_customer_id": "9342372527", "versao": "v26"}
Enquanto "ativo" for falso ou algo der errado, quem chama volta para o DataForSEO.
"""
from __future__ import annotations

import json
import os
import time
from datetime import date
from typing import Any

import requests

from .config import DATA_DIR, ROOT

CFG = ROOT / "config" / "google_ads.json"
CACHE = DATA_DIR / "google_ads_cache.json"
SCOPE = "https://www.googleapis.com/auth/adwords"

# Codigos do Google (os mesmos "location_code" do DataForSEO) e idiomas do Google Ads
LOCATIONS = {"DE": 2276, "FR": 2250, "MX": 2484, "US": 2840, "BR": 2076, "ES": 2724, "GB": 2826, "IT": 2380, "PL": 2616, "NL": 2528, "PT": 2620, "RO": 2642, "HU": 2348, "GR": 2300, "CO": 2170, "PE": 2604, "AT": 2040, "CH": 2756, "CA": 2124, "AU": 2036}
IDIOMAS = {"en": 1000, "de": 1001, "fr": 1002, "es": 1003, "pt": 1014, "it": 1004, "pl": 1030, "nl": 1010, "ro": 1032, "hu": 1024, "el": 1022}


class GoogleAdsIndisponivel(RuntimeError):
    """Nao configurado ou o Google recusou: quem chama deve usar o DataForSEO."""


def _cfg() -> dict[str, Any]:
    try:
        return json.loads(CFG.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        return {}


_off = {"v": False}


def enabled() -> bool:
    """Falso se nao configurado ou se o Google ja falhou nesta execucao (ai vai direto para o DataForSEO)."""
    c = _cfg()
    return bool(not _off["v"] and c.get("ativo") and c.get("customer_id") and os.getenv("GSC_SERVICE_ACCOUNT_JSON"))


_tok: dict[str, Any] = {"t": None, "exp": 0}


def _token() -> str:
    if _tok["t"] and time.time() < _tok["exp"] - 60:
        return _tok["t"]
    key_path = os.getenv("GSC_SERVICE_ACCOUNT_JSON", "")
    path = key_path if os.path.isabs(key_path) else str(ROOT / key_path)
    if not key_path or not os.path.exists(path):
        raise GoogleAdsIndisponivel("chave da conta de servico nao encontrada")
    from google.auth.transport.requests import Request
    from google.oauth2 import service_account
    cr = service_account.Credentials.from_service_account_file(path, scopes=[SCOPE])
    cr.refresh(Request())
    _tok.update({"t": cr.token, "exp": cr.expiry.timestamp() if cr.expiry else time.time() + 1800})
    return cr.token


def _motivo(r: requests.Response) -> str:
    """So os codigos curtos do erro (ex.: USER_PERMISSION_DENIED), sem ecoar o corpo inteiro."""
    try:
        e = r.json().get("error", {})
        cods = [f"{k}={v}" for d in e.get("details", []) for er in d.get("errors", []) for k, v in (er.get("errorCode") or {}).items()]
        return " ".join(filter(None, [e.get("status"), *cods])) or str(e.get("message", ""))[:120]
    except Exception:  # noqa: BLE001
        return r.text[:100]


def _post(metodo: str, corpo: dict[str, Any], global_: bool = False) -> dict[str, Any]:
    c = _cfg()
    cid = str(c["customer_id"]).replace("-", "")
    headers = {"Authorization": f"Bearer {_token()}", "Content-Type": "application/json"}
    if c.get("login_customer_id"):
        headers["login-customer-id"] = str(c["login_customer_id"]).replace("-", "")
    if os.getenv("GOOGLE_ADS_DEVELOPER_TOKEN"):          # so se o Google ainda pedir
        headers["developer-token"] = os.environ["GOOGLE_ADS_DEVELOPER_TOKEN"]
    base = f"https://googleads.googleapis.com/{c.get('versao', 'v26')}"
    url = f"{base}/{metodo}" if global_ else (f"{base}/customers/{cid}/{metodo}" if metodo.startswith("googleAds") else f"{base}/customers/{cid}:{metodo}")
    for tentativa in range(3):
        r = requests.post(url, headers=headers, json=corpo, timeout=90)
        if r.status_code == 429 and tentativa < 2:       # limite de requisicoes do Planejador
            time.sleep(5 * (tentativa + 1))
            continue
        break
    if not r.ok:
        if r.status_code in (401, 403, 404):               # sem acesso/permissao: nao insiste nesta execucao
            _off["v"] = True
        raise GoogleAdsIndisponivel(f"Google Ads {r.status_code}: {_motivo(r)}")
    return r.json()


PAISES = {"brazil": "BR", "germany": "DE", "france": "FR", "mexico": "MX", "united states": "US", "spain": "ES", "united kingdom": "GB", "colombia": "CO", "chile": "CL", "peru": "PE", "argentina": "AR", "uruguay": "UY", "ecuador": "EC"}
GEO_CACHE = DATA_DIR / "google_ads_geo.json"


def geo_por_nome(location_name: str, lang: str = "pt") -> str | None:
    """'Belo Horizonte,State of Minas Gerais,Brazil' (formato do DataForSEO) -> 'geoTargetConstants/NNNN' da cidade.
    Guarda em cache (nome -> codigo), pois cidade nao muda."""
    chave = location_name.strip().lower()
    try:
        cache = json.loads(GEO_CACHE.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        cache = {}
    if chave in cache:
        return cache[chave]
    partes = [x.strip() for x in location_name.split(",")]
    cidade, pais = partes[0], PAISES.get(partes[-1].lower())
    if not cidade or not pais:
        return None
    estado = next((x.replace("State of ", "") for x in partes[1:-1]), "")
    d = _post("geoTargetConstants:suggest", {"locale": lang[:2], "countryCode": pais, "locationNames": {"names": [cidade]}}, global_=True)
    achados = [x.get("geoTargetConstant") or {} for x in d.get("geoTargetConstantSuggestions", [])]
    cands = [g for g in achados if g.get("targetType") in ("City", "Municipality")] or achados
    melhor = next((g for g in cands if estado and estado.lower() in str(g.get("canonicalName", "")).lower()), cands[0] if cands else None)
    rn = melhor.get("resourceName") if melhor else None
    if rn:
        cache[chave] = rn
        try:
            GEO_CACHE.parent.mkdir(parents=True, exist_ok=True)
            GEO_CACHE.write_text(json.dumps(cache, ensure_ascii=False), encoding="utf-8")
        except Exception:  # noqa: BLE001
            pass
    return rn


def _alvo(country: str, lang: str, geo: str | None = None) -> dict[str, Any]:
    return {"geoTargetConstants": [geo or f"geoTargetConstants/{LOCATIONS.get(country.upper(), 2840)}"],
            "language": f"languageConstants/{IDIOMAS.get(lang.lower()[:2], 1000)}",
            "keywordPlanNetwork": "GOOGLE_SEARCH"}


def _cpc(m: dict[str, Any]) -> float | None:
    """CPC estimado: media do lance de topo de pagina (micros -> moeda da conta)."""
    lo, hi = m.get("lowTopOfPageBidMicros"), m.get("highTopOfPageBidMicros")
    v = [int(x) for x in (lo, hi) if x]
    return round(sum(v) / len(v) / 1e6, 2) if v else None


_MESES = {m: i for i, m in enumerate(["JANUARY","FEBRUARY","MARCH","APRIL","MAY","JUNE","JULY","AUGUST","SEPTEMBER","OCTOBER","NOVEMBER","DECEMBER"], 1)}


def crescimento(m: dict[str, Any]) -> tuple[float | None, int]:
    """Alta das buscas: ultimos 3 meses x os 3 meses anteriores (e x o mesmo periodo do ano passado, se houver).
    Devolve (% de alta, media mensal dos ultimos 3 meses). Usa o maior dos dois comparativos."""
    mv = sorted(((int(x.get("year", 0)), _MESES.get(str(x.get("month")), 0), int(x.get("monthlySearches") or 0))
                 for x in m.get("monthlySearchVolumes") or []))
    if len(mv) < 6:
        return None, 0
    ult = [x[2] for x in mv[-3:]]
    ant = [x[2] for x in mv[-6:-3]]
    a = sum(ult) / 3
    base = [sum(ant) / 3]
    if len(mv) >= 12:
        base.append(sum(x[2] for x in mv[-15:-12]) / 3 if len(mv) >= 15 else sum(x[2] for x in mv[:3]) / 3)
    b = max(base)
    return (round((a - b) / max(b, 10) * 100) if a >= 30 else None), int(a)


def tendencias_google(seeds: list[str], country: str, lang: str, limit: int = 500) -> list[dict[str, Any]]:
    """Ideias do Keyword Planner com o crescimento recente (so Google, sem DataForSEO)."""
    corpo = {"keywordSeed": {"keywords": [s[:80] for s in seeds[:20]]}, "pageSize": min(limit, 1000), **_alvo(country, lang)}
    out = []
    for r in _post("generateKeywordIdeas", corpo).get("results", []):
        m = r.get("keywordIdeaMetrics") or {}
        g, rec = crescimento(m)
        if r.get("text") and g is not None:
            out.append({"keyword": r["text"], "crescimento": float(g), "volume": rec, "cpc": _cpc(m)})
    return out


def ideias_do_site(dominio: str, country: str, lang: str, limit: int = 300) -> list[dict[str, Any]]:
    """Buscas que o Google associa ao site de um concorrente (Keyword Planner, 'comecar com um site').
    Nao diz a posicao dele no Google: so as buscas ligadas ao conteudo do site, com volume e CPC."""
    corpo = {"keywordAndUrlSeed": None, "siteSeed": {"site": dominio}, "pageSize": min(limit, 1000), **_alvo(country, lang)}
    corpo.pop("keywordAndUrlSeed")
    d = _post("generateKeywordIdeas", corpo)
    out = []
    for r in d.get("results", []):
        m = r.get("keywordIdeaMetrics") or {}
        if r.get("text"):
            out.append({"keyword": r["text"], "volume": int(m.get("avgMonthlySearches") or 0), "cpc": _cpc(m),
                        "kd": None, "intencao": None, "posicao": None, "url": f"https://{dominio}/", "etv": 0})
    return sorted([o for o in out if o["volume"] >= 30], key=lambda x: -x["volume"])[:limit]


def keyword_ideas(seeds: list[str], country: str, lang: str, limit: int = 300, geo: str | None = None) -> list[dict[str, Any]]:
    """Mesmo formato do dataforseo.keyword_ideas: keyword, volume, competition, cpc."""
    corpo = {"keywordSeed": {"keywords": [s[:80] for s in seeds[:20]]}, "pageSize": min(max(limit, 50), 1000),
             "keywordAnnotation": [], **_alvo(country, lang, geo)}
    d = _post("generateKeywordIdeas", corpo)
    out = []
    for r in d.get("results", []):
        m = r.get("keywordIdeaMetrics") or {}
        if r.get("text"):
            out.append({"keyword": r["text"], "volume": int(m.get("avgMonthlySearches") or 0),
                        "competition": m.get("competition"), "cpc": _cpc(m)})
    out.sort(key=lambda x: x["volume"], reverse=True)
    return out[:limit]


def _cache() -> dict[str, Any]:
    try:
        return json.loads(CACHE.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        return {}


def search_volume(keywords: list[str], country: str, lang: str, limpar=lambda k: k, geo: str | None = None) -> dict[str, int]:
    """Mesmo formato do dataforseo.search_volume. O volume muda 1x por mes: guarda em cache ate virar o mes."""
    mes = date.today().strftime("%Y-%m")
    cache = _cache()
    if cache.get("mes") != mes:
        cache = {"mes": mes, "v": {}}
    chave = f"{(geo or country).upper()}|{lang.lower()[:2]}|"
    limpos: dict[str, list[str]] = {}
    for k in keywords[:10000]:
        c = limpar(k)
        if c:
            limpos.setdefault(c.lower(), []).append(k)
    faltam = [k for k in limpos if chave + k not in cache["v"]]
    for i in range(0, len(faltam), 700):
        d = _post("generateKeywordHistoricalMetrics", {"keywords": faltam[i:i + 700], **_alvo(country, lang, geo)})
        for r in d.get("results", []):
            m = r.get("keywordMetrics") or {}
            cache["v"][chave + str(r.get("text", "")).lower()] = int(m.get("avgMonthlySearches") or 0)
        for k in faltam[i:i + 700]:                      # palavra sem dado = 0 (nao consulta de novo no mes)
            cache["v"].setdefault(chave + k, 0)
    if faltam:
        try:
            CACHE.parent.mkdir(parents=True, exist_ok=True)
            CACHE.write_text(json.dumps(cache, ensure_ascii=False), encoding="utf-8")
        except Exception:  # noqa: BLE001
            pass
    return {orig: cache["v"].get(chave + k, 0) for k, origs in limpos.items() for orig in origs}


def como_dataforseo(path: str, payload: list[dict[str, Any]]) -> list[dict[str, Any]] | None:
    """Atende, no formato de linhas do DataForSEO, as duas chamadas de palavras-chave do Google Ads.
    Devolve None quando nao cabe (cidade por nome, outro endpoint, desligado): ai o DataForSEO responde."""
    if not enabled() or not payload:
        return None
    p = payload[0]
    if "language_code" not in p:
        return None
    geo, pais = None, None
    if "location_code" in p:
        pais = next((k for k, v in LOCATIONS.items() if v == p["location_code"]), None)
    elif p.get("location_name"):                       # cidade por nome: o Google tambem filtra por cidade
        try:
            geo = geo_por_nome(p["location_name"], p["language_code"])
        except Exception as e:  # noqa: BLE001
            print(f"Google Ads: cidade nao resolvida ({str(e)[:120]}); usando DataForSEO")
            return None
        pais = "BR" if geo else None
    if not pais:
        return None
    try:
        if path.endswith("keywords_data/google_ads/keywords_for_keywords/live"):
            ideias = keyword_ideas(p.get("keywords") or [], pais, p["language_code"], 1000, geo)
            return [{"keyword": i["keyword"], "search_volume": i["volume"], "competition": i["competition"], "cpc": i["cpc"]} for i in ideias]
        if path.endswith("keywords_data/google_ads/search_volume/live"):
            kws = [k for k in (p.get("keywords") or []) if k]
            vol = search_volume(kws, pais, p["language_code"], geo=geo)
            return [{"keyword": k, "search_volume": vol.get(k, 0), "competition": None, "cpc": None} for k in kws]
    except Exception as e:  # noqa: BLE001
        print(f"Google Ads indisponivel ({str(e)[:160]}); usando DataForSEO")
    return None


def testar() -> str:
    """Teste de ligacao (ignora o interruptor "ativo"): pede ideias de uma palavra. Usado por `run.py check`."""
    c = _cfg()
    if not c.get("customer_id") or not os.getenv("GSC_SERVICE_ACCOUNT_JSON"):
        return "nao configurado (config/google_ads.json ou chave da conta de servico)"
    ligado = _off["v"]
    try:
        ideias = keyword_ideas(["desentupidora"], "BR", "pt", 5)
        return f"OK: {len(ideias)} ideias, ex.: {ideias[0]['keyword']} ({ideias[0]['volume']}/mes)" if ideias else "OK, mas sem ideias"
    except Exception as e:  # noqa: BLE001
        return f"ERRO: {str(e)[:400]}"
    finally:
        _off["v"] = ligado


def testar_cidade(cidade: str = "Belo Horizonte,State of Minas Gerais,Brazil", palavras=("desentupidora", "desentupidora bh", "desentupidora belo horizonte")) -> str:
    """Mostra o volume DA CIDADE (nao do pais) para provar que o filtro por cidade funciona. Usado por `run.py check`."""
    ligado = _off["v"]
    try:
        geo = geo_por_nome(cidade)
        if not geo:
            return f"cidade '{cidade}' nao encontrada no Google"
        d = _post("generateKeywordHistoricalMetrics", {"keywords": list(palavras), **_alvo("BR", "pt", geo)})
        vol = {str(r.get("text")): int((r.get("keywordMetrics") or {}).get("avgMonthlySearches") or 0) for r in d.get("results", [])}
        return f"OK ({geo}): " + "; ".join(f"{k}={v}/mes" for k, v in vol.items())
    except Exception as e:  # noqa: BLE001
        return f"ERRO: {str(e)[:300]}"
    finally:
        _off["v"] = ligado


def moeda() -> str:
    """Moeda da conta de anuncios (os lances/CPC do Planejador vem nela)."""
    try:
        d = _post("googleAds:search", {"query": "SELECT customer.currency_code FROM customer LIMIT 1"})
        return (d.get("results") or [{}])[0].get("customer", {}).get("currencyCode") or "?"
    except Exception as e:  # noqa: BLE001
        return "?(" + str(e)[:80] + ")"


def _sa(t: str) -> str:
    import unicodedata
    return "".join(c for c in unicodedata.normalize("NFKD", t) if not unicodedata.combining(c))


def metricas(keywords: list[str], geo: str, lang: str = "en", country: str = "US") -> dict[str, dict[str, Any]]:
    """Volume/mes, CPC (lance medio de topo de pagina) e concorrencia de anuncios de cada palavra, filtrado por um local."""
    out: dict[str, dict[str, Any]] = {}
    for i in range(0, len(keywords), 700):
        d = _post("generateKeywordHistoricalMetrics", {"keywords": keywords[i:i + 700], **_alvo(country, lang, geo)})
        for r in d.get("results", []):
            m = r.get("keywordMetrics") or {}
            _t = str(r.get("text", "")).lower()
            out[_t] = out[_sa(_t)] = {"volume": int(m.get("avgMonthlySearches") or 0), "cpc": _cpc(m) or 0.0,
                                                   "competicao": m.get("competition"), "indice": m.get("competitionIndex")}
    return out
