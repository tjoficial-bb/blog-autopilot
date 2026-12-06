"""Briefing proprio (sem gastar credito do NeuronWriter).

Usado quando os creditos do mes estao acabando ou o NeuronWriter falha.
O Claude pesquisa o top do Google no pais do blog (busca na web) e monta um briefing
no MESMO formato do NeuronWriter: termos, H2, entidades, perguntas e tamanho-alvo.
A nota passa a ser a "cobertura" desses termos no texto (0-100), com a mesma meta.
"""
from __future__ import annotations

import json
from datetime import date
from typing import Any

from . import llm
from .config import DATA_DIR, Blog
from .storage import read_json, write_json

BRIEF_SCHEMA = {
    "type": "object",
    "properties": {
        "word_count_target": {"type": "integer", "description": "media de palavras do top 5 + 10%"},
        "title_terms": {"type": "string"},
        "h2_terms": {"type": "array", "items": {"type": "string"},
                     "description": "subtemas/H2 que os melhores resultados cobrem"},
        "content_terms": {"type": "array", "items": {"type": "object", "properties": {
            "t": {"type": "string"}, "uses": {"type": "string", "description": "ex.: 2-4"}},
            "required": ["t", "uses"]},
            "description": "40-60 termos e expressoes (no idioma do blog) que um texto completo usa"},
        "entities": {"type": "array", "items": {"type": "string"}},
        "questions": {"type": "array", "items": {"type": "string"},
                      "description": "perguntas reais (People also ask / foruns)"},
        "competitors": {"type": "array", "items": {"type": "object", "properties": {
            "rank": {"type": "integer"}, "title": {"type": "string"}, "url": {"type": "string"}},
            "required": ["rank", "title", "url"]}},
        "gaps": {"type": "array", "items": {"type": "string"},
                 "description": "o que os concorrentes NAO cobrem bem (para superar o top)"},
    },
    "required": ["word_count_target", "title_terms", "h2_terms", "content_terms", "entities", "questions",
                 "competitors", "gaps"],
}

USAGE_FILE = DATA_DIR / "neuron_usage.json"


def neuron_credits_left(limit: int) -> int:
    usage = read_json(USAGE_FILE, {})
    return limit - int(usage.get(date.today().strftime("%Y-%m"), 0))


def register_neuron_use() -> None:
    usage = read_json(USAGE_FILE, {})
    m = date.today().strftime("%Y-%m")
    usage[m] = int(usage.get(m, 0)) + 1
    write_json(USAGE_FILE, usage)


def build(blog: Blog, keyword: str) -> dict[str, Any]:
    """Pesquisa o top do Google com a ferramenta de busca do Claude e devolve o briefing."""
    prompt = f"""Analise a SERP do Google ({blog.country}, idioma {blog.language_code}) para: "{keyword}".
Pesquise na web os 5-8 primeiros resultados organicos e as perguntas relacionadas.
Anote: titulos, H2 que todos cobrem, termos e expressoes que se repetem, entidades
(substancias, orgaos, estudos, instituicoes), tamanho aproximado dos textos e o que falta neles.
Responda com um resumo detalhado em texto (vou estruturar depois)."""
    notes = ""
    from datetime import datetime as _dt
    from .storage import read_json as _rj, write_json as _wj
    import hashlib, re as _re
    _ch = _re.sub(r"[^a-z0-9]+", "-", keyword.lower()).strip("-")[:60] or "x"
    _arq = blog.data_dir / "pesquisas" / f"serp-{blog.language_code}-{_ch}-{hashlib.md5(_ch.encode()).hexdigest()[:6]}.json"
    _c = _rj(_arq, {})
    try:
        if _c.get("briefing") and (_dt.now() - _dt.fromisoformat(_c["data"])).days < 120:
            return _c["briefing"]
    except Exception:  # noqa: BLE001
        pass
    try:
        llm.checar_orcamento()
        resp = llm.client().messages.create(
            model=blog.model, max_tokens=3000,
            tools=[{"type": blog.get("web_search_tool", "web_search_20250305"), "name": "web_search", "max_uses": 1}],
            messages=[{"role": "user", "content": prompt}])
        llm.record(resp, blog.model, "briefing")
        notes = "\n".join(b.text for b in resp.content if getattr(b, "type", "") == "text")
    except Exception as e:  # noqa: BLE001
        notes = f"(busca indisponivel: {e}) Use seu conhecimento do tema."
    _idioma = {"en": "English", "pt": "Portuguese", "de": "German", "fr": "French", "es": "Spanish",
               "it": "Italian"}.get(str(blog.language_code)[:2], str(blog.language_code))
    structured = llm.structured(
        f"Monte o briefing de SEO para \"{keyword}\" ({blog.language_code}-{blog.country}) a partir destas notas "
        f"da SERP. IMPORTANTE: TODOS os termos, H2, entidades e perguntas devem estar em {_idioma} "
        f"(o idioma do blog e do publico), mesmo que estas instrucoes estejam em portugues. "
        f"Meta de palavras: use word_count_target entre {blog.get('word_count_min', 1500)} e "
        f"{blog.get('word_count_max', 2800)}.\n\n{notes}", BRIEF_SCHEMA, model=blog.model, max_tokens=8000)
    structured["source"] = "claude"
    if "busca indisponivel" not in notes:
        _wj(_arq, {"data": _dt.now().isoformat(timespec="seconds"), "keyword": keyword, "briefing": structured})
    return structured


def coverage_score(brief: dict[str, Any], text: str) -> float:
    """Nota 0-100 no estilo NeuronWriter: % dos termos, H2 e entidades presentes no texto."""
    low = text.lower()
    terms = [t["t"] for t in brief.get("content_terms", []) if isinstance(t, dict) and t.get("t")]
    terms += list(brief.get("entities", [])) + list(brief.get("h2_terms", []))[:10]
    terms = [t for t in terms if t]
    if not terms:
        return 0.0
    hit = sum(1 for t in terms if t.lower() in low)
    return round(100 * hit / len(terms), 1)


def dump(brief: dict[str, Any]) -> str:
    return json.dumps(brief, ensure_ascii=False)[:20000]
