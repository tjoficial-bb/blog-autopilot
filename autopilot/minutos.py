"""Controle dos minutos do GitHub Actions: registra quanto cada execucao usou e trava o trabalho pesado
quando o limite do mes chega perto (o GitHub cobra os minutos alem do plano)."""
from __future__ import annotations

import json
import math
import os
import time
from datetime import date

from .config import ROOT

PASTA = ROOT / "data" / "minutos"


def limite() -> int:
    f = ROOT / "data" / "orcamento.json"
    o = json.loads(f.read_text()) if f.exists() else {}
    mes = date.today().strftime("%Y-%m")
    return int((o.get("minutos_por_mes") or {}).get(mes) or o.get("minutos_mes", 2500))


def usados(mes: str | None = None) -> int:
    mes = mes or date.today().strftime("%Y-%m")
    if not PASTA.exists():
        return 0
    return sum(json.loads(f.read_text()).get("min", 0) for f in PASTA.glob(f"{mes}*.json"))


def registrar(acao: str) -> int:
    """Chamado no fim de cada execucao. +1 minuto pela preparacao da maquina (o GitHub arredonda para cima)."""
    t0 = float(os.getenv("BAP_T0") or time.time())
    minutos = math.ceil((time.time() - t0) / 60) + 1
    PASTA.mkdir(parents=True, exist_ok=True)
    hoje = date.today().isoformat()
    (PASTA / f"{hoje}-{os.getenv('GITHUB_RUN_ID', 'local')}.json").write_text(
        json.dumps({"dia": hoje, "acao": acao or "rotina", "min": minutos}))
    mes = hoje[:7]
    resumo: dict = {"mes": mes, "usados": 0, "limite": limite(), "por_acao": {}, "por_dia": {}}
    for f in sorted(PASTA.glob(f"{mes}*.json")):
        p = json.loads(f.read_text())
        resumo["usados"] += p["min"]
        resumo["por_acao"][p["acao"]] = resumo["por_acao"].get(p["acao"], 0) + p["min"]
        resumo["por_dia"][p["dia"]] = resumo["por_dia"].get(p["dia"], 0) + p["min"]
    (ROOT / "data" / "minutos.json").write_text(json.dumps(resumo, indent=1))
    return minutos


def pode_trabalho_pesado() -> bool:
    return usados() < limite()
