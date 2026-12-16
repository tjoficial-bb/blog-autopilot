"""Correcoes de qualidade de um site: categorias certas, fora-do-nicho em rascunho, artigos finos, rodape sem links de ferramenta."""
from __future__ import annotations

import html as _h
import re
from typing import Any

from . import llm
from .config import Blog
from .storage import read_json, write_json
from .wordpress import WordPress

SCHEMA = {"type": "object", "properties": {"itens": {"type": "array", "items": {"type": "object", "properties": {
    "n": {"type": "integer"}, "categoria": {"type": "integer"}, "fora_do_nicho": {"type": "boolean"}},
    "required": ["n", "categoria", "fora_do_nicho"], "additionalProperties": False}}}, "required": ["itens"], "additionalProperties": False}


def _txt(p: dict) -> str:
    return _h.unescape((p.get("title") or {}).get("rendered") or "").strip()


def categorias_e_nicho(blog: Blog, nicho: str) -> list[str]:
    wp = WordPress(blog)
    cats = [c for c in wp.categories() if c.get("slug") != "uncategorized" and c.get("count", 0) >= 0]
    posts = wp.all_posts()
    out = [f"{len(posts)} posts publicados, {len(cats)} categorias"]
    lista_c = "\n".join(f"{i}. {_h.unescape(c['name'])}" for i, c in enumerate(cats))
    mudou = fora = 0
    for ini in range(0, len(posts), 40):
        lote = posts[ini:ini + 40]
        lista_p = "\n".join(f"{i}. {_txt(p)}" for i, p in enumerate(lote))
        r = llm.structured(
            f"Nicho do site: {nicho}\n\nCategorias:\n{lista_c}\n\nArtigos:\n{lista_p}\n\n"
            "Para cada artigo (campo n = numero do artigo) escolha o numero da categoria que MELHOR descreve o assunto "
            "principal (campo categoria). Marque fora_do_nicho=true se o assunto nao tem relacao com saude, bem-estar, "
            "suplementos ou aparelhos de saude para adultos (ex.: afirmacoes de amor, manifestacao, filtros de ar nao ligados a saude). "
            "Escolha sempre uma categoria valida mesmo se fora do nicho.", SCHEMA, max_tokens=4000, tag="corrigir-categorias")
        for it in r.get("itens", []):
            n, ci = it["n"], it["categoria"]
            if not (0 <= n < len(lote) and 0 <= ci < len(cats)):
                continue
            p = lote[n]
            dados: dict[str, Any] = {}
            if [cats[ci]["id"]] != list(p.get("categories") or []):
                dados["categories"] = [cats[ci]["id"]]
            if it["fora_do_nicho"]:
                dados["status"] = "draft"
                fora += 1
                out.append(f"fora do nicho -> rascunho: {_txt(p)}")
            if dados:
                try:
                    wp.update_post(p["id"], dados)
                    mudou += 1
                except Exception as e:  # noqa: BLE001
                    out.append(f"erro {p['id']}: {str(e)[:80]}")
    out.append(f"categorias corrigidas/atualizadas: {mudou}; fora do nicho: {fora}")
    return out


def finos(blog: Blog, minimo: int = 700) -> list[str]:
    """Artigos muito curtos: volta para rascunho e a palavra-chave vai para o inicio da fila (sera reescrita)."""
    wp = WordPress(blog)
    fila = read_json(blog.data_dir / "queue.json", [])
    out = []
    for p in wp.all_posts():
        pal = len(re.sub(r"<[^>]+>", " ", (p.get("content") or {}).get("rendered") or "").split())
        if pal >= minimo:
            continue
        titulo = _txt(p)
        wp.update_post(p["id"], {"status": "draft"})
        if not any((x.get("keyword") or "").lower() == titulo.lower() for x in fila):
            fila.insert(0, {"keyword": titulo, "intent": "informational", "priority": 100, "origem": "reescrever-fino", "category": ""})
        out.append(f"{pal} palavras -> rascunho e na fila para reescrever: {titulo}")
    write_json(blog.data_dir / "queue.json", fila)
    return out or ["nenhum artigo abaixo do minimo"]


def rodape(blog: Blog) -> list[str]:
    """Tira do menu do rodape/topo a pagina da ferramenta (blog-autopilot); a pagina continua publicada para a verificacao do Google Cloud."""
    wp = WordPress(blog)
    s, base = wp.session, wp.base
    out = []
    r = s.get(f"{base}/pages", params={"slug": "blog-autopilot", "status": "publish,draft,private"}, timeout=60)
    ids = [p["id"] for p in (r.json() if r.ok else [])]
    for mid in {m["id"] for m in (s.get(f"{base}/menus", timeout=60).json() if s.get(f"{base}/menus", timeout=60).ok else [])}:
        for it in s.get(f"{base}/menu-items", params={"menus": mid, "per_page": 100}, timeout=60).json():
            if it.get("object_id") in ids or "blog-autopilot" in str(it.get("url")):
                d = s.delete(f"{base}/menu-items/{it['id']}", params={"force": True}, timeout=60)
                out.append(f"link '{_h.unescape((it.get('title') or {}).get('rendered') or '')}' removido do menu {mid}: HTTP {d.status_code}")
    for pg in s.get(f"{base}/pages", params={"per_page": 100, "status": "publish", "_fields": "id,slug,content"}, timeout=60).json():
        if "tinnitus sound relief" in str((pg.get("content") or {}).get("rendered")).lower():
            out.append(f"pagina com 'Tinnitus Sound Relief': /{pg['slug']}/")
    if not ids:
        return out or ["sem pagina da ferramenta: rodape intocado"]
    try:  # links fixos do plugin: fica so privacidade e termos (a pagina da ferramenta continua publicada, sem link no rodape)
        from .legal import rodape_google
        u = blog.url.rstrip("/")
        out.append(rodape_google(blog, [("Privacy Policy", u + "/privacy-policy/"), ("Terms of Service", u + "/terms-of-service/")]))
    except Exception as e:  # noqa: BLE001
        out.append(f"rodape do plugin: {str(e)[:100]}")
    return out


def renomear(blog: Blog, nome: str) -> str:
    wp = WordPress(blog)
    r = wp.session.post(f"{wp.base}/settings", json={"title": nome}, timeout=60)
    return f"titulo do site -> {nome}: HTTP {r.status_code}"


BIO = {
    "de": "{nome} ist das Redaktionsteam hinter {site}. Wir recherchieren Gesundheitsthemen und Produkte anhand veröffentlichter Studien und Herstellerangaben, kennzeichnen Affiliate-Links offen und aktualisieren unsere Artikel regelmäßig. Die Inhalte dienen der Information und ersetzen keine ärztliche Beratung. Kontakt: {email}",
    "fr": "{nome} est l'équipe éditoriale de {site}. Nous étudions les sujets de santé et les produits à partir d'études publiées et des informations des fabricants, nous signalons clairement les liens d'affiliation et nous mettons nos articles à jour régulièrement. Les contenus sont informatifs et ne remplacent pas l'avis d'un professionnel de santé. Contact : {email}",
    "es": "{nome} es el equipo editorial de {site}. Investigamos temas de salud y productos a partir de estudios publicados e información de los fabricantes, indicamos con claridad los enlaces de afiliado y actualizamos los artículos con regularidad. El contenido es informativo y no sustituye el consejo médico. Contacto: {email}",
    "pl": "{nome} to zespół redakcyjny serwisu {site}. Opracowujemy tematy zdrowotne i produkty na podstawie opublikowanych badań oraz informacji producentów, wyraźnie oznaczamy linki afiliacyjne i regularnie aktualizujemy artykuły. Treści mają charakter informacyjny i nie zastępują porady lekarza. Kontakt: {email}",
    "en": "{nome} is the editorial team behind {site}. We research health topics and products using published studies and manufacturer information, disclose affiliate links openly and update our articles regularly. Content is informational and does not replace medical advice. Contact: {email}",
}
BIO_PET = "{nome} is the editorial team behind {site}. We research dog behavior and pet products using published veterinary and behavior sources and manufacturer information, disclose affiliate links openly and update our articles regularly. Content is informational and does not replace advice from a veterinarian or certified trainer. Contact: {email}"


def autor(blog: Blog) -> str:
    """Perfil do autor (bio honesta da redacao) que o tema/schema mostram; sem inventar credenciais de especialistas."""
    from .legal import empresa
    wp = WordPress(blog)
    nome = blog.get("author_name") or "Editorial Team"
    modelo = BIO_PET if "dog" in blog.key else BIO.get(blog.language_code, BIO["en"])
    bio = modelo.format(nome=nome, site=blog.url.split("//")[-1].strip("/"), email=empresa().get("email", ""))
    r = wp.session.post(f"{wp.base}/users/me", json={"description": bio, "name": nome, "nickname": nome}, timeout=60)
    return f"autor '{nome}': HTTP {r.status_code}"
