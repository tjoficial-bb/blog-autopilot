"""Artigos publicados sem produto: acha, no catalogo do blog, o produto que resolve a mesma necessidade do leitor e poe CTAs (meio e final).
So vincula quando o LLM ve relacao clara; senao deixa o artigo informativo. Marca <!-- bap-vinc -->. Acao `vincular-produtos [blog] [limite]`."""
from __future__ import annotations

import html as _h
import re

from . import cta, llm
from .config import Blog
from .storage import read_json, registrar, write_json
from .wordpress import WordPress

SCHEMA = {"type": "object", "properties": {
    "produto": {"type": "string", "description": "id do produto, ou vazio se nenhum combina claramente"},
    "mid": {"type": "object", "properties": {"text": {"type": "string"}, "button": {"type": "string"}}, "required": ["text", "button"], "additionalProperties": False},
    "final": {"type": "object", "properties": {"headline": {"type": "string"}, "text": {"type": "string"}, "urgency": {"type": "string"},
                                               "button": {"type": "string"}}, "required": ["headline", "text", "urgency", "button"], "additionalProperties": False},
}, "required": ["produto", "mid", "final"], "additionalProperties": False}


def _palavras(t: str) -> set[str]:
    return {w for w in re.findall(r"\w{4,}", t.lower())}


def _candidatos(blog: Blog, texto: str, n: int = 12):
    w = _palavras(texto)
    pont = []
    for p in blog.products:
        ref = _palavras(" ".join([p.name, p.nicho, *p.topics, *p.selling_points[:3]]))
        pont.append((len(w & ref), p))
    pont.sort(key=lambda x: -x[0])
    return [p for s, p in pont[:n] if s > 0] or [p for s, p in pont[:n]]


def rodar(blog: Blog, limite: int = 40, so_links: set | None = None) -> list[str]:
    if blog.get("tipo") == "local" or not blog.products:
        return ["sem catalogo de produtos ou site local: nada a vincular"]
    wp = WordPress(blog)
    feitos, vinculos = [], read_json(blog.data_dir / "vinculos.json", {})
    for post in wp.all_posts():
        if len(feitos) >= limite:
            break
        if so_links is not None and post["link"].rstrip("/") not in so_links:
            continue
        html_ = (post.get("content") or {}).get("rendered") or ""
        if "sponsored" in html_ or "bap-cta" in html_ or "bap-vinc" in html_ or str(post["id"]) in vinculos:
            continue
        titulo = _h.unescape(re.sub(r"<[^>]+>", "", (post.get("title") or {}).get("rendered") or ""))
        texto = re.sub(r"<[^>]+>", " ", html_)
        cands = _candidatos(blog, titulo + " " + texto[:1500])
        lista = "\n".join(f"{p.id} | {p.name} | {p.nicho} | {', '.join(p.topics[:5])}" for p in cands)
        try:
            r = llm.structured(
                f"Artigo ({blog.language_code}): '{titulo}'\nInicio: {texto[:600]}\n\nProdutos do catalogo:\n{lista}\n\n"
                "Escolha o produto que RESOLVE a mesma necessidade/problema de quem le este artigo (relacao DIRETA: quem busca este assunto tem o MESMO problema/objetivo que o produto resolve; suplemento de outra funcao nao combina, ex.: creatina x queimador de gordura, ou guia de tela x vitamina). Na duvida, produto vazio. "
                "Nunca remedio de prescricao. Escreva os textos dos CTAs no idioma do artigo, em linguagem de bem-estar, sem prometer cura, sem exagero: "
                "mid = 1 frase convidando a conhecer o produto; final = chamada de fechamento (urgency = 1 frase honesta, sem falsa escassez).",
                SCHEMA, max_tokens=900, tag="vincular-produtos")
        except Exception as e:  # noqa: BLE001
            feitos.append(f"{post['id']}: erro {str(e)[:80]}")
            continue
        prod = next((p for p in blog.products if p.id == r.get("produto")), None)
        vinculos[str(post["id"])] = prod.id if prod else ""
        if not prod:
            continue
        full = wp.get_post(post["id"])
        raw = full["content"]["raw"]
        tid = f"{blog.key[:4]}{(post.get('slug') or str(post['id']))[:18]}"
        url = prod.link(tid)
        mid = cta.render("mid", {"mid": r["mid"]}, prod, url, blog.language_code)
        fim = cta.render("final", {"final": r["final"]}, prod, url, blog.language_code)
        h2 = [m.start() for m in re.finditer(r"<h2[\s>]", raw)]
        if len(h2) >= 3:
            pos = h2[min(2, len(h2) - 1)]
            raw = raw[:pos] + "<!-- bap-vinc -->" + mid + raw[pos:]
        else:
            raw = raw + "<!-- bap-vinc -->" + mid
        raw += fim
        wp.update_post(post["id"], {"content": raw})
        feitos.append(f"{post['id']} {titulo[:50]} -> {prod.name}")
    write_json(blog.data_dir / "vinculos.json", vinculos)
    registrar(blog.data_dir, "produtos vinculados", f"{len(feitos)} artigos sem produto ganharam CTA", blog.url, feitos)
    return feitos or ["nenhum artigo sem produto com relacao clara"]
