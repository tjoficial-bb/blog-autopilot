"""Consumo dos servicos pagos, num lugar so (data/consumo.json), atualizado no fim de toda execucao.

- Claude: gasto real de cada chamada (registrado pelo sistema) + saldo estimado a partir da ultima recarga
  informada no painel. Com o secret ANTHROPIC_ADMIN_KEY (chave de administrador do Console), usa tambem o
  relatorio oficial de custo da Anthropic.
- DataForSEO: saldo real direto da API (gratis); gasto do dia e do mes pela diferenca de saldo.
- NeuronWriter: analises usadas no mes / limite do plano.
- GitHub Actions: minutos usados no mes (estimativa do sistema) e quanto passa do que o plano inclui.
"""
from __future__ import annotations

import os
from datetime import date, datetime, timedelta, timezone

import requests

from . import dataforseo
from .config import DATA_DIR
from .storage import read_json, write_json

NEURON_LIMITE = 75
GITHUB_INCLUIDO = 3000
GITHUB_USD_MIN = 0.006


def _claude() -> dict:
    custos = read_json(DATA_DIR / "custos.json", {})
    mes = date.today().strftime("%Y-%m")
    hoje = date.today().isoformat()
    m = custos.get(mes) or {}
    from .llm import gasto as _g
    # mesmo numero que o painel usa ao registrar a recarga (soma do resumo mensal)
    total = round(sum(float((v or {}).get("usd", 0)) for v in custos.values() if isinstance(v, dict)), 4)
    saldos = read_json(DATA_DIR / "saldos.json", {})
    rec = saldos.get("claude") or {}
    out = {"mes": _g(mes), "hoje": _g(hoje),
           "chamadas_mes": m.get("chamadas", 0), "buscas_web_mes": m.get("buscas", 0),
           "por_tarefa": dict(sorted((m.get("por_tarefa") or {}).items(), key=lambda x: -x[1])[:8]),
           "por_dia": m.get("por_dia") or {}, "total_registrado": total, "limites": read_json(DATA_DIR / "orcamento.json", {})}
    if rec.get("valor") is not None:
        gasto = max(0.0, total - float(rec.get("base", 0)))
        out["recarga"] = rec
        out["gasto_desde_recarga"] = round(gasto, 4)
        out["saldo_estimado"] = round(float(rec["valor"]) - gasto, 2)
    key = os.getenv("ANTHROPIC_ADMIN_KEY")
    if key:  # relatorio oficial (chave de administrador)
        try:
            ini = date.today().replace(day=1)
            r = requests.get("https://api.anthropic.com/v1/organizations/cost_report", timeout=60,
                             headers={"x-api-key": key, "anthropic-version": "2023-06-01"},
                             params={"starting_at": f"{ini.isoformat()}T00:00:00Z", "bucket_width": "1d"})
            if r.ok:
                usd = 0.0
                for b in r.json().get("data") or []:
                    for res in b.get("results") or []:
                        usd += float(res.get("amount") or 0) / 100  # centavos
                out["oficial_mes"] = round(usd, 2)
            else:
                out["oficial_erro"] = f"{r.status_code}"
        except Exception as e:  # noqa: BLE001
            out["oficial_erro"] = str(e)[:100]
    return out


def _dataforseo() -> dict:
    if not dataforseo.enabled():
        return {"conectado": False}
    r = requests.get(f"{dataforseo.API}/appendix/user_data", timeout=60,
                     auth=(os.getenv("DATAFORSEO_LOGIN"), os.getenv("DATAFORSEO_PASSWORD")))
    r.raise_for_status()
    res = ((r.json().get("tasks") or [{}])[0].get("result") or [{}])[0]
    money = res.get("money") or {}
    saldo, dep = float(money.get("balance") or 0), float(money.get("total") or 0)
    hist = read_json(DATA_DIR / "consumo_dataforseo.json", {})
    hoje, mes = date.today().isoformat(), date.today().strftime("%Y-%m")
    hist.setdefault(hoje, {"saldo": saldo, "depositado": dep})
    hist.setdefault(mes, {"saldo": saldo, "depositado": dep})
    write_json(DATA_DIR / "consumo_dataforseo.json", {k: v for k, v in hist.items() if k >= (date.today() - timedelta(days=62)).isoformat()[:7]})

    def gasto(ref: dict) -> float:
        return round(max(0.0, ref["saldo"] + (dep - ref["depositado"]) - saldo), 4)
    return {"conectado": True, "saldo": round(saldo, 2), "depositado_total": round(dep, 2),
            "gasto_hoje": gasto(hist[hoje]), "gasto_mes": gasto(hist[mes]), "controle": _controle_dfs()}


def _controle_dfs() -> dict:
    """Gasto registrado por tarefa (a cada consulta paga) e os limites por dia."""
    hoje = dataforseo.hoje_br()
    dias = {}
    for i in range(7):
        d = (datetime.now(timezone(timedelta(hours=-3))) - timedelta(days=i)).strftime("%Y-%m-%d")
        g = dataforseo.gasto_do_dia(d)
        if g["chamadas"]:
            dias[d] = {"total": g["total"], "chamadas": g["chamadas"], "por_origem": g["por_origem"], "por_endpoint": g["por_endpoint"]}
    return {"limites": dataforseo.limites(), "hoje": dataforseo.gasto_do_dia(hoje), "dias": dias}


def run() -> dict:
    out = {"atualizado": datetime.now(timezone(timedelta(hours=-3))).isoformat(timespec="seconds")}
    try:
        out["claude"] = _claude()
    except Exception as e:  # noqa: BLE001
        out["claude"] = {"erro": str(e)[:150]}
    try:
        out["dataforseo"] = _dataforseo()
    except Exception as e:  # noqa: BLE001
        out["dataforseo"] = {"erro": str(e)[:150]}
    mes = date.today().strftime("%Y-%m")
    out["neuronwriter"] = {"usados": read_json(DATA_DIR / "neuron_usage.json", {}).get(mes, 0), "limite": NEURON_LIMITE}
    mn = read_json(DATA_DIR / "minutos.json", {})
    usados = int(mn.get("usados") or 0)
    out["github"] = {"usados": usados, "limite_sistema": mn.get("limite"), "incluidos": GITHUB_INCLUIDO,
                     "excedente_min": max(0, usados - GITHUB_INCLUIDO),
                     "excedente_usd": round(max(0, usados - GITHUB_INCLUIDO) * GITHUB_USD_MIN, 2),
                     "por_acao": mn.get("por_acao") or {}}
    out["gratis"] = [
        {"nome": "Google Search Console", "uso": "cliques, posições, indexação", "ligado": bool(os.getenv("GSC_JSON") or os.getenv("GSC_SERVICE_ACCOUNT_JSON"))},
        {"nome": "Bing Webmaster", "uso": "Bing, backlinks, envio de URLs", "ligado": bool(os.getenv("BING_API_KEY"))},
        {"nome": "Google PageSpeed", "uso": "velocidade no celular", "ligado": bool(os.getenv("PAGESPEED_API_KEY"))},
        {"nome": "Pexels / Pixabay", "uso": "imagens dos artigos", "ligado": bool(os.getenv("PEXELS_API_KEY") or os.getenv("PIXABAY_API_KEY"))},
        {"nome": "Digistore24", "uso": "links de afiliado e vendas", "ligado": bool(os.getenv("DIGISTORE24_API_KEY"))},
    ]
    write_json(DATA_DIR / "consumo.json", out)
    return out
