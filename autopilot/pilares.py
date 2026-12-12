"""Paginas-pilar: junta os artigos por assunto, cria uma pagina que explica o tema e liga em todos eles,
e poe em cada artigo um link de volta para o pilar. Fortalece a autoridade do assunto no Google."""
from __future__ import annotations

import html as _h
import json
import re
from datetime import datetime

from . import llm
from .config import Blog
from .storage import read_json, registrar, write_json
from .titulos import cortar
from .videos import LANG
from .wordpress import WordPress

SCHEMA_GRUPOS = {"type": "object", "properties": {"grupos": {"type": "array", "items": {"type": "object", "properties": {
    "tema": {"type": "string"}, "keyword": {"type": "string"}, "indices": {"type": "array", "items": {"type": "integer"}}},
    "required": ["tema", "keyword", "indices"], "additionalProperties": False}}}, "required": ["grupos"], "additionalProperties": False}
SCHEMA_PILAR = {"type": "object", "properties": {"titulo": {"type": "string"}, "seo_title": {"type": "string"}, "meta": {"type": "string"},
    "slug": {"type": "string"}, "intro": {"type": "string"}, "fecho": {"type": "string"},
    "itens": {"type": "array", "items": {"type": "object", "properties": {"indice": {"type": "integer"}, "resumo": {"type": "string"}},
                                          "required": ["indice", "resumo"], "additionalProperties": False}}},
    "required": ["titulo", "seo_title", "meta", "slug", "intro", "fecho", "itens"], "additionalProperties": False}
LEIA = {"de": "Mehr zum Thema", "fr": "Pour aller plus loin", "en": "More on this topic", "es": "Más sobre este tema", "pt": "Mais sobre o tema"}


def _grupos(blog: Blog, posts: list[dict]) -> list[dict]:
    lang = LANG.get(blog.language_code, "inglês")
    lista = "\n".join(f"{i}: {p['titulo']}" for i, p in enumerate(posts))
    d = llm.structured(
        f"Estes sao os artigos de um blog em {lang}. Agrupe-os por ASSUNTO (ex.: sono, joelho, emagrecimento). Devolva ate 6 grupos, cada um com 4 ou mais artigos "
        "do mesmo assunto, o 'tema' e a 'keyword' principal de busca do assunto, AMBOS escritos em {lang} (o idioma do blog, nunca em portugues se o blog nao for em portugues). Um artigo so entra em um grupo. Ignore os que nao se encaixam.\n\n" + lista,
        SCHEMA_GRUPOS, model=blog.model, max_tokens=2500, tag="pilares-grupos")
    return [g for g in d["grupos"] if len([i for i in g["indices"] if 0 <= i < len(posts)]) >= 4]


def _criar(blog: Blog, wp: WordPress, g: dict, posts: list[dict]) -> dict | None:
    membros = [posts[i] for i in dict.fromkeys(g["indices"]) if 0 <= i < len(posts)][:14]
    lang = LANG.get(blog.language_code, "inglês")
    lista = "\n".join(f"{i}: {m['titulo']}" for i, m in enumerate(membros))
    llm.checar_orcamento()
    d = llm.structured(
        f"Escreva em {lang} a PAGINA-PILAR sobre '{g['tema']}' (keyword: {g['keyword']}) para ligar estes artigos do blog.\n"
        "titulo = H1 (ate 70 caracteres, com a keyword); seo_title ate 60 caracteres com a keyword no inicio e um gatilho honesto; meta 120-155 caracteres; "
        "slug curto; intro = 2 paragrafos (HTML <p>) que explicam o assunto de forma util e sem prometer cura; fecho = 1 paragrafo curto de fechamento; "
        "itens = para cada artigo (pelo indice) uma frase de 20 a 30 palavras dizendo o que o leitor aprende ali.\n\nArtigos:\n" + lista,
        SCHEMA_PILAR, model=blog.model, max_tokens=3500, tag="pilar")
    por = {it["indice"]: it["resumo"] for it in d["itens"]}
    li = "".join(f'<li><a href="{_h.escape(m["url"])}"><strong>{_h.escape(m["titulo"])}</strong></a> &ndash; {_h.escape(por.get(i, ""))}</li>' for i, m in enumerate(membros))
    corpo = f'{d["intro"]}\n<h2>{_h.escape(LEIA.get(blog.language_code, LEIA["en"]))}</h2>\n<ul>{li}</ul>\n{d["fecho"]}'
    r = wp.create_post(title=d["titulo"], content=corpo, slug=re.sub(r"[^a-z0-9-]+", "-", d["slug"].lower()).strip("-")[:70] or "guia", excerpt=d["meta"][:155],
                       status=blog.publish_status, seo_title=cortar(d["seo_title"], 60), meta_description=cortar(d["meta"], 155), focus_keyword=g["keyword"])
    return {"id": r.get("id"), "status": r.get("status"), "url": r.get("link"), "titulo": d["titulo"], "membros": [m["url"] for m in membros], "ids": [m["id"] for m in membros]}


def _blocos(blog: Blog, pil: dict) -> str:
    return (f'<!-- bap-pilar --><p class="bap-pilar" style="margin:26px 0;padding:14px 18px;border-left:4px solid #e8590c;background:#fff7ed">'
            f'{_h.escape(LEIA.get(blog.language_code, LEIA["en"]))}: <a href="{_h.escape(pil["url"])}">{_h.escape(pil["titulo"])}</a></p><!-- /bap-pilar -->')


def _tirar(wp: WordPress, ids: list[int]) -> None:
    for pid in ids:
        try:
            raw = wp.get_post(pid)["content"]["raw"]
            novo = re.sub(r"<!-- bap-pilar -->.*?<!-- /bap-pilar -->\s*", "", raw, flags=re.S)
            if novo != raw:
                wp.update_post(pid, {"content": novo})
        except Exception:  # noqa: BLE001
            pass


def _ligar(blog: Blog, wp: WordPress, reg: dict) -> list[str]:
    """Poe o link de volta nos artigos quando (e so quando) a pagina-pilar esta publicada."""
    out = []
    for tema, pil in reg.items():
        if pil.get("ligado") or not pil.get("id"):
            continue
        try:
            p = wp.get_post(pil["id"])
        except Exception:  # noqa: BLE001
            continue
        if p.get("status") != "publish" or "?p=" in (p.get("link") or "?p="):
            continue
        pil["url"] = p["link"]
        n = 0
        for pid in pil["ids"]:
            try:
                raw = wp.get_post(pid)["content"]["raw"]
                if "<!-- bap-pilar -->" not in raw:
                    wp.update_post(pid, {"content": raw + "\n" + _blocos(blog, pil)})
                    n += 1
            except Exception:  # noqa: BLE001
                pass
        pil["ligado"] = True
        out.append(f"{tema}: pilar publicado {pil['url']} ({n} artigos ligados)")
    return out


def rodar(blog: Blog, max_novos: int = 3) -> list[str]:
    wp = WordPress(blog)
    reg = read_json(blog.data_dir / "pilares.json", {})
    # pilares da primeira versao (titulo misturado de idiomas e links para rascunho): apaga o rascunho e refaz
    for tema in [t for t, v in reg.items() if "ligado" not in v]:
        v = reg.pop(tema)
        _tirar(wp, v.get("ids", []))
        try:
            wp.session.delete(f"{wp.base}/posts/{v['id']}", params={"force": "true"}, timeout=60)
        except Exception:  # noqa: BLE001
            pass
    out = _ligar(blog, wp, reg)
    write_json(blog.data_dir / "pilares.json", reg)
    seo = read_json(blog.data_dir / "seo.json", {})
    por_url = {p["link"]: p["id"] for p in wp.all_posts()}
    posts = [{"url": p["url"], "titulo": _h.unescape(p.get("titulo") or ""), "id": por_url.get(p["url"])} for p in seo.get("posts") or [] if por_url.get(p["url"])]
    usados = {u for v in reg.values() for u in v["membros"]}
    livres = [p for p in posts if p["url"] not in usados]
    if len(livres) < 4 or len(reg) >= 6:
        return out or ["poucos artigos soltos para novos pilares"]
    for g in _grupos(blog, livres)[:max_novos]:
        if g["tema"] in reg:
            continue
        try:
            pil = _criar(blog, wp, g, livres)
        except Exception as e:  # noqa: BLE001
            out.append(f"{g['tema']}: ERRO {str(e)[:100]}")
            continue
        if not pil or not pil["url"]:
            continue
        pil["ligado"] = False
        reg[g["tema"]] = {**pil, "quando": datetime.now().isoformat(timespec="minutes")}
        write_json(blog.data_dir / "pilares.json", reg)
        out.append(f"{g['tema']}: pilar criado como {pil.get('status')} ({pil['url']}); os links nos artigos entram quando ele for publicado")
    out += _ligar(blog, wp, reg)
    write_json(blog.data_dir / "pilares.json", reg)
    if out:
        registrar(blog.data_dir, "paginas-pilar", f"{len(out)} novidades nas paginas-pilar", blog.url, out[:10])
    return out or ["nenhum grupo novo"]
