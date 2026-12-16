"""As 4 areas de negocio do sistema. Cada site pertence a UMA area, e cada area tem os seus modelos
de pagina principal (home), de artigo e de pagina, e o seu jeito de escrever.

- info:        afiliado de infoprodutos (ClickBank, Digistore24, MaxWeb, Hotmart...)
- marketplace: afiliado de produtos fisicos em marketplaces (Amazon, Shein, Mercado Livre...)
- ativo:       blogs de conteudo com AdSense, para vender depois
- aluguel:     sites de geracao de contatos para alugar a uma empresa local (rank & rent)
"""
from __future__ import annotations

from typing import Any

AREAS: dict[str, dict[str, Any]] = {
    "info": {
        "nome": "Infoprodutos", "plataformas": "ClickBank, Digistore24, MaxWeb, Hotmart",
        "familia": "digital",           # familia dos modelos de artigo em layouts.MODELOS
        "pref_artigo": "layout_digital",
        "modelos": {"home": ["portal", "jornal", "mosaico", "classico", "vitrine"], "artigo": ["review", "bridge", "destaque", "caixa", "faixa"], "pagina": ["bridge"]},
        "estilo": (
            "AREA: AFILIADO DE INFOPRODUTOS (ClickBank, Digistore24, MaxWeb, Hotmart).\n"
            "- Artigo que educa e cria confianca: dor real do leitor -> o que a ciencia diz -> caminhos possiveis -> "
            "o produto como uma das opcoes, apresentado com honestidade (o que e, para quem e e NAO e, garantia).\n"
            "- Tom de especialista independente; CTA leva ao site oficial do produto."),
    },
    "marketplace": {
        "nome": "Marketplaces", "plataformas": "Amazon, Shein, Mercado Livre",
        "familia": "fisico",
        "pref_artigo": "layout_fisico",
        "modelos": {"home": ["vitrine", "jornal", "mosaico", "classico", "portal"], "artigo": ["loja", "revista", "ranking", "comparador", "produto"], "pagina": []},
        "estilo": (
            "AREA: AFILIADO DE PRODUTOS FISICOS EM MARKETPLACES (Amazon, Shein, Mercado Livre).\n"
            "Escreva como os maiores sites de guia de compra (Wirecutter, RTINGS, Tom's Guide, Stiftung Warentest):\n"
            "- Logo no comeco, as escolhas rapidas: melhor no geral, melhor custo-beneficio, opcao premium (1 frase de por que).\n"
            "- Secao 'Como escolhemos' com os criterios objetivos (especificacoes, uso real, durabilidade, garantia).\n"
            "- Para cada produto: para quem e, pontos fortes, pontos fracos, especificacoes que importam.\n"
            "- 'O que observar antes de comprar' e 'erros comuns na compra'.\n"
            "- Tabela comparativa de especificacoes. Sem preco exato e sem estrelas da loja (mudam todo dia).\n"
            "- CTA curto e direto para ver o produto na loja ('Ver na Amazon', 'Ver preco atual')."),
    },
    "ativo": {
        "nome": "Blogs AdSense e venda", "plataformas": "Google AdSense + ClickBank; venda em Flippa, Motion Invest, Empire Flippers",
        "familia": "digital",
        "pref_artigo": "layout_digital",
        "modelos": {"home": ["portal", "jornal", "mosaico", "classico"], "artigo": ["bridge", "destaque", "caixa", "faixa"], "pagina": []},
        "estilo": (
            "AREA: BLOG DE CONTEUDO MONETIZADO COM ADSENSE (ativo para vender depois).\n"
            "- Responda a busca logo no primeiro paragrafo e depois aprofunde: passo a passo, exemplos, tabela, erros comuns, FAQ.\n"
            "- Texto perene (nao envelhece), original e util: experiencia pratica, numeros, comparacoes; nada que a IA do Google "
            "responda em uma linha.\n"
            "- O foco e o conteudo (o leitor ler mais, links internos). Se houver produto (ClickBank) do mesmo tema, entra como "
            "recurso extra: uma caixa discreta no meio e outra no fim ('Quer ir alem? ...'), dizendo com honestidade o que o "
            "produto entrega e para quem e. Sem promessa exagerada e sem tirar o leitor do artigo no comeco.\n"
            "- Paragrafos curtos e varios H2 (os anuncios entram entre as secoes)."),
    },
    "aluguel": {
        "nome": "Aluguel de sites", "plataformas": "geracao de contatos para empresas locais",
        "familia": "local",
        "pref_artigo": "layout_local",
        "modelos": {"home": ["landing"], "artigo": ["servico", "orcamento"], "pagina": ["servico", "orcamento"]},
        "estilo": (
            "AREA: SITE DE SERVICO LOCAL (gera contatos para uma empresa da cidade).\n"
            "- Texto que resolve a duvida E leva ao contato: quando da para resolver sozinho, quando chamar um profissional, "
            "como funciona o atendimento, o que influencia o preco (sem inventar valores), bairros atendidos.\n"
            "- Nada de produto de afiliado. O CTA e sempre WhatsApp, ligacao ou pedido de orcamento."),
    },
}


def area_de(prefs: dict) -> str:
    t = (prefs or {}).get("tipo_site") or ""
    if t == "aluguel":
        return "aluguel"
    if t == "marketplace":
        return "marketplace"
    if t == "ativo":
        return "ativo"
    return "info"


def area(blog) -> str:
    from .pipeline import preferencias
    if blog.get("tipo") == "local":
        return "aluguel"
    return area_de(preferencias(blog))
