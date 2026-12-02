"""Chamadas ao Claude com saida estruturada (JSON garantido pelo schema)."""
from __future__ import annotations

import copy
import json
import time
from typing import Any

import anthropic

from .config import env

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
    model: str = "claude-sonnet-5-5",
    max_tokens: int = 16000,
) -> dict[str, Any]:
    """Pede ao Claude uma resposta que segue exatamente o JSON schema dado."""
    last_err: Exception | None = None
    for attempt in range(4):
        try:
            # streaming evita timeout em respostas longas (artigos grandes)
            with client().messages.stream(
                model=model,
                max_tokens=max_tokens,
                system=system or anthropic.NOT_GIVEN,
                output_config={"format": {"type": "json_schema", "schema": _strict(schema)}},
                messages=[{"role": "user", "content": prompt}],
            ) as stream:
                msg = stream.get_final_message()
            text = "".join(b.text for b in msg.content if getattr(b, "type", "") == "text")
            if msg.stop_reason == "max_tokens":
                raise RuntimeError("Resposta cortada (max_tokens); aumente max_tokens")
            return json.loads(text)
        except (anthropic.RateLimitError, anthropic.APIConnectionError,
                anthropic.InternalServerError, json.JSONDecodeError) as e:
            last_err = e
            time.sleep(10 * (attempt + 1))
    raise RuntimeError(f"Falha ao chamar o Claude: {last_err}")
