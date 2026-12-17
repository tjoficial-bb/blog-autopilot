"""Virada de ano: (1) titulos/descricoes dos posts que citam o ano anterior passam ao ano novo; (2) pautas "<tema> <ano novo>" entram na frente da fila.
Acao `ano-novo [blog]`. So troca o ano no titulo (H1 + title tag + meta); o corpo continua sendo atualizado pela rotina de refresh."""
from __future__ import annotations

import html as _h
import re

from . import llm
from .ano import ANO, ANO_ANTERIOR
from .config import Blog
from .storage import read_json, registrar, write_json
from .videos import LANG
from .wordpress import WordPress

SCHEMA = {"type": "object", "properties": {"pautas": {"type": "array", "items": {"type": "string"}}},
          "required": ["pautas"], "additionalProperties": False}


def _troca(t: str) -> str:
    return (t or "").replace(ANO_ANTERIOR, ANO)


def rodar(blog: Blog, novas: int = 8) -> list[str]:
    out = []
    wp = WordPress(blog)
    posts = wp.all_posts()
    feitos = read_json(blog.data_dir / "titulos_cliques.json", {})
    n = 0
    for p in posts:
        titulo = _h.unescape(re.sub(r"<[^>]+>", "", (p.get("title") or {}).get("rendered") or ""))
        f = feitos.get(str(p["id"])) or {}
        if ANO_ANTERIOR not in titulo and ANO_ANTERIOR not in str(f.get("titulo", "")) and ANO_ANTERIOR not in str(f.get("meta", "")):
            continue
        dados = {"meta": {}}
        if ANO_ANTERIOR in titulo:
            dados["title"] = _troca(titulo)
        t = _troca(f.get("titulo") or (_troca(titulo)[:60] if ANO_ANTERIOR in titulo else ""))
        if t:
            dados["meta"].update({"rank_math_title": t, "_yoast_wpseo_title": t})
        if f.get("meta"):
            m = _troca(f["meta"])
            dados["meta"].update({"rank_math_description": m, "_yoast_wpseo_metadesc": m})
        try:
            wp.update_post(p["id"], dados)
            if f:
                f.update({"titulo": t or f.get("titulo"), "meta": _troca(f.get("meta", "")), "h1": _troca(f.get("h1", ""))})
                feitos[str(p["id"])] = f
            n += 1
            out.append(f"{titulo[:55]} -> {ANO}")
        except Exception as e:  # noqa: BLE001
            out.append(f"{p['id']}: erro {str(e)[:80]}")
    write_json(blog.data_dir / "titulos_cliques.json", feitos)
    # pautas do ano novo
    fila = read_json(blog.data_dir / "queue.json", [])
    ja = {(x.get("keyword") or "").lower() for x in fila}
    base = [_h.unescape(re.sub(r"<[^>]+>", "", (p.get("title") or {}).get("rendered") or "")) for p in posts][:60]
    if blog.get("tipo") != "local" and base:
        try:
            r = llm.structured(
                f"Site ({blog.language_code}). Artigos existentes:\n" + "\n".join(f"- {t}" for t in base) +
                f"\n\nCrie {novas} palavras-chave NOVAS no idioma do site, com o ano {ANO}, para guias 'os melhores/melhor X {ANO}', comparativos e "
                f"'como escolher X {ANO}' sobre temas e produtos que este site cobre, ainda NAO cobertos pelos artigos acima. Sem remedios de "
                "prescricao e sem promessas de cura. Uma por linha, curtas, como alguem digitaria no Google.", SCHEMA, max_tokens=700, tag="ano-novo")
            for k in r.get("pautas", [])[:novas]:
                if k and k.lower() not in ja:
                    fila.insert(0, {"keyword": k, "intent": "commercial", "priority": 90, "origem": f"ano-novo-{ANO}", "category": ""})
                    out.append(f"pauta {ANO}: {k}")
            write_json(blog.data_dir / "queue.json", fila)
        except Exception as e:  # noqa: BLE001
            out.append(f"pautas: {str(e)[:100]}")
    registrar(blog.data_dir, f"virada para {ANO}", f"{n} titulos com o ano atualizado e pautas {ANO} na fila", blog.url, out[:20])
    return out or ["nada a atualizar"]


def pilar_ano(blog: Blog) -> list[str]:
    """Pagina 'os melhores ... <ano novo>' que junta os guias de compra do site (um por site) e recebe link de volta dos guias."""
    from . import pilares
    if blog.get("tipo") == "local":
        return ["site local: sem pilar do ano"]
    wp = WordPress(blog)
    reg = read_json(blog.data_dir / "pilares.json", {})
    chave = f"melhores-{ANO}"
    if chave in reg:
        return [f"pilar {ANO} ja existe"]
    seo = read_json(blog.data_dir / "seo.json", {})
    por_url = {p["link"]: p["id"] for p in wp.all_posts()}
    posts = [{"url": p["url"], "titulo": _h.unescape(p.get("titulo") or ""), "id": por_url.get(p["url"])} for p in seo.get("posts") or [] if por_url.get(p["url"])]
    if len(posts) < 4:
        return ["poucos artigos"]
    d = llm.structured(
        "Dos artigos abaixo escolha de 6 a 12 que sao GUIAS DE COMPRA, comparativos ou 'os melhores' (produtos/solucoes que o leitor pode escolher). "
        "Devolva so os indices.\n\n" + "\n".join(f"{i}: {p['titulo']}" for i, p in enumerate(posts)),
        {"type": "object", "properties": {"indices": {"type": "array", "items": {"type": "integer"}}}, "required": ["indices"], "additionalProperties": False},
        max_tokens=600, tag="pilar-ano")
    idx = [i for i in d["indices"] if 0 <= i < len(posts)]
    if len(idx) < 4:
        return ["menos de 4 guias de compra"]
    lang = LANG.get(blog.language_code, "ingles")
    tema = f"os melhores guias de compra de {'o nicho exato deste site (veja os titulos)'} em {ANO}. TITULO, TEXTO E SLUG TEM DE ESTAR EM {lang.upper()} e falar so do nicho dos artigos listados"
    pil = pilares._criar(blog, wp, {"tema": tema, "keyword": f"{ANO}", "indices": idx}, posts)
    if not pil:
        return ["falhou"]
    reg[chave] = pil
    write_json(blog.data_dir / "pilares.json", reg)
    return [f"pilar {ANO} criado ({pil.get('status')}): {pil.get('titulo')}"]


def remover_pilar(blog: Blog) -> list[str]:
    wp = WordPress(blog)
    reg = read_json(blog.data_dir / "pilares.json", {})
    v = reg.pop(f"melhores-{ANO}", None)
    if not v:
        return ["nada a remover"]
    try:
        wp.session.delete(f"{wp.base}/posts/{v['id']}", params={"force": "true"}, timeout=60)
    except Exception as e:  # noqa: BLE001
        return [f"erro {str(e)[:80]}"]
    write_json(blog.data_dir / "pilares.json", reg)
    return [f"pilar {ANO} removido ({v.get('titulo')})"]


def publicar_pilar(blog: Blog) -> list[str]:
    """Publica as paginas-pilar que estao em rascunho e liga os artigos de volta a elas."""
    from . import pilares
    wp = WordPress(blog)
    reg = read_json(blog.data_dir / "pilares.json", {})
    out = []
    for tema, v in reg.items():
        if v.get("id") and not v.get("ligado"):
            try:
                wp.update_post(v["id"], {"status": "publish"})
                out.append(f"publicado: {v.get('titulo')}")
            except Exception as e:  # noqa: BLE001
                out.append(f"erro {tema}: {str(e)[:80]}")
    write_json(blog.data_dir / "pilares.json", reg)
    out += pilares._ligar(blog, wp, reg)
    write_json(blog.data_dir / "pilares.json", reg)
    return out or ["nenhum pilar em rascunho"]
