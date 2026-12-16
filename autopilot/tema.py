"""Temas: aplica um tema leve (GeneratePress) + um modelo de design (config/temas/*.json) em qualquer site.

Um modelo define a paleta, o estilo do cabecalho e o arredondamento. O CSS e gerado aqui e enviado ao plugin
Blog Autopilot Helper (rota /tema), que instala/ativa o tema, grava o CSS, monta o menu e o rodape.
Sem fonte externa (fonte do sistema) e sem imagem de fundo: bom para velocidade (LCP) e SEO.
"""
from __future__ import annotations

import json
import re
from datetime import datetime
from typing import Any

from .config import ROOT, Blog
from .storage import read_json, registrar, write_json
from .wordpress import WordPress

PASTA = ROOT / "config" / "temas"
PADRAO = "natureza"  # modelo padrao (o do site de caes); os outros ficam como opcao

TEXTOS = {
    "en": {"home": "Home", "artigos": "Articles", "direitos": "All rights reserved."},
    "pt": {"home": "Início", "artigos": "Artigos", "direitos": "Todos os direitos reservados."},
    "de": {"home": "Start", "artigos": "Artikel", "direitos": "Alle Rechte vorbehalten."},
    "fr": {"home": "Accueil", "artigos": "Articles", "direitos": "Tous droits réservés."},
    "es": {"home": "Inicio", "artigos": "Artículos", "direitos": "Todos los derechos reservados."},
}
PAGINAS_MENU = re.compile(r"(about|sobre|contact|contato|contacto|kontakt|ueber|uber|a-propos)", re.I)
PAGINAS_RODAPE = re.compile(r"(privacy|privacidade|datenschutz|confidentialit|terms|termos|disclosure|afiliad|impressum|contact|contato|about|sobre)", re.I)


def modelos() -> dict[str, dict[str, Any]]:
    out = {}
    for f in sorted(PASTA.glob("*.json")):
        try:
            out[f.stem] = json.loads(f.read_text(encoding="utf-8"))
        except Exception:  # noqa: BLE001
            continue
    return out


def css(m: dict[str, Any]) -> str:
    """CSS do modelo (para o GeneratePress). Variaveis --bap-* no :root; o resto usa so as variaveis."""
    p = m["paleta"]
    r = int(m.get("raio", 14))
    escuro = m.get("cabecalho") == "escuro"
    cab_bg = p.get("cabecalho_fundo", p["texto"]) if escuro else p["cartao"]
    cab_tx = "#ffffff" if escuro else p["texto"]
    fonte = m.get("fonte_texto", "system-ui,-apple-system,'Segoe UI',Roboto,'Helvetica Neue',Arial,sans-serif")
    titulos = m.get("fonte_titulos", fonte)
    larg = int(m.get("largura", 1180))
    return f"""
:root{{--bap-p:{p['primaria']};--bap-a:{p['acento']};--bap-t:{p['texto']};--bap-m:{p.get('suave','#6b7280')};--bap-bg:{p['fundo']};--bap-c:{p['cartao']};--bap-b:{p.get('borda','#e5e7eb')};--bap-r:{r}px;--bap-w:{larg}px}}
html{{-webkit-text-size-adjust:100%}}
body{{font-family:{fonte};color:var(--bap-t);background:var(--bap-bg);line-height:1.72;font-size:17px;-webkit-font-smoothing:antialiased}}
h1,h2,h3,h4,.main-title{{font-family:{titulos};color:var(--bap-t);letter-spacing:-.015em;line-height:1.22}}
a{{color:var(--bap-p);text-decoration-thickness:1px;text-underline-offset:3px}}
a:hover{{color:var(--bap-a)}}
:focus-visible{{outline:3px solid var(--bap-a);outline-offset:2px;border-radius:4px}}
.grid-container{{max-width:var(--bap-w)}}
/* cabecalho */
.site-header{{background:{cab_bg};border-bottom:1px solid var(--bap-b);{'box-shadow:0 2px 14px rgba(0,0,0,.18);' if escuro else 'box-shadow:0 1px 0 rgba(0,0,0,.02);'}}}
.inside-header{{padding:14px 20px;align-items:center}}
.main-title{{font-size:clamp(1.15rem,2.4vw,1.55rem);font-weight:800;margin:0}}
.main-title a,.main-title a:visited{{color:{cab_tx}}}
.site-description{{color:{'#cbd5e1' if escuro else 'var(--bap-m)'};font-size:.8rem;margin:0}}
.main-navigation,.main-navigation ul ul{{background:{cab_bg if escuro else 'transparent'}}}
.main-navigation .inside-navigation{{max-width:var(--bap-w);margin:0 auto}}
.main-navigation .main-nav ul li a,.main-navigation .menu-toggle{{color:{cab_tx};font-weight:600;font-size:.95rem;line-height:44px;padding:0 14px;border-radius:8px}}
.main-navigation .main-nav ul li:hover>a,.main-navigation .main-nav ul li.current-menu-item>a{{color:{'#fff' if escuro else 'var(--bap-p)'};background:{'rgba(255,255,255,.12)' if escuro else 'color-mix(in srgb,var(--bap-p) 9%,transparent)'}}}
.main-navigation .menu-toggle{{min-height:44px}}
/* conteudo */
.site-content{{padding:28px 0 8px}}
.separate-containers .inside-article,.separate-containers .comments-area,.separate-containers .page-header{{background:var(--bap-c);border:1px solid var(--bap-b);border-radius:var(--bap-r);box-shadow:0 1px 2px rgba(0,0,0,.04)}}
.entry-meta,.entry-meta a{{color:var(--bap-m);font-size:.82rem}}
.page-header .page-title{{font-size:1.6rem}}
/* lista de artigos em cartoes */
.blog .site-main,.archive .site-main,.search .site-main{{display:grid;grid-template-columns:repeat(auto-fill,minmax(min(100%,310px),1fr));gap:24px}}
.blog .site-main>*,.archive .site-main>*,.search .site-main>*{{margin:0}}
.blog .site-main>.paging-navigation,.archive .site-main>.paging-navigation,.search .site-main>.paging-navigation,.page-header{{grid-column:1/-1}}
.blog article.post,.archive article.post,.search article.post{{margin:0}}
.blog .inside-article,.archive .inside-article,.search .inside-article{{padding:0;height:100%;display:flex;flex-direction:column;overflow:hidden;transition:transform .15s,box-shadow .15s}}
.blog .inside-article:hover,.archive .inside-article:hover{{transform:translateY(-2px);box-shadow:0 10px 28px rgba(15,23,42,.10)}}
.blog .post-image,.archive .post-image,.search .post-image{{order:-1;margin:0}}
.blog .post-image img,.archive .post-image img,.search .post-image img{{width:100%;aspect-ratio:16/9;object-fit:cover;display:block;border-radius:0}}
.blog .entry-header,.archive .entry-header,.search .entry-header,.blog .entry-summary,.archive .entry-summary,.search .entry-summary,.blog .entry-content,.archive .entry-content{{padding:0 20px}}
.blog .entry-header,.archive .entry-header,.search .entry-header{{padding-top:16px}}
.blog .entry-summary,.archive .entry-summary,.blog .entry-content,.archive .entry-content{{font-size:.95rem;color:var(--bap-m)}}
.blog footer.entry-meta,.archive footer.entry-meta,.search footer.entry-meta{{padding:0 20px 18px;margin-top:auto}}
.blog .entry-title,.archive .entry-title,.search .entry-title{{font-size:1.18rem;line-height:1.3;margin-bottom:6px}}
.entry-title a{{color:var(--bap-t);text-decoration:none}}
.entry-title a:hover{{color:var(--bap-p)}}
.paging-navigation .nav-links{{display:flex;gap:8px;justify-content:center;flex-wrap:wrap}}
.paging-navigation .page-numbers{{padding:8px 14px;border:1px solid var(--bap-b);border-radius:999px;background:var(--bap-c);color:var(--bap-t);text-decoration:none}}
.paging-navigation .page-numbers.current{{background:var(--bap-p);border-color:var(--bap-p);color:#fff}}
/* artigo */
body.single .site-main,body.page .site-main{{max-width:820px;margin-left:auto!important;margin-right:auto!important}}
body.single .content-area,body.page .content-area{{width:100%}}
.blog .entry-meta .tags-links,.archive .entry-meta .tags-links,.search .entry-meta .tags-links,.blog .entry-meta .cat-links,.archive .entry-meta .cat-links,.search .entry-meta .cat-links{{display:none}}
.single .inside-article,.page .inside-article{{padding:clamp(20px,4.5vw,52px)}}
.single .entry-title,.page .entry-title{{font-size:clamp(1.75rem,4.2vw,2.55rem);margin-bottom:.4em}}
.single .post-image img,.page .post-image img{{width:100%;height:auto;border-radius:calc(var(--bap-r) - 4px);margin:0 0 1.4em}}
.entry-content{{font-size:1.06rem}}
.entry-content>*+*{{margin-top:1.1em}}
.entry-content h2{{font-size:clamp(1.4rem,3vw,1.85rem);margin:2em 0 .5em;padding-top:.2em}}
.entry-content h3{{font-size:clamp(1.15rem,2.4vw,1.35rem);margin:1.6em 0 .4em}}
.entry-content img{{max-width:100%;height:auto;border-radius:calc(var(--bap-r) - 4px)}}
.entry-content ul,.entry-content ol{{padding-left:1.3em}}
.entry-content li{{margin:.25em 0}}
.entry-content blockquote{{border-left:4px solid var(--bap-a);background:color-mix(in srgb,var(--bap-a) 7%,var(--bap-c));margin:1.4em 0;padding:14px 20px;border-radius:0 var(--bap-r) var(--bap-r) 0;font-style:normal}}
.entry-content table{{display:block;overflow-x:auto;max-width:100%;border-collapse:collapse;font-size:.95rem}}
.entry-content th{{background:color-mix(in srgb,var(--bap-p) 8%,var(--bap-c));text-align:left}}
.entry-content th,.entry-content td{{border:1px solid var(--bap-b);padding:10px 12px}}
.entry-content figure{{margin:1.6em 0}}
.entry-content figcaption{{font-size:.82rem;color:var(--bap-m);text-align:center;margin-top:6px}}
/* botoes */
button,html input[type=button],input[type=reset],input[type=submit],a.button,a.wp-block-button__link:not(.has-background){{background:var(--bap-a);color:#fff;border-radius:calc(var(--bap-r) - 4px);font-weight:700;padding:12px 22px;border:0;min-height:44px}}
button:hover,input[type=submit]:hover,a.button:hover,a.wp-block-button__link:not(.has-background):hover{{background:color-mix(in srgb,var(--bap-a) 88%,#000);color:#fff}}
input[type=text],input[type=email],input[type=url],input[type=search],textarea,select{{border:1px solid var(--bap-b);border-radius:10px;background:var(--bap-c);padding:11px 14px;min-height:44px}}
/* rodape */
.site-footer{{background:{p.get('rodape_fundo', p['texto'])};color:#cbd5e1;margin-top:40px}}
.site-info{{color:#cbd5e1;font-size:.85rem;padding:26px 20px;text-align:center}}
.site-info a{{color:#fff}}
.site-info a:hover{{color:var(--bap-a)}}
/* celular */
@media(max-width:768px){{
 body{{font-size:16.5px}}
 .site-content{{padding-top:16px}}
 .inside-header{{padding:10px 14px}}
 .blog .site-main,.archive .site-main{{gap:16px}}
 .single .site-main,.page .site-main{{max-width:100%}}
 .entry-content h2{{margin-top:1.7em}}
}}
@media(prefers-reduced-motion:reduce){{*{{transition:none!important;animation:none!important}}}}
"""


def _pagina_link(blog: Blog, wp: WordPress) -> list[dict[str, Any]]:
    try:
        r = wp.session.get(f"{wp.base}/pages", params={"per_page": 50, "status": "publish", "_fields": "id,link,slug,title"}, timeout=30)
        return r.json() if r.ok else []
    except Exception:  # noqa: BLE001
        return []


def _categorias(wp: WordPress) -> list[dict[str, Any]]:
    try:
        r = wp.session.get(f"{wp.base}/categories", params={"per_page": 50, "hide_empty": "true", "_fields": "id,link,name,count,slug"}, timeout=30)
        cats = r.json() if r.ok else []
        return [c for c in cats if c.get("slug") != "uncategorized" and c.get("count", 0) > 0]
    except Exception:  # noqa: BLE001
        return []


def montar(blog: Blog, nome: str | None = None) -> dict[str, Any]:
    """Monta o pacote que vai para o plugin (sem enviar)."""
    todos = modelos()
    prefs = read_json(blog.data_dir / "preferencias.json", {})
    nome = nome or prefs.get("tema_modelo") or PADRAO
    if nome not in todos:
        raise ValueError(f"modelo '{nome}' nao existe. Disponiveis: {', '.join(todos)}")
    m = todos[nome]
    # a paleta do site (se o painel/pesquisa definiu) vence a do modelo
    if isinstance(prefs.get("tema_paleta"), dict):
        m = {**m, "paleta": {**m["paleta"], **prefs["tema_paleta"]}}
    wp = WordPress(blog)
    lang = str(blog.language_code)[:2]
    tx = TEXTOS.get(lang, TEXTOS["en"])
    paginas = _pagina_link(blog, wp)
    cats = _categorias(wp)
    itens = [{"titulo": tx["home"], "url": blog.url + "/"}]
    itens += [{"titulo": c["name"], "url": c["link"]} for c in cats[:5]]
    itens += [{"titulo": re.sub(r"<[^>]+>", "", p["title"]["rendered"]), "url": p["link"]} for p in paginas
              if PAGINAS_MENU.search(p.get("slug", ""))][:2]
    rod_links = [f'<a href="{p["link"]}">{re.sub(r"<[^>]+>", "", p["title"]["rendered"])}</a>' for p in paginas
                 if PAGINAS_RODAPE.search(p.get("slug", ""))][:5]
    try:
        nome_site = wp.session.get(f"{blog.url}/wp-json", timeout=30).json().get("name") or blog.key
    except Exception:  # noqa: BLE001
        nome_site = blog.key
    rodape = f'© {datetime.now().year} <a href="{blog.url}/">{nome_site}</a>. {tx["direitos"]}'
    if rod_links:
        rodape += "<br>" + " · ".join(rod_links)
    gp = {"container_width": int(m.get("largura", 1180)), "layout_setting": "no-sidebar", "blog_layout_setting": "no-sidebar",
          "single_layout_setting": "no-sidebar", "archive_layout_setting": "no-sidebar", "footer_widget_setting": "0",
          "excerpt_length": 28, "back_to_top": "", **m.get("gp", {})}
    return {"slug": m.get("tema", "generatepress"), "modelo": nome, "settings": gp, "css": css(m), "menu": itens,
            "rodape": rodape, "limpar_exemplo": True,
            "locale": {"en": "en_US", "pt": "pt_BR", "de": "de_DE", "fr": "fr_FR", "es": "es_ES"}.get(lang)}


def _home_em_blocos(blog: Blog, wp: WordPress) -> str:
    """Home = grade de cartoes com os ultimos artigos (como no site de caes). Nao mexe em site de aluguel."""
    from .areas import area
    if area(blog) == "aluguel":
        return ""
    pref = read_json(blog.data_dir / "preferencias.json", {})
    if pref.get("home_em_blocos") is False:
        return ""
    s = wp.session.post(f"{blog.url}/wp-json/wp/v2/settings", json={"show_on_front": "posts"}, timeout=60)
    return "home em blocos (ultimos artigos)" if s.ok else f"home em blocos falhou: HTTP {s.status_code}"


def aplicar(blog: Blog, nome: str | None = None) -> str:
    pacote = montar(blog, nome)
    wp = WordPress(blog)
    r = wp.session.post(f"{blog.url}/wp-json/autopilot/v1/tema", json=pacote, timeout=300)
    if r.status_code == 404:
        return "o plugin Blog Autopilot Helper do site e antigo (sem a rota /tema): rode a acao 'plugin' e tente de novo"
    if not r.ok:
        raise RuntimeError(f"tema: HTTP {r.status_code}: {r.text[:400]}")
    res = r.json()
    passos_home = _home_em_blocos(blog, wp)
    if passos_home:
        res.setdefault("passos", []).append(passos_home)
    write_json(blog.data_dir / "tema.json", {"modelo": pacote["modelo"], "tema": res.get("tema"), "aplicado_em": datetime.now().isoformat(timespec="seconds"),
                                              "passos": res.get("passos", [])})
    registrar(blog.data_dir, "tema aplicado", f"Tema {res.get('tema')} + modelo {pacote['modelo']}", blog.url, res.get("passos", []))
    return "; ".join(res.get("passos", [])) or "ok"
