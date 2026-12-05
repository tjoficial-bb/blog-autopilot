"""Concorrentes de um site de aluguel: quem aparece nas primeiras posicoes na cidade, o que cada um faz e o que da para fazer melhor.

analisar(blog, keyword): busca o Google NA cidade (DataForSEO), abre os 5 primeiros concorrentes e guarda:
  posicao, dominio, titulo, tamanho do texto, titulos (H2/H3), bairros citados, contato, FAQ, formulario, preco, schema.
evolucao(blog, keyword): compara com a leitura anterior (quem subiu, quem caiu, quem entrou) e onde esta o nosso site.
termos(...): palavras que se repetem nos titulos dos concorrentes = candidatas a novas pautas.

Saida: data/<site>/concorrentes/<slug>-<data>.json (uma leitura por semana), o painel e o relatorio leem.
"""
from __future__ import annotations

import re
from collections import Counter
from datetime import date
from urllib.parse import urlparse

from . import dataforseo, http
from .storage import read_json, write_json

from .aluguel import _local, _cidade, slug

TAG = re.compile(r"<[^>]+>")
STOP = {"de", "do", "da", "em", "e", "para", "com", "o", "a", "os", "as", "um", "uma", "no", "na", "por", "que", "como", "se",
        "ou", "mais", "ao", "dos", "das", "seu", "sua", "belo", "horizonte", "bh", "mg", "sobre", "quando", "onde"}


def _txt(h: str) -> str:
    h = re.sub(r"<(script|style)[^>]*>.*?</\1>", " ", h, flags=re.S | re.I)
    return re.sub(r"\s+", " ", TAG.sub(" ", h)).strip()


def _dominio(url: str) -> str:
    return urlparse(url or "").netloc.lower().replace("www.", "")


def _serp(keyword: str, cidade: str) -> list[dict]:
    nome, uf, _ = _cidade(cidade)
    rows = dataforseo._post("serp/google/organic/live/regular", [{"keyword": keyword, **_local(nome, uf), "depth": 10}])
    out = []
    for it in (rows[0].get("items") or []) if rows else []:
        if it.get("type") != "organic" or not it.get("url"):
            continue
        out.append({"posicao": it.get("rank_group"), "url": it["url"], "dominio": dataforseo.dominio_real(it),
                    "titulo": it.get("title") or "", "trecho": it.get("description") or ""})
    return out[:10]


def _pagina(url: str, cidade_nome: str) -> dict:
    """O que a pagina faz: tamanho, titulos, bairros, contato, FAQ, formulario, preco, dados estruturados."""
    try:
        r = http.get(url, headers={"User-Agent": "Mozilla/5.0 (compatible; blog-autopilot)"}, total=20)
        html = r.text if r.ok else ""
    except Exception:  # noqa: BLE001
        html = ""
    if not html:
        return {"abriu": False}
    corpo = _txt(re.sub(r"<(nav|footer|header)[^>]*>.*?</\1>", " ", html, flags=re.S | re.I))
    h2 = [_txt(x) for x in re.findall(r"<h2[^>]*>(.*?)</h2>", html, re.S | re.I)]
    h3 = [_txt(x) for x in re.findall(r"<h3[^>]*>(.*?)</h3>", html, re.S | re.I)]
    low = corpo.lower()
    return {"abriu": True, "palavras": len(corpo.split()), "h2": h2[:25], "h3": h3[:25],
            "bairros_citados": len(re.findall(r"\bbairro", low)), "cita_cidade": low.count(cidade_nome.lower()),
            "whatsapp": "whatsapp" in low or "wa.me" in html.lower(), "telefone": bool(re.search(r"\(?\d{2}\)?\s?9?\d{4}-?\d{4}", corpo)),
            "faq": bool(re.search(r"perguntas frequentes|\bfaq\b", low)) or "FAQPage" in html,
            "formulario": "<form" in html.lower(), "preco_mencionado": "r$" in low,
            "schema_local": "LocalBusiness" in html or "Service" in html}


def analisar(blog, keyword: str, cidade: str) -> dict:
    """Leitura de hoje: quem esta no topo para a palavra na cidade e o que cada um faz."""
    meu = _dominio(blog.url)
    tops = _serp(keyword, cidade)
    for c in tops:
        c["meu"] = c["dominio"] == meu or c["dominio"].endswith("." + meu)
        if c["posicao"] and c["posicao"] <= 5 and not c["meu"]:
            c["pagina"] = _pagina(c["url"], _cidade(cidade)[0])
    palavras = Counter()
    for c in tops:
        for t in (c.get("titulo") or "").lower().split():
            t = re.sub(r"[^a-záéíóúâêôãõç0-9]", "", t)
            if len(t) > 2 and t not in STOP:
                palavras[t] += 1
        for h in (c.get("pagina") or {}).get("h2", []):
            for t in h.lower().split():
                t = re.sub(r"[^a-záéíóúâêôãõç0-9]", "", t)
                if len(t) > 3 and t not in STOP:
                    palavras[t] += 1
    dia = date.today().isoformat()
    out = {"palavra": keyword, "cidade": cidade, "data": dia, "meu_dominio": meu,
           "minha_posicao": next((c["posicao"] for c in tops if c["meu"]), None),
           "concorrentes": tops, "termos": [w for w, _ in palavras.most_common(25)]}
    arq = blog.data_dir / "concorrentes" / f"{slug(keyword)}-{dia}.json"
    write_json(arq, out)
    return out


def evolucao(blog, keyword: str) -> dict:
    """Compara a leitura mais recente com a anterior: posicoes, quem entrou, quem saiu e a nossa posicao."""
    pasta = blog.data_dir / "concorrentes"
    arqs = sorted(pasta.glob(f"{slug(keyword)}-*.json"))
    if not arqs:
        return {"palavra": keyword, "aviso": "sem leitura ainda"}
    atual = read_json(arqs[-1], {})
    ant = read_json(arqs[-2], {}) if len(arqs) > 1 else {}
    pos_ant = {c["dominio"]: c["posicao"] for c in ant.get("concorrentes", [])}
    mudancas = []
    for c in atual.get("concorrentes", []):
        if c["dominio"] not in pos_ant:
            mudancas.append(f"entrou no top 10: {c['dominio']} (posicao {c['posicao']})")
        elif c["posicao"] != pos_ant[c["dominio"]]:
            mudancas.append(f"{c['dominio']}: {pos_ant[c['dominio']]} -> {c['posicao']}")
    return {"palavra": keyword, "data_atual": atual.get("data"), "data_anterior": ant.get("data"),
            "minha_posicao": atual.get("minha_posicao"), "mudancas": mudancas,
            "termos_em_alta": atual.get("termos", [])[:10]}
