"""Auditoria e conserto dos links da Amazon nos guias de compra ja publicados.

- conta links diretos (/dp/ASIN) e links de busca (/s?k=...), que levam a uma pagina de categoria
- para cada produto com link de busca, procura o ASIN real (so vale endereco de produto que apareceu na busca)
- troca o link no post e tira as fotos de banco de imagens do corpo (nao mostravam o produto)
"""
from __future__ import annotations

import html
import re
from urllib.parse import parse_qs, quote_plus, unquote_plus, urlparse

from . import amazon, llm
from .config import Blog
from .wordpress import WordPress

BUSCA = re.compile(r'https://www\.amazon\.[a-z.]+/s\?k=([^&"\s]+)&(?:amp;)?tag=([A-Za-z0-9-]+)')
DIRETO = re.compile(r'https://www\.amazon\.[a-z.]+/dp/([A-Z0-9]{10})\?tag=')
FIGURA = re.compile(r'<figure class="bap-figure">.*?</figure>', re.S)


def _tokens(t: str) -> set[str]:
    return {w for w in re.findall(r"[a-zäöüß0-9]+", t.lower()) if len(w) > 2}


def achar_asin(blog: Blog, busca: str) -> tuple[str, str]:
    """(asin, titulo) ou ('', '') se nenhum endereco de produto da Amazon do pais apareceu na busca para esse nome."""
    loja = amazon.LOJA.get(blog.country.upper(), "www.amazon.com")
    llm.checar_orcamento()
    resp = llm.client().messages.create(
        model=blog.model, max_tokens=3000, thinking={"type": "disabled"},
        tools=[{"type": blog.get("web_search_tool", "web_search_20250305"), "name": "web_search", "max_uses": 3}],
        messages=[{"role": "user", "content": f"Encontre a pagina do produto '{busca}' na {loja} (busque '{busca} {loja}' e '{busca} amazon'). "
                                               "Responda so com o nome do produto encontrado."}])
    llm.record(resp, blog.model, "amazon-asin")
    vistos = amazon.asins_vistos(resp, loja)
    alvo = _tokens(busca)
    melhor, pts = ("", ""), 0.0
    for asin, tit in vistos.items():
        comum = len(alvo & _tokens(tit)) / max(1, len(alvo))
        if comum > pts:
            melhor, pts = (asin, tit), comum
    return melhor if pts >= 0.6 else ("", "")


def auditar(blog: Blog, corrigir: bool = True) -> str:
    wp = WordPress(blog)
    linhas, total_dir, total_busca, total_ok = [], 0, 0, 0
    cache: dict[str, tuple[str, str]] = {}
    for p in wp.all_posts():
        try:
            raw = wp.get_post(p["id"])["content"]["raw"]
        except Exception as e:  # noqa: BLE001  post que responde erro 500: pula e segue
            linhas.append(f"{p['link']}: PULADO ({str(e)[:60]})")
            continue
        if "amazon." not in raw or "bap-lx" not in raw:
            continue
        diretos = set(DIRETO.findall(raw))
        buscas = {unquote_plus(m[0]): m[1] for m in BUSCA.findall(raw)}
        total_dir += len(diretos)
        total_busca += len(buscas)
        novo = raw
        trocou = 0
        trocou_nome = 0
        if corrigir:
            for nome, tag in buscas.items():
                if nome not in cache:
                    try:
                        cache[nome] = achar_asin(blog, nome)
                    except Exception as e:  # noqa: BLE001
                        print(f"  (ASIN de '{nome}': {e})", flush=True)
                        cache[nome] = ("", "")
                asin, tit = cache[nome]
                if asin:
                    loja = amazon.LOJA.get(blog.country.upper(), "www.amazon.com")
                    novo = re.sub(r'https://www\.amazon\.[a-z.]+/s\?k=' + re.escape(quote_plus(nome)) + r'&(?:amp;)?tag=' + re.escape(tag),
                                  f"https://{loja}/dp/{asin}?tag={tag}", novo)
                    trocou += 1
                    total_ok += 1
            # produto sem ASIN confirmado: a busca passa a usar o NOME QUE O ARTIGO MOSTRA (no idioma do site),
            # em vez do nome em ingles/feed; o leitor cai na lista com esse produto em primeiro
            for nome, tag in buscas.items():
                if cache.get(nome, ("", ""))[0]:
                    continue
                padrao = re.compile(r'https://www\.amazon\.[a-z.]+/s\?k=' + re.escape(quote_plus(nome)) + r'&(?:amp;)?tag=' + re.escape(tag))
                loja = amazon.LOJA.get(blog.country.upper(), "www.amazon.com")

                def _troca(m):
                    ant = novo[max(0, m.start() - 1800):m.start()]
                    nm = re.findall(r'class="bap-(?:hr|lx)-name">([^<]{3,90})<', ant)
                    if not nm:
                        return m.group(0)
                    vis = re.sub(r"\s+", " ", html.unescape(nm[-1])).strip()
                    return f"https://{loja}/s?k={quote_plus(vis)}{'&amp;' if '&amp;' in m.group(0) else '&'}tag={tag}"
                antes = novo
                novo = padrao.sub(_troca, novo)
                if novo != antes:
                    trocou_nome += 1
            novo, nfig = FIGURA.subn("", novo)
            if novo != raw:
                try:
                    wp.update_post(p["id"], {"content": novo})
                except Exception as e:  # noqa: BLE001
                    linhas.append(f"{p['link']}: NAO SALVOU ({str(e)[:60]})")
                    continue
        linhas.append(f"{p['link']}: {len(diretos)} diretos, {len(buscas)} de busca"
                      + (f", {trocou} trocados por link direto, {trocou_nome} busca(s) com o nome do artigo, {nfig} foto(s) de banco removida(s)" if corrigir else ""))
    ruins = [n for n, (a, _) in cache.items() if not a]
    resumo = (f"{total_dir} links diretos, {total_busca} de busca antes; {total_ok} trocados; "
              f"{len(ruins)} sem ASIN confirmado: " + "; ".join(ruins[:15]))
    return "\n  ".join(linhas + [resumo])


TITULOS = {"type": "object", "properties": {"h1": {"type": "string"}, "seo_title": {"type": "string"}, "meta": {"type": "string"}},
           "required": ["h1", "seo_title", "meta"]}


def titulos(blog: Blog) -> str:
    """Reescreve os titulos dos guias (sem 'Test'/'Testsieger': a redacao nao testa os produtos) e varia o formato."""
    wp = WordPress(blog)
    formatos = ["{X} kaufen: {N} Modelle im Vergleich", "Welche {X} ist die richtige? Ratgeber {A}", "{X} Empfehlungen: so wählst du richtig",
                "Die besten {X} im Überblick ({A})", "{X}: Worauf du beim Kauf achten solltest", "{X} im Vergleich: {N} Optionen {A}"]
    out, i = [], 0
    for p in wp.all_posts():
        raw = wp.get_post(p["id"])["content"]["raw"]
        if "bap-lx" not in raw or "amazon." not in raw:
            continue
        atual = re.sub(r"<[^>]+>", "", p["title"]["rendered"])
        if not re.search(r"(?i)\btest|getestet", atual):
            continue
        llm.checar_orcamento()
        nomes = re.findall(r'class="bap-lx-title">(?:\d+\.\s*)?([^<]+)', raw)[:6]
        formato = formatos[i % len(formatos)]
        i += 1
        d = llm.structured(
            f"Titulo atual de um guia de compra alemao (afiliado Amazon): '{atual}'. Produtos: {nomes}.\n"
            f"Reescreva h1 e seo_title (ate 60 caracteres, termo principal no inicio) e meta (ate 150) em alemao, sem as palavras Test/Testsieger/getestet "
            f"(a redacao NAO testou os produtos), sem prometer cura. Formato sugerido: '{formato}' (X = tipo de produto, N = numero de produtos, A = 2026). "
            "Natuerlich, nao identico aos outros guias.", TITULOS, model=blog.model, max_tokens=600, tag="amazon-titulos")
        wp.update_post(p["id"], {"title": d["h1"], "meta": {"rank_math_title": d["seo_title"], "rank_math_description": d["meta"]}})
        out.append(f"{atual}  ->  {d['h1']}")
    return "\n  ".join(out) or "nenhum titulo para ajustar"


# ---------------- fotos reais dos produtos (SiteStripe) ----------------
_URL_IMG = re.compile(r'(https?://[^\s"\'<>]+?\.(?:jpg|jpeg|png|webp))', re.I)


def carregar_fotos(blog: Blog) -> dict[str, str]:
    """ASIN -> URL da imagem hospedada na Amazon (colada pelo dono via SiteStripe). Aceita a URL ou o codigo <img ...> inteiro."""
    from .storage import read_json
    d = read_json(blog.data_dir / "fotos_amazon.json", {})
    out = {}
    for asin, v in (d.get("fotos") if isinstance(d, dict) and "fotos" in d else d).items():
        m = _URL_IMG.search(str(v or ""))
        if m and re.fullmatch(r"[A-Z0-9]{10}", asin):
            out[asin] = m.group(1)
    return out


_A_IMG = re.compile(r'(<a class="bap-(?:lx-pimg|hr-img)" href="https://www\.amazon\.[a-z.]+/dp/([A-Z0-9]{10})[^"]*"[^>]*>)<img src="[^"]*"')


def fotos(blog: Blog) -> str:
    """Lista os produtos dos guias publicados em data/<blog>/fotos_amazon.json e troca os cartoes desenhados pelas fotos informadas."""
    from .storage import read_json, write_json
    wp = WordPress(blog)
    mapa = carregar_fotos(blog)
    arq = blog.data_dir / "fotos_amazon.json"
    cur = read_json(arq, {})
    lista = dict(cur.get("fotos", cur)) if isinstance(cur, dict) else {}
    nomes = dict(cur.get("produtos", {})) if isinstance(cur, dict) else {}
    trocados = 0
    for p in wp.all_posts():
        raw = wp.get_post(p["id"])["content"]["raw"]
        if "bap-lx" not in raw or "/dp/" not in raw:
            continue
        for m in re.finditer(r'href="https://www\.amazon\.[a-z.]+/dp/([A-Z0-9]{10})[^"]*"[^>]*><img [^>]*alt="([^"]*)"', raw):
            lista.setdefault(m.group(1), "")
            nomes.setdefault(m.group(1), m.group(2))
        for a in set(DIRETO.findall(raw)):
            lista.setdefault(a, "")
        if not mapa:
            continue
        novo = _A_IMG.sub(lambda m: f'{m.group(1)}<img src="{mapa[m.group(2)]}"' if m.group(2) in mapa else m.group(0), raw)
        if novo != raw:
            wp.update_post(p["id"], {"content": novo})
            trocados += 1
    write_json(arq, {"instrucoes": "Cole em 'fotos' a URL da imagem (SiteStripe > Imagem) de cada ASIN; depois rode amazon-links com kw 'fotos'.",
                     "produtos": nomes, "fotos": lista})
    falta = [a for a, v in lista.items() if not v]
    return f"{trocados} guias atualizados com fotos reais; {len(mapa)} fotos informadas; {len(falta)} produtos ainda sem foto"
