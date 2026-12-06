"""Chamadas ao Claude com saida estruturada (JSON garantido pelo schema)."""
from __future__ import annotations

import copy
import json
import os
import time
from typing import Any

import anthropic

from .config import DATA_DIR, env

# US$ por milhao de tokens (entrada, saida). Haiku 5.5: prompts ate 100k tokens.
PRICES = {"claude-haiku-5-5": (0.10, 0.50), "claude-sonnet-5-5": (2.0, 10.0), "claude-opus-5-5": (4.0, 20.0)}


def _limpa_alerta() -> None:
    try:
        from .config import ROOT
        (ROOT / "data" / "alerta.json").unlink(missing_ok=True)
    except Exception:  # noqa: BLE001
        pass


class OrcamentoEsgotado(RuntimeError):
    """Limite de gasto do dia/mes atingido: o sistema para e deixa os pedidos na fila."""


def _run_id() -> str:
    return os.getenv("GITHUB_RUN_ID") or "local"


def _partes(prefixo: str) -> list[dict]:
    pasta = DATA_DIR / "custos"
    return [json.loads(f.read_text()) for f in sorted(pasta.glob(f"{prefixo}*.json"))] if pasta.exists() else []


def gasto(periodo: str) -> float:
    """Gasto registrado num dia (AAAA-MM-DD) ou mes (AAAA-MM), somando todas as execucoes."""
    return round(sum(p.get("usd", 0) for p in _partes(periodo)), 4)


def orcamento() -> dict:
    f = DATA_DIR / "orcamento.json"
    o = json.loads(f.read_text()) if f.exists() else {}
    return {"diario": float(o.get("diario", 3)), "mensal": float(o.get("mensal", 40))}


def checar_orcamento() -> None:
    from datetime import date
    o, hoje = orcamento(), date.today()
    if gasto(hoje.isoformat()) >= o["diario"]:
        raise OrcamentoEsgotado(f"Orcamento do dia atingido (US$ {o['diario']:.2f}): o resto fica na fila para amanha")
    if gasto(hoje.strftime("%Y-%m")) >= o["mensal"]:
        raise OrcamentoEsgotado(f"Orcamento do mes atingido (US$ {o['mensal']:.2f}): o resto fica na fila")


def record(msg: Any, model: str, tag: str = "") -> float:
    """Registra o custo da chamada (um arquivo por execucao, para nada se perder) e o total do mes."""
    _limpa_alerta()
    try:
        from datetime import date
        u = msg.usage
        cw = getattr(u, "cache_creation_input_tokens", 0) or 0
        cr = getattr(u, "cache_read_input_tokens", 0) or 0
        pin, pout = PRICES.get(model, (2.0, 10.0))
        cw_p, cr_p = pin * 1.25, pin * 0.1
        if model == "claude-haiku-5-5":
            longo = (u.input_tokens or 0) + cw + cr > 100_000
            pin, pout, cw_p, cr_p = (0.50, 2.50, 0.625, 0.05) if longo else (0.10, 0.50, 0.125, 0.01)
        usd = ((u.input_tokens or 0) * pin + cw * cw_p + cr * cr_p + (u.output_tokens or 0) * pout) / 1e6
        searches = getattr(getattr(u, "server_tool_use", None), "web_search_requests", 0) or 0
        usd += searches * 0.01
        hoje = date.today().isoformat()
        pasta = DATA_DIR / "custos"
        pasta.mkdir(parents=True, exist_ok=True)
        f = pasta / f"{hoje}-{_run_id()}.json"
        parte = json.loads(f.read_text()) if f.exists() else {"dia": hoje, "usd": 0.0, "chamadas": 0, "buscas": 0, "por_tarefa": {}}
        parte["usd"] = round(parte["usd"] + usd, 5)
        parte["chamadas"] += 1
        parte["buscas"] += searches
        parte["por_tarefa"][tag or "outros"] = round(parte["por_tarefa"].get(tag or "outros", 0) + usd, 5)
        f.write_text(json.dumps(parte, indent=1))
        # resumo do mes (para o painel), recalculado a partir das partes
        mes = hoje[:7]
        resumo = json.loads((DATA_DIR / "custos.json").read_text()) if (DATA_DIR / "custos.json").exists() else {}
        partes = _partes(mes)
        tarefas: dict[str, float] = {}
        for pt in partes:
            for k, v in pt.get("por_tarefa", {}).items():
                tarefas[k] = round(tarefas.get(k, 0) + v, 4)
        resumo[mes] = {"usd": round(sum(p["usd"] for p in partes), 4), "chamadas": sum(p["chamadas"] for p in partes),
                       "buscas": sum(p.get("buscas", 0) for p in partes), "por_tarefa": tarefas,
                       "por_dia": {d: round(sum(p["usd"] for p in partes if p["dia"] == d), 4) for d in sorted({p["dia"] for p in partes})}}
        (DATA_DIR / "custos.json").write_text(json.dumps(resumo, indent=2))
        return usd
    except Exception:  # noqa: BLE001
        return 0.0


_client: anthropic.Anthropic | None = None


def client() -> anthropic.Anthropic:
    global _client
    if _client is None:
        _client = anthropic.Anthropic(api_key=env("ANTHROPIC_API_KEY"))
    return _client


def _strict(schema: dict[str, Any]) -> dict[str, Any]:
    """Structured outputs exige additionalProperties=false e todos os campos em required."""
    s = copy.deepcopy(schema)

    def walk(node: Any) -> None:
        if isinstance(node, dict):
            if node.get("type") == "object" or "properties" in node:
                node["additionalProperties"] = False
                node["required"] = list(node.get("properties", {}).keys())
            for v in node.values():
                walk(v)
        elif isinstance(node, list):
            for v in node:
                walk(v)

    walk(s)
    return s


# o modelo economico "pensa" por padrao e gastava ate 10 mil dos 12-16 mil tokens antes de escrever o texto
# (resposta cortada em ~metade dos artigos). Para texto estruturado nao precisa: desliga.
_SEM_PENSAR: dict[str, Any] = {"thinking": {"type": "disabled"}}


def structured(
    prompt: str,
    schema: dict[str, Any],
    *,
    system: str = "",
    model: str = "claude-haiku-5-5",
    max_tokens: int = 16000,
    tag: str = "",
) -> dict[str, Any]:
    """Pede ao Claude uma resposta que segue exatamente o JSON schema dado."""
    checar_orcamento()
    last_err: Exception | None = None
    for attempt in range(4):
        try:
            # streaming evita timeout em respostas longas (artigos grandes)
            with client().messages.stream(
                model=model,
                max_tokens=max_tokens,
                system=[{"type": "text", "text": system, "cache_control": {"type": "ephemeral"}}]
                if system else anthropic.NOT_GIVEN,
                output_config={"format": {"type": "json_schema", "schema": _strict(schema)}},
                messages=[{"role": "user", "content": prompt}],
                **_SEM_PENSAR,
            ) as stream:
                msg = stream.get_final_message()
            record(msg, model, tag)
            text = "".join(b.text for b in msg.content if getattr(b, "type", "") == "text")
            if msg.stop_reason == "max_tokens":
                _blocos = [getattr(b, "type", "?") for b in msg.content]
                _fim = text[-220:].replace("\n", " ")
                raise RuntimeError(f"Resposta cortada (max_tokens); aumente max_tokens | saida={getattr(msg.usage, 'output_tokens', '?')} "
                                   f"blocos={_blocos} chars={len(text)} fim='{_fim}'")
            return json.loads(text)
        except (anthropic.RateLimitError, anthropic.APIConnectionError,
                anthropic.InternalServerError, json.JSONDecodeError) as e:
            last_err = e
            time.sleep(10 * (attempt + 1))
        except anthropic.BadRequestError as e:
            if "thinking" in str(e).lower() and _SEM_PENSAR:
                _SEM_PENSAR.clear()  # esta versao/modelo nao aceita: segue sem o parametro
                continue
            raise
        except Exception as e:  # noqa: BLE001  conexao cortada no meio do streaming (httpx RemoteProtocolError etc.)
            if "max_tokens" in str(e) or not any(w in type(e).__name__ for w in ("Protocol", "Connect", "Timeout", "Read")):
                raise
            last_err = e
            time.sleep(10 * (attempt + 1))
    raise RuntimeError(f"Falha ao chamar o Claude: {last_err}")
