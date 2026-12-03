"""Chamadas ao Claude com saida estruturada (JSON garantido pelo schema)."""
from __future__ import annotations

import copy
import json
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


def record(msg: Any, model: str, tag: str = "") -> float:
    _limpa_alerta()
    """Soma o custo da chamada em data/custos.json (por mes e por tipo de tarefa)."""
    try:
        from datetime import date
        u = msg.usage
        inp = (u.input_tokens or 0) + (getattr(u, "cache_creation_input_tokens", 0) or 0) * 1.25 \
            + (getattr(u, "cache_read_input_tokens", 0) or 0) * 0.1
        pin, pout = PRICES.get(model, (2.0, 10.0))
        if model == "claude-haiku-5-5" and (u.input_tokens or 0) > 100_000:
            pin, pout = 0.50, 2.50
        usd = inp / 1e6 * pin + (u.output_tokens or 0) / 1e6 * pout
        searches = getattr(getattr(u, "server_tool_use", None), "web_search_requests", 0) or 0
        usd += searches * 0.01
        f = DATA_DIR / "custos.json"
        data = json.loads(f.read_text()) if f.exists() else {}
        m = data.setdefault(date.today().strftime("%Y-%m"), {"usd": 0.0, "chamadas": 0, "por_tarefa": {}})
        m["usd"] = round(m["usd"] + usd, 4)
        m["chamadas"] += 1
        m["por_tarefa"][tag or "outros"] = round(m["por_tarefa"].get(tag or "outros", 0) + usd, 4)
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(json.dumps(data, indent=2))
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
            ) as stream:
                msg = stream.get_final_message()
            record(msg, model, tag)
            text = "".join(b.text for b in msg.content if getattr(b, "type", "") == "text")
            if msg.stop_reason == "max_tokens":
                raise RuntimeError("Resposta cortada (max_tokens); aumente max_tokens")
            return json.loads(text)
        except (anthropic.RateLimitError, anthropic.APIConnectionError,
                anthropic.InternalServerError, json.JSONDecodeError) as e:
            last_err = e
            time.sleep(10 * (attempt + 1))
        except Exception as e:  # noqa: BLE001  conexao cortada no meio do streaming (httpx RemoteProtocolError etc.)
            if "max_tokens" in str(e) or not any(w in type(e).__name__ for w in ("Protocol", "Connect", "Timeout", "Read")):
                raise
            last_err = e
            time.sleep(10 * (attempt + 1))
    raise RuntimeError(f"Falha ao chamar o Claude: {last_err}")
