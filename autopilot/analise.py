"""Analise tecnica: o que os artigos da 1a pagina do Google tem que o nosso nao tem, e o plano de correcao.

Custo: ~US$ 0,002 (DataForSEO, resultados do Google) + ~US$ 0,01 (Claude Haiku) por analise.
O plano fica salvo e pode ser aplicado com "Aplicar correcoes" (reescrita guiada pela analise).
"""
from __future__ import annotations

import json
import re
from typing import Any
from urllib.parse import urlparse

import requests

from . import dataforseo, llm
from .config import Blog
from .storage import log, now, read_json, registrar, write_json

UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/131 Safari/537.36",
      "Accept-Language": "de,en;q=0.8,es;q=0.6,fr;q=0.5"}

PLANO_SCHEMA = {
    "type": "object",
    "properties": {
        "resumo": {"type": "string"},
        "pontos": {"type": "array", "items": {"type": "object", "properties": {
            "area": {"type": "string"},
            "concorrentes": {"type": "string"},
            "meu_artigo": {"type": "string"},
            "impacto": {"type": "string", "enum": ["alto", "medio", "baixo"]},
            "como_corrigir": {"type": "string"},
        }, "required": ["area", "concorrentes", "meu_artigo", "impacto", "como_corrigir"], "additionalProperties": False}},
        "instrucoes_para_reescrita": {"type": "string"},
    },
    "required": ["resumo", "pontos", "instrucoes_para_reescrita"],
    "additionalProperties": False,
}


def _from_breadcrumb(bc: str | None) -> str | None:
    """'https://www.aok.de › gesundheit › tinnitus' -> https://www.aok.de/gesundheit/tinnitus"""
    if not bc or not bc.startswith("http"):
        return None
    parts = [p.strip() for p in re.split(r"\s*›\s*", bc) if p.strip()]
    if any("..." in p or "…" in p for p in parts):
        parts = [p for p in parts if "..." not in p and "…" not in p]
    return parts[0].rstrip("/") + ("/" + "/".join(parts[1:]) if len(parts) > 1 else "/")


def _real_url(url: str, breadcrumb: str | None = None) -> str:
    """Google devolve links /goto: tenta o breadcrumb e depois o redirecionamento para achar a pagina real."""
    if "google." not in urlparse(url).netloc:
        return url
    bc = _from_breadcrumb(breadcrumb)
    if bc:
        try:
            r = requests.get(bc, headers=UA, timeout=20)
            if r.ok and len(r.text) > 5000:
                return r.url
        except Exception:  # noqa: BLE001
            pass
    try:
        r = requests.get(url, headers=UA, timeout=20, allow_redirects=True)
        if "google." not in urlparse(r.url).netloc:
            return r.url
        m = re.search(r'(?:URL=|href=")(https?://[^"\'> ]+)', r.text)
        if m and "google." not in m.group(1):
            return m.group(1).replace("&amp;", "&")
    except Exception:  # noqa: BLE001
        pass
    return url


def serp(blog: Blog, keyword: str) -> list[dict]:
    rows = dataforseo._post("serp/google/organic/live/regular", [{
        "keyword": keyword, "location_code": dataforseo.LOCATIONS.get(blog.country.upper(), 2840),
        "language_code": blog.language_code, "depth": 10}])
    out = []
    for it in (rows[0].get("items") or []) if rows else []:
        if it.get("type") == "organic":
            out.append({"posicao": it.get("rank_group"), "titulo": it.get("title"), "url": it.get("url"),
                        "breadcrumb": it.get("breadcrumb"), "descricao": it.get("description")})
    return out


def metricas(url: str, html: str | None = None) -> dict[str, Any]:
    """Raio-x tecnico de uma pagina."""
    if html is None:
        r = requests.get(url, headers=UA, timeout=30)
        r.raise_for_status()
        html, url = r.text, r.url
    low = html.lower()
    body = re.sub(r"(?is)<(script|style|nav|header|footer|aside|noscript)[^>]*>.*?</\1>", " ", html)
    m = re.search(r"(?is)<(article|main)[^>]*>(.*)</\1>", body)
    main = m.group(2) if m else body
    text = re.sub(r"\s+", " ", re.sub(r"(?s)<[^>]+>", " ", main))
    host = urlparse(url).netloc
    links = re.findall(r'(?i)<a[^>]+href=["\']([^"\'#]+)', main)
    schemas = re.findall(r'"@type"\s*:\s*"([A-Za-z]+)"', html)
    title = re.search(r"(?is)<title[^>]*>(.*?)</title>", html)
    desc = re.search(r'(?is)<meta[^>]+name=["\']description["\'][^>]+content=["\']([^"\']*)', html)
    h2 = [re.sub(r"<[^>]+>", "", x).strip() for x in re.findall(r"(?is)<h2[^>]*>(.*?)</h2>", main)]
    mod = re.search(r'(?:"dateModified"\s*:\s*"|article:modified_time["\'][^>]+content=["\'])([0-9-]{10})', html)
    return {
        "url": url,
        "titulo_seo": (title.group(1).strip() if title else "")[:120],
        "meta_descricao": (desc.group(1) if desc else "")[:200],
        "palavras": len(text.split()),
        "h2": len(h2), "h3": len(re.findall(r"(?i)<h3", main)),
        "subtitulos": h2[:25],
        "imagens": len(re.findall(r"(?i)<img", main)),
        "imagens_sem_alt": len(re.findall(r'(?i)<img(?![^>]*alt=["\'][^"\']+)', main)),
        "tabelas": len(re.findall(r"(?i)<table", main)),
        "listas": len(re.findall(r"(?i)<(?:ul|ol)", main)),
        "video": bool(re.search(r"(?i)youtube\.com/embed|<video|vimeo\.com", main)),
        "faq": "FAQPage" in schemas or bool(re.search(r"(?i)>\s*(faq|häufige fragen|preguntas frecuentes|questions fréquentes)", main)),
        "schemas": sorted(set(schemas))[:12],
        "links_internos": sum(1 for x in links if host in x or x.startswith("/")),
        "links_externos": sum(1 for x in links if x.startswith("http") and host not in x),
        "autor": bool(re.search(r'(?i)"author"|rel=["\']author|class=["\'][^"\']*author', html)),
        "atualizado_em": mod.group(1) if mod else None,
        "inicio": text[:600],
    }


def analisar(blog: Blog, url: str, keyword: str, posicao: float | None = None) -> dict[str, Any]:
    meu = metricas(url)
    dom = urlparse(blog.url).netloc.replace("www.", "")
    top = [c for c in serp(blog, keyword) if dom not in (c.get("breadcrumb") or "") + (c.get("url") or "")][:4]
    conc = []
    for c in top:
        real = _real_url(c["url"], c.get("breadcrumb"))
        try:
            m = metricas(real)
            m.update({"posicao": c["posicao"], "titulo_google": c["titulo"]})
            m.pop("inicio", None)
            if m.get("palavras", 0) >= 120:
                conc.append(m)
        except Exception as e:  # noqa: BLE001
            conc.append({"posicao": c["posicao"], "titulo_google": c["titulo"], "url": real, "erro": str(e)[:100],
                         "descricao_google": c.get("descricao")})
    media = lambda k: round(sum(c.get(k, 0) for c in conc if "erro" not in c) / max(1, sum(1 for c in conc if "erro" not in c)), 1)
    resumo_num = {k: media(k) for k in ("palavras", "h2", "h3", "imagens", "tabelas", "listas", "links_externos", "links_internos")}
    plano = llm.structured(
        f"""Voce e um especialista em SEO tecnico. Palavra-chave: "{keyword}" (Google {blog.country}, idioma {blog.language_code}).
Meu artigo esta na posicao {posicao or 'desconhecida'}. Compare com os concorrentes da 1a pagina e explique, de forma tecnica
mas clara para um leigo (em portugues do Brasil), O QUE ELES TEM QUE O MEU NAO TEM e COMO CORRIGIR, ponto a ponto.
Considere: cobertura do tema e subtitulos (intencao de busca), tamanho, estrutura (tabelas, listas, passo a passo), imagens/video,
FAQ e schema, E-E-A-T (autor, fontes, data de atualizacao), titulo e meta descricao (CTR), links internos/externos, resposta direta no inicio.
Seja especifico: cite subtitulos/temas que faltam. 6 a 12 pontos, os de maior impacto primeiro.
Em instrucoes_para_reescrita escreva o plano em formato de ordens para o redator (no idioma {blog.language_code} ou portugues),
incluindo os subtitulos novos a criar.

MEU ARTIGO: {json.dumps(meu, ensure_ascii=False)[:5000]}

CONCORRENTES (media: {json.dumps(resumo_num)}):
{json.dumps(conc, ensure_ascii=False)[:14000]}""",
        PLANO_SCHEMA, max_tokens=6000, tag="analise")
    out = {"keyword": keyword, "url": url, "posicao": posicao, "quando": now(), "meu": meu,
           "concorrentes": conc, "media_concorrentes": resumo_num, **plano}
    d = blog.data_dir / "analises"
    d.mkdir(exist_ok=True)
    slug = urlparse(url).path.strip("/").replace("/", "_") or "home"
    write_json(d / f"{slug}.json", out)
    idx = read_json(blog.data_dir / "analises.json", {})
    idx[url] = {"arquivo": f"analises/{slug}.json", "keyword": keyword, "quando": out["quando"],
                "resumo": plano["resumo"][:300], "aplicada": False}
    write_json(blog.data_dir / "analises.json", idx)
    registrar(blog.data_dir, "analise de concorrentes", f"'{keyword}': {len(plano['pontos'])} pontos para corrigir", url,
              [f"[{p['impacto']}] {p['area']}: {p['como_corrigir']}" for p in plano["pontos"]])
    log(blog.data_dir, f"Analise de concorrentes '{keyword}': {len(plano['pontos'])} pontos")
    try:
        from . import aprendizados
        aprendizados.atualizar(out)
    except Exception as e:  # noqa: BLE001
        log(blog.data_dir, f"Aprendizados nao atualizados: {e}")
    return out


def instrucoes(blog: Blog, url: str) -> str | None:
    idx = read_json(blog.data_dir / "analises.json", {})
    item = idx.get(url) or next((v for k, v in idx.items() if k.rstrip("/") == url.rstrip("/")), None)
    if not item:
        return None
    a = read_json(blog.data_dir / item["arquivo"], {})
    return a.get("instrucoes_para_reescrita")


def marcar_aplicada(blog: Blog, url: str) -> None:
    idx = read_json(blog.data_dir / "analises.json", {})
    for k, v in idx.items():
        if k.rstrip("/") == url.rstrip("/"):
            v["aplicada"] = now()
    write_json(blog.data_dir / "analises.json", idx)
