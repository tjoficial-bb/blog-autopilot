"""Cliente da API do NeuronWriter (v0.5).

Docs: https://neuronwriter.com/faqs/neuronwriter-api-how-to-use/
Atencao: cada /new-query gasta 1 analise do seu limite mensal.
"""
from __future__ import annotations

import re
import time
from typing import Any

import requests

from .config import env

API = "https://app.neuronwriter.com/neuron-api/0.5/writer"


class Neuron:
    def __init__(self) -> None:
        self.headers = {
            "X-API-KEY": env("NEURONWRITER_API_KEY"),
            "Accept": "application/json",
            "Content-Type": "application/json",
        }

    def _post(self, method: str, payload: dict[str, Any]) -> Any:
        r = requests.post(f"{API}/{method}", headers=self.headers, json=payload, timeout=120)
        r.raise_for_status()
        return r.json()

    def list_projects(self) -> list[dict[str, Any]]:
        return self._post("list-projects", {})

    def find_query(self, project: str, keyword: str, language: str, engine: str) -> str | None:
        """Reaproveita uma analise ja existente (nao gasta credito)."""
        try:
            rows = self._post("list-queries", {"project": project, "keyword": keyword,
                                               "language": language, "engine": engine})
        except requests.HTTPError:
            return None
        for row in rows or []:
            if row.get("keyword", "").lower() == keyword.lower():
                return row["query"]
        return None

    def new_query(self, project: str, keyword: str, language: str, engine: str,
                  competitors_mode: str = "top-intent") -> dict[str, Any]:
        return self._post("new-query", {
            "project": project, "keyword": keyword, "language": language,
            "engine": engine, "competitors_mode": competitors_mode,
        })

    def wait_ready(self, query_id: str, timeout_s: int = 600) -> dict[str, Any]:
        start = time.time()
        while time.time() - start < timeout_s:
            data = self._post("get-query", {"query": query_id})
            if data.get("status") == "ready":
                return data
            if data.get("status") == "not found":
                raise RuntimeError(f"Query {query_id} nao encontrada no NeuronWriter")
            time.sleep(20)
        raise TimeoutError("NeuronWriter demorou demais para analisar a palavra-chave")

    def evaluate(self, query_id: str, html: str, title: str, description: str) -> float:
        data = self._post("evaluate-content", {"query": query_id, "html": html,
                                               "title": title, "description": description})
        return float(data.get("content_score", 0))

    def import_content(self, query_id: str, html: str, title: str, description: str) -> float:
        """Salva o texto final no editor do NeuronWriter (para voce ver/ajustar la)."""
        data = self._post("import-content", {"query": query_id, "html": html,
                                             "title": title, "description": description})
        return float(data.get("content_score", 0))


def brief_from_query(data: dict[str, Any]) -> dict[str, Any]:
    """Resume o retorno do /get-query num briefing compacto para o Claude."""
    terms_txt = data.get("terms_txt", {}) or {}
    ideas = data.get("ideas", {}) or {}
    metrics = data.get("metrics", {}) or {}
    terms = data.get("terms", {}) or {}

    def q(items: Any) -> list[str]:
        out = []
        for it in items or []:
            out.append(it.get("q") if isinstance(it, dict) else str(it))
        return [x for x in out if x][:15]

    content_terms = []
    for t in (terms.get("content_basic") or [])[:60]:
        if isinstance(t, dict):
            content_terms.append({"t": t.get("t"), "uses": t.get("sugg_usage") or t.get("usage_pc")})
    # termos extras: necessarios para notas acima de ~85 (meta 100)
    for t in (terms.get("content_extended") or [])[:50]:
        if isinstance(t, dict):
            content_terms.append({"t": t.get("t"), "uses": t.get("sugg_usage") or [1, 1]})
    entities = [e.get("t") for e in (terms.get("entities") or [])[:25] if isinstance(e, dict)]

    return {
        "word_count_target": (metrics.get("word_count") or {}).get("target"),
        "title_terms": terms_txt.get("title"),
        "h1_terms": terms_txt.get("h1"),
        "h2_terms": terms_txt.get("h2"),
        "content_terms": content_terms or terms_txt.get("content_basic"),
        "entities": entities,
        "questions": q(ideas.get("people_also_ask")) + q(ideas.get("suggest_questions"))
        + q(ideas.get("content_questions")),
        "competitors": [
            {"rank": c.get("rank"), "title": c.get("title"), "url": c.get("url")}
            for c in (data.get("competitors") or [])[:10]
        ],
    }


def _terms(value: Any) -> list[str]:
    """Aceita lista de dicts {'t': ...}, lista de textos ou texto com um termo por linha."""
    out: list[str] = []
    if isinstance(value, str):
        for line in value.splitlines():
            term = re.split(r"[:\t]| - |\(", line)[0].strip(" -•*")
            if term:
                out.append(term)
    elif isinstance(value, list):
        for t in value:
            term = t.get("t") if isinstance(t, dict) else str(t)
            if term:
                out.append(term)
    return out


def underused_terms(brief: dict[str, Any], text: str) -> list[str]:
    """Termos que aparecem menos vezes do que o NeuronWriter recomenda (o que falta para chegar a 100)."""
    low = text.lower()
    out = []
    for t in brief.get("content_terms") or []:
        if not isinstance(t, dict) or not t.get("t"):
            continue
        uses = t.get("uses")
        minimo = uses[0] if isinstance(uses, (list, tuple)) and uses else None
        if isinstance(minimo, (int, float)) and minimo > 1:
            n = low.count(str(t["t"]).lower())
            if 0 < n < minimo:
                out.append(f"{t['t']} (aparece {n}x; usar ~{int(minimo)}x no total)")
    return out[:30]


def missing_terms(brief: dict[str, Any], text: str) -> list[str]:
    """Termos recomendados (conteudo, H2 e titulo) que ainda nao aparecem no texto + termos pouco usados."""
    low = text.lower()
    seen, out = set(), []
    for key in ("content_terms", "h2_terms", "h1_terms", "entities"):
        for term in _terms(brief.get(key)):
            k = term.lower()
            if k not in seen and k not in low:
                seen.add(k)
                out.append(term)
    return out[:50] + underused_terms(brief, text)
