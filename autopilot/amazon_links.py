"""Auditoria e conserto dos links da Amazon nos guias de compra ja publicados.

- conta links diretos (/dp/ASIN) e links de busca (/s?k=...), que levam a uma pagina de categoria
- para cada produto com link de busca, procura o ASIN real (so vale endereco de produto que apareceu na busca)
- troca o link no post e tira as fotos de banco de imagens do corpo (nao mostravam o produto)
"""
from __future__ import annotations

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
        raw = wp.get_post(p["id"])["content"]["raw"]
        if "amazon." not in raw or "bap-lx" not in raw:
            continue
        diretos = set(DIRETO.findall(raw))
        buscas = {unquote_plus(m[0]): m[1] for m in BUSCA.findall(raw)}
        total_dir += len(diretos)
        total_busca += len(buscas)
        novo = raw
        trocou = 0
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
            novo, nfig = FIGURA.subn("", novo)
            if novo != raw:
                wp.update_post(p["id"], {"content": novo})
        linhas.append(f"{p['link']}: {len(diretos)} diretos, {len(buscas)} de busca"
                      + (f", {trocou} trocados por link direto, {nfig} foto(s) de banco removida(s)" if corrigir else ""))
    ruins = [n for n, (a, _) in cache.items() if not a]
    resumo = (f"{total_dir} links diretos, {total_busca} de busca antes; {total_ok} trocados; "
              f"{len(ruins)} sem ASIN confirmado: " + "; ".join(ruins[:15]))
    return "\n  ".join(linhas + [resumo])
