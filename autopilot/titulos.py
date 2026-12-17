"""Titulos e descricoes que chamam clique (so o que aparece no Google; o H1 e o endereco do post NAO mudam).

- titulo SEO: ate 60 caracteres (o Google corta acima disso), palavra principal no inicio, com um gatilho de clique
  honesto (numero, ano, beneficio, passo a passo, pergunta);
- descricao: ate 155 caracteres, com beneficio e chamada.
Guarda o antes/depois em data/<blog>/titulos_cliques.json (da para desfazer). Roda em todos os posts publicados.
"""
from __future__ import annotations

from .ano import ANO

import html as _h
import re
from datetime import datetime

from . import llm
from .config import Blog
from .storage import read_json, registrar, write_json
from .wordpress import WordPress

SCHEMA = {"type": "object", "properties": {"itens": {"type": "array", "items": {"type": "object", "properties": {
    "id": {"type": "integer"}, "seo_title": {"type": "string"}, "meta": {"type": "string"}},
    "required": ["id", "seo_title", "meta"], "additionalProperties": False}}}, "required": ["itens"], "additionalProperties": False}

LANG = {"de": "alemão", "fr": "francês", "en": "inglês", "es": "espanhol (México)", "pt": "português (Brasil)"}


def cortar(t: str, n: int) -> str:
    t = re.sub(r"\s+", " ", t or "").strip()
    if len(t) <= n:
        return t
    c = t[:n].rsplit(" ", 1)[0].rstrip(" ,:;-–|")
    return c


def _plano(blog: Blog, lote: list[dict], kws: dict[str, str]) -> list[dict]:
    lang = LANG.get(blog.language_code, "inglês")
    local = ""
    if blog.key == "desentupebh" or blog.get("modo_servico"):
        local = "Este e um site de servico local em Belo Horizonte: mantenha 'BH' ou 'Belo Horizonte' no titulo quando fizer sentido. "
    linhas = "\n".join(f"- id {p['id']} | titulo atual: {p['titulo']} | palavra principal: {kws.get(p['link'], '') or '(use a do titulo)'}" for p in lote)
    d = llm.structured(
        f"Reescreva o TITULO SEO (title tag) e a META DESCRICAO destes posts em {lang}, para aumentar a taxa de clique no Google.\n"
        "Regras do titulo: MAXIMO 60 caracteres contando espacos; a palavra principal logo no inicio; um gatilho de clique HONESTO "
        "(numero, o ano " + ANO + ", beneficio concreto, 'Schritt fuer Schritt'/passo a passo, pergunta, o que evitar); natural, sem MAIUSCULAS, "
        "sem emojis, sem repetir a mesma formula em todos. Titulos diferentes entre si.\n"
        "Regras da meta: 120 a 155 caracteres, beneficio claro e uma chamada para clicar (ex.: descubra, veja, aprenda).\n"
        "Proibido: prometer cura ou resultado garantido, 'Testsieger', 'getestet', 'Test:' (a redacao nao testa produtos em laboratorio), "
        "afirmacoes falsas, clickbait enganoso. Mantenha o sentido do artigo.\n" + local + "\nPosts:\n" + linhas,
        SCHEMA, model=blog.model, max_tokens=4000, tag="titulos-cliques")
    return d.get("itens") or []


def melhorar(blog: Blog, refazer: bool = False, limite: int = 400, so_url: str = "") -> list[str]:
    wp = WordPress(blog)
    feitos = read_json(blog.data_dir / "titulos_cliques.json", {})
    kp = (read_json(blog.data_dir / "seo.json", {}).get("kw_principal") or {})
    kws = {u: (v or {}).get("kw", "") for u, v in kp.items()}
    posts = []
    alvo = so_url.rstrip("/")
    for p in wp.all_posts():
        pid = str(p["id"])
        if alvo and p["link"].rstrip("/") != alvo and not (alvo.endswith(f"?p={pid}")):
            continue
        if pid in feitos and not refazer:
            continue
        posts.append({"id": p["id"], "link": p["link"], "titulo": _h.unescape(re.sub(r"<[^>]+>", "", p["title"]["rendered"])).strip()})
    posts = posts[:limite]
    out, ok = [], 0
    for i in range(0, len(posts), 12):
        lote = posts[i:i + 12]
        llm.checar_orcamento()
        try:
            itens = _plano(blog, lote, kws)
        except Exception as e:  # noqa: BLE001
            out.append(f"lote {i // 12 + 1}: {str(e)[:120]}")
            continue
        por_id = {p["id"]: p for p in lote}
        for it in itens:
            p = por_id.get(it["id"])
            if not p:
                continue
            t, m = cortar(it["seo_title"], 60), cortar(it["meta"], 155)
            if len(t) < 20 or len(m) < 70:
                continue
            try:
                wp.update_post(p["id"], {"meta": {"rank_math_title": t, "rank_math_description": m,
                                                  "_yoast_wpseo_title": t, "_yoast_wpseo_metadesc": m}})
            except Exception as e:  # noqa: BLE001
                out.append(f"{p['id']}: {str(e)[:100]}")
                continue
            feitos[str(p["id"])] = {"quando": datetime.now().isoformat(timespec="seconds"), "url": p["link"], "h1": p["titulo"], "titulo": t, "meta": m}
            ok += 1
            out.append(f"{p['titulo'][:50]}  ->  {t}")
        write_json(blog.data_dir / "titulos_cliques.json", feitos)
    if ok:
        registrar(blog.data_dir, "titulos para clique", f"{ok} posts com titulo (ate 60 caracteres) e descricao novos no Google",
                  blog.url, out[:20])
    return out or ["nada para ajustar"]
