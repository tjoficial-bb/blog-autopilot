"""DataForSEO: volume de buscas (dados do Google Ads / Planejador) e dificuldade.

Configuracao: secrets DATAFORSEO_LOGIN (e-mail da conta) e DATAFORSEO_PASSWORD
(a "API password" do painel, nao a senha de login).
Custo aproximado: ideias/volume ~US$ 0,075-0,09 por consulta; dificuldade ~US$ 0,01 + 0,0001/palavra.
"""
from __future__ import annotations

import json
import math
import os
import threading
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import requests

from .config import DATA_DIR, env

API = "https://api.dataforseo.com/v3"

LOCATIONS = {"DE": 2276, "FR": 2250, "MX": 2484, "US": 2840, "BR": 2076, "ES": 2724, "GB": 2826}


def enabled() -> bool:
    return bool(env("DATAFORSEO_LOGIN", False) and env("DATAFORSEO_PASSWORD", False))


# ---------------- controle de gasto ----------------
# Cada chamada paga grava o custo real (campo "cost" da resposta) em data/dataforseo/<dia>-<execucao>.json.
# Limites por dia (US$) em data/orcamento.json: "dataforseo_diario" (tudo) e "dataforseo_pesquisa" (so pesquisas grandes).
ORIGEM = os.getenv("BAP_ORIGEM") or "rotina"
PESQUISAS = {"mercados", "adsense-nichos", "adulto-pesquisa", "adulto-serp", "adulto-estrutura", "dominios-expirados", "aluguel-estrategia",
             "aluguel-ranking", "nicho", "concorrencia", "expandir", "volumes", "concorrentes-aluguel", "aluguel-palavras"}
LIMITE_DIARIO_PADRAO, LIMITE_PESQUISA_PADRAO = 3.0, 2.0


class LimiteDataForSEO(RuntimeError):
    """O limite de gasto do dia foi atingido: o resto fica para amanha."""


_gasto_lock = threading.Lock()
_proprio: dict[str, Any] = {"dia": None, "total": 0.0, "pesquisa": 0.0, "chamadas": 0, "por_endpoint": {}, "arq": None}


def hoje_br() -> str:
    return datetime.now(timezone(timedelta(hours=-3))).strftime("%Y-%m-%d")


def limites() -> dict[str, float]:
    try:
        o = json.loads((DATA_DIR / "orcamento.json").read_text())
    except Exception:  # noqa: BLE001
        o = {}
    return {"diario": float(o.get("dataforseo_diario", LIMITE_DIARIO_PADRAO)), "pesquisa": float(o.get("dataforseo_pesquisa", LIMITE_PESQUISA_PADRAO))}


def gasto_do_dia(dia: str | None = None) -> dict[str, Any]:
    """Soma de tudo que as execucoes registraram no dia (inclui esta execucao)."""
    dia = dia or hoje_br()
    tot, pesq, n, por_origem, por_endpoint = 0.0, 0.0, 0, {}, {}
    for f in sorted((DATA_DIR / "dataforseo").glob(f"{dia}-*.json")):
        try:
            d = json.loads(f.read_text())
        except Exception:  # noqa: BLE001
            continue
        tot += float(d.get("total") or 0)
        pesq += float(d.get("pesquisa") or 0)
        n += int(d.get("chamadas") or 0)
        for k, v in (d.get("por_origem") or {}).items():
            por_origem[k] = round(por_origem.get(k, 0) + v, 4)
        for k, v in (d.get("por_endpoint") or {}).items():
            por_endpoint[k] = round(por_endpoint.get(k, 0) + v, 4)
    return {"dia": dia, "total": round(tot, 4), "pesquisa": round(pesq, 4), "chamadas": n, "por_origem": por_origem, "por_endpoint": por_endpoint}


SEM_CREDITO = DATA_DIR / "dataforseo" / "sem_credito.json"
_sem_credito_mem: dict[str, float] = {}


def _sem_credito_ativo() -> bool:
    """HTTP 402 = saldo acabou. Pula as chamadas por 6 h (depois testa uma vez; se o saldo voltou, segue normal)."""
    t = _sem_credito_mem.get("t")
    if t is None:
        try:
            t = float(json.loads(SEM_CREDITO.read_text()).get("ts") or 0)
        except Exception:  # noqa: BLE001
            t = 0.0
    return bool(t) and (time.time() - t) < 6 * 3600


def _marcar_sem_credito() -> None:
    _sem_credito_mem["t"] = time.time()
    try:
        SEM_CREDITO.parent.mkdir(parents=True, exist_ok=True)
        SEM_CREDITO.write_text(json.dumps({"ts": time.time(), "desde": datetime.now(timezone(timedelta(hours=-3))).strftime("%Y-%m-%d %H:%M"),
                                           "aviso": "Saldo do DataForSEO acabou (HTTP 402); recarregue em app.dataforseo.com. Consultas pausadas."}))
    except Exception:  # noqa: BLE001
        pass


def _limpar_sem_credito() -> None:
    _sem_credito_mem.clear()
    try:
        SEM_CREDITO.unlink()
    except Exception:  # noqa: BLE001
        pass


def _checar_limite(path: str) -> None:
    if path.startswith("appendix"):
        return
    if _sem_credito_ativo():
        raise LimiteDataForSEO("DataForSEO sem saldo (HTTP 402): consultas pausadas ate a recarga")
    lim, g = limites(), gasto_do_dia()
    if g["total"] >= lim["diario"]:
        raise LimiteDataForSEO(f"Limite diario do DataForSEO atingido (US$ {g['total']:.2f} de US$ {lim['diario']:.2f}): o resto fica para amanha")
    if ORIGEM in PESQUISAS and g["pesquisa"] >= lim["pesquisa"]:
        raise LimiteDataForSEO(f"Limite diario de pesquisas do DataForSEO atingido (US$ {g['pesquisa']:.2f} de US$ {lim['pesquisa']:.2f}): continua amanha")


def _registrar_custo(path: str, custo: float) -> None:
    if not custo:
        return
    with _gasto_lock:
        dia = hoje_br()
        if _proprio["dia"] != dia:
            _proprio.update({"dia": dia, "total": 0.0, "pesquisa": 0.0, "chamadas": 0, "por_endpoint": {}, "por_origem": {},
                             "arq": DATA_DIR / "dataforseo" / f"{dia}-{os.getenv('GITHUB_RUN_ID') or 'local'}-{os.getpid()}.json"})
        _proprio["total"] = round(_proprio["total"] + custo, 6)
        if ORIGEM in PESQUISAS:
            _proprio["pesquisa"] = round(_proprio["pesquisa"] + custo, 6)
        _proprio["chamadas"] += 1
        ep = "/".join(path.split("/")[:3])
        _proprio["por_endpoint"][ep] = round(_proprio["por_endpoint"].get(ep, 0) + custo, 6)
        po = _proprio.setdefault("por_origem", {})
        po[ORIGEM] = round(po.get(ORIGEM, 0) + custo, 6)
        try:
            _proprio["arq"].parent.mkdir(parents=True, exist_ok=True)
            _proprio["arq"].write_text(json.dumps({k: v for k, v in _proprio.items() if k not in ("arq", "dia")} | {"dia": dia}, ensure_ascii=False))
        except Exception:  # noqa: BLE001
            pass


# O Google Ads (keywords_data) aceita so 12 consultas por minuto na conta: seguramos em 10 para todas as threads juntas.
_LIMITE = {"keywords_data/google_ads": 10}
_janela: dict[str, list[float]] = {}
_trava = threading.Lock()


def _espera_vez(path: str) -> None:
    for prefixo, por_min in _LIMITE.items():
        if not path.startswith(prefixo):
            continue
        while True:
            with _trava:
                agora = time.time()
                usados = [t for t in _janela.get(prefixo, []) if agora - t < 60]
                if len(usados) < por_min:
                    usados.append(agora)
                    _janela[prefixo] = usados
                    return
                falta = 60 - (agora - usados[0]) + 0.5
                _janela[prefixo] = usados
            time.sleep(max(1.0, falta))


def _post(path: str, payload: list[dict[str, Any]]) -> list[dict[str, Any]]:
    from . import google_ads                      # palavras-chave: Google primeiro; sobra para o DataForSEO o que o Google nao entrega
    _g = google_ads.como_dataforseo(path, payload)
    if _g is not None:
        return _g
    for tentativa in range(6):
        _checar_limite(path)
        _espera_vez(path)
        r = requests.post(f"{API}/{path}", json=payload, timeout=120,
                          auth=(env("DATAFORSEO_LOGIN"), env("DATAFORSEO_PASSWORD")))
        if r.status_code == 429 and tentativa < 5:
            time.sleep(20 * (tentativa + 1))
            continue
        if r.status_code == 402:
            _marcar_sem_credito()
            raise LimiteDataForSEO("DataForSEO sem saldo (HTTP 402): consultas pausadas ate a recarga")
        if r.ok and _sem_credito_mem.get("t") is not None or (r.ok and SEM_CREDITO.exists()):
            _limpar_sem_credito()
        if not r.ok:
            raise RuntimeError(f"DataForSEO {path}: HTTP {r.status_code} {r.text[:400]}")
        data = r.json()
        task = (data.get("tasks") or [{}])[0]
        if task.get("status_code") == 40202 and tentativa < 5:  # limite por minuto: espera e tenta de novo
            time.sleep(20 * (tentativa + 1))
            continue
        try:
            _registrar_custo(path, float(data.get("cost") or task.get("cost") or 0))
        except Exception:  # noqa: BLE001
            pass
        if task.get("status_code") not in (20000, None):
            raise RuntimeError(f"DataForSEO: {task.get('status_code')} {task.get('status_message')}")
        return task.get("result") or []
    return []


def keyword_ideas(seeds: list[str], country: str, lang: str, limit: int = 300) -> list[dict[str, Any]]:
    """Ideias de palavras-chave a partir de ate 20 sementes (como o Planejador do Google)."""
    from . import google_ads                      # Google primeiro (gratis); DataForSEO so se o Google falhar
    if google_ads.enabled():
        try:
            return google_ads.keyword_ideas(seeds, country, lang, limit)
        except Exception as e:  # noqa: BLE001
            print(f"Google Ads indisponivel ({str(e)[:160]}); usando DataForSEO")
    rows = _post("keywords_data/google_ads/keywords_for_keywords/live", [{
        "keywords": [s[:80] for s in seeds[:20]],
        "location_code": LOCATIONS.get(country.upper(), 2840),
        "language_code": lang,
        "sort_by": "search_volume",
    }])
    out = []
    for r in rows:
        if not r.get("keyword"):
            continue
        out.append({
            "keyword": r["keyword"],
            "volume": r.get("search_volume") or 0,
            "competition": r.get("competition"),            # LOW / MEDIUM / HIGH (anuncios)
            "cpc": r.get("cpc"),
        })
    out.sort(key=lambda x: x["volume"], reverse=True)
    return out[:limit]


def _limpa_kw(k: str) -> str:
    """O Google Ads recusa ? ! , etc. e frases com mais de 10 palavras."""
    import re as _re
    return " ".join(_re.sub(r"[^\w\s\-]", " ", k, flags=_re.UNICODE).split()[:10])[:80]


def search_volume(keywords: list[str], country: str, lang: str) -> dict[str, int]:
    from . import google_ads                      # Google primeiro (gratis); DataForSEO so se o Google falhar
    if google_ads.enabled():
        try:
            return google_ads.search_volume(keywords, country, lang, _limpa_kw)
        except Exception as e:  # noqa: BLE001
            print(f"Google Ads indisponivel ({str(e)[:160]}); usando DataForSEO")
    limpos = {}
    for k in keywords[:1000]:
        c = _limpa_kw(k)
        if c:
            limpos.setdefault(c.lower(), []).append(k)
    rows = _post("keywords_data/google_ads/search_volume/live", [{
        "keywords": list(limpos)[:1000],
        "location_code": LOCATIONS.get(country.upper(), 2840),
        "language_code": lang,
    }])
    out = {}
    for r in rows:
        for orig in limpos.get(str(r.get("keyword", "")).lower(), [r.get("keyword")]):
            if orig:
                out[orig] = r.get("search_volume") or 0
    return out


def difficulty(keywords: list[str], country: str, lang: str) -> dict[str, int]:
    """Dificuldade organica 0-100 (quanto menor, mais facil ranquear)."""
    if not keywords:
        return {}
    try:
        result = _post("dataforseo_labs/google/bulk_keyword_difficulty/live", [{
            "keywords": keywords[:1000],
            "location_code": LOCATIONS.get(country.upper(), 2840),
            "language_code": lang,
        }])
    except RuntimeError as e:  # sem saldo/indisponivel: quem chamou segue so com os dados do Google
        print(f"Dificuldade do DataForSEO indisponivel ({str(e)[:90]}); seguindo sem ela")
        return {}
    items = (result[0].get("items") if result else None) or []
    return {i["keyword"]: i.get("keyword_difficulty") for i in items if i.get("keyword")}


def labs_ideas(seeds: list[str], country: str, lang: str, limit: int = 300) -> list[dict[str, Any]]:
    """DataForSEO Labs: ideias ja com volume e dificuldade numa chamada so."""
    result = _post("dataforseo_labs/google/keyword_ideas/live", [{
        "keywords": [s[:80] for s in seeds[:20]],
        "location_code": LOCATIONS.get(country.upper(), 2840),
        "language_code": lang, "limit": limit,
        "order_by": ["keyword_info.search_volume,desc"],
    }])
    items = (result[0].get("items") if result else None) or []
    out = []
    for it in items:
        info = it.get("keyword_info") or {}
        props = it.get("keyword_properties") or {}
        out.append({"keyword": it.get("keyword"), "volume": info.get("search_volume") or 0,
                    "competition": info.get("competition_level"), "cpc": info.get("cpc"),
                    "difficulty": props.get("keyword_difficulty")})
    return [o for o in out if o["keyword"]]


def opportunities(seeds: list[str], country: str, lang: str, top: int = 60) -> list[dict[str, Any]]:
    """Ideias + volume + dificuldade, ordenadas por oportunidade (volume alto, dificuldade baixa)."""
    try:
        ideas = keyword_ideas(seeds, country, lang)
    except RuntimeError as e:
        print(f"Google Ads indisponivel ({str(e)[:160]}); usando DataForSEO Labs")
        ideas = labs_ideas(seeds, country, lang)
        kd = {}
    else:
        try:
            kd = difficulty([i["keyword"] for i in ideas[:300]], country, lang)
        except RuntimeError as e:  # sem saldo no DataForSEO: segue so com o Google (dificuldade estimada pela concorrencia de anuncios)
            print(f"Dificuldade indisponivel ({str(e)[:100]}); seguindo so com dados do Google")
            kd = {}
    for i in ideas:
        if i.get("difficulty") is None:
            i["difficulty"] = kd.get(i["keyword"])
        if i["difficulty"] is None:  # estimativa: concorrencia de anuncios do Google (so um indicio de disputa)
            c = str(i.get("competition") or "").upper()
            i["difficulty"] = {"LOW": 30, "MEDIUM": 50, "HIGH": 70}.get(c, None)
    for i in ideas:
        d = i["difficulty"] if i["difficulty"] is not None else 50
        # sites pequenos: dificuldade pesa muito mais que volume
        i["score"] = round(math.log10(max(i["volume"], 1)) * ((100 - min(d, 100)) / 100) ** 2, 3)
    ideas = [i for i in ideas if i["volume"] >= 30]
    return sorted(ideas, key=lambda x: x["score"], reverse=True)[:top]


def dominio_real(it: dict[str, Any]) -> str:
    """Dominio de um resultado organico. O Google agora devolve links /goto: ai pega o site real pelo breadcrumb."""
    import re as _re
    from urllib.parse import urlparse as _up
    dom = (it.get("domain") or _up(it.get("url") or "").netloc or "").lower().replace("www.", "")
    if dom.startswith("google."):
        m = _re.match(r"https?://([^/\s›]+)", it.get("breadcrumb") or "")
        dom = (m.group(1) if m else it.get("website_name") or dom).lower().replace("www.", "")
    return dom
