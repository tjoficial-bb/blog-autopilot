"""Checagens antes de salvar: promessas proibidas, plagio e duplicacao interna."""
from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from typing import Any

import requests

from .config import env, load_compliance
from .wordpress import strip_html


NEGATIONS = {
    "de": r"\b(nicht|kein\w*|nein|ohne|weder|nie|unbelegt|verboten|vorsicht|warn\w*|versprech\w*)\b",
    "fr": r"\b(ne|pas|aucun\w*|jamais|sans|interdit\w*|méfie\w*|attention|promesse\w*)\b",
    "en": r"\b(not|no|never|neither|without|isn't|doesn't|don't|beware|avoid|claim\w*|promis\w*)\b",
    "es": r"\b(no|ningún|ninguna|nunca|sin|cuidado|evita\w*|prohibid\w*|promet\w*|promesa\w*)\b",
    "pt": r"\b(não|nao|nenhum\w*|nunca|sem|cuidado|evit\w*|proibid\w*|promet\w*|promessa\w*)\b",
}


def banned_claims(html_body: str, lang: str) -> list[str]:
    """Trechos com promessas proibidas. Ignora frases que negam/alertam ('kein Wundermittel')."""
    text = strip_html(html_body)
    neg = NEGATIONS.get(lang)
    hits = []
    for pattern in load_compliance().get(lang, []):
        for m in re.finditer(pattern, text, flags=re.I):
            if neg and re.search(neg, text[max(0, m.start() - 50): m.end() + 20], flags=re.I):
                continue
            start = max(0, m.start() - 60)
            hits.append(text[start: m.end() + 60].strip())
    return hits


def _shingles(text: str, k: int = 8) -> set[str]:
    words = re.findall(r"\w+", text.lower())
    return {" ".join(words[i:i + k]) for i in range(max(0, len(words) - k + 1))}


def internal_overlap(new_html: str, existing_texts: list[str]) -> float:
    """% maxima de trechos de 8 palavras repetidos de um post existente (0-1)."""
    new = _shingles(strip_html(new_html))
    if not new:
        return 0.0
    worst = 0.0
    for t in existing_texts:
        old = _shingles(t)
        if old:
            worst = max(worst, len(new & old) / len(new))
    return worst


def copyscape(html_body: str) -> dict[str, Any] | None:
    """Checagem de plagio na web (opcional; ~US$0,03 por artigo). None se nao configurado."""
    user, key = env("COPYSCAPE_USER", False), env("COPYSCAPE_KEY", False)
    if not user or not key:
        return None
    r = requests.post("https://www.copyscape.com/api/", data={
        "u": user, "k": key, "o": "csearch", "e": "UTF-8", "c": "3",
        "t": strip_html(html_body),
    }, timeout=120)
    r.raise_for_status()
    root = ET.fromstring(r.text)
    results = []
    for res in root.findall("result"):
        results.append({
            "url": res.findtext("url"),
            "percent": float(res.findtext("percentmatched") or 0),
        })
    return {"matches": results, "max_percent": max([x["percent"] for x in results], default=0.0)}
