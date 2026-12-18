"""Modelos de layout que entram dentro dos artigos.

Tres familias:
  fisico  (Amazon e lojas): loja, revista, ranking, comparador
  digital (Digistore24, ClickBank, Hotmart, NutriProfits): review, bridge
  local   (aluguel de sites / geracao de contatos): servico, orcamento

Cada modelo devolve {"topo": html depois da introducao, "corpo": html antes do FAQ}.
O visual vem do CSS do plugin (classes bap-lx-*), entao muda em todos os posts sem reescrever nada.
Os botoes de WhatsApp/telefone/formulario dos modelos locais NAO gravam o numero no texto: o plugin coloca
o contato atual de quem esta alugando o site. Trocou o inquilino, trocou o contato em todos os posts na hora.
"""
from __future__ import annotations

import html
import re
from typing import Any, Callable

T = {
    "de": dict(escolha="Unsere Empfehlungen auf einen Blick", melhor="Unsere Empfehlung", custo="Preis-Leistungs-Tipp", premium="Premium-Wahl",
               botao="Preis auf Amazon prüfen", tabela="Vergleichstabelle", produto="Produkt", ideal="Ideal für", nota="Bewertung der Redaktion",
               pros="Vorteile", contras="Nachteile", dados="Wichtigste Daten", ver="Ansehen", como="So haben wir ausgewählt",
               vencedor="Unsere Wahl", tambem="Auch gut", veredito="Fazit", ranking="Die besten im Vergleich", criterios="Bewertung im Detail",
               sim="ja", nao="nein", recebe="Das bekommst du", paraquem="Passt zu dir, wenn …", naopara="Eher nicht, wenn …",
               garantia="Garantie", botao_dig="Zum offiziellen Angebot", resumo="Kurz zusammengefasst",
               aviso_amz="Als Amazon-Partner verdienen wir an qualifizierten Verkäufen. Für dich ändert sich der Preis nicht. Preise und Verfügbarkeit können sich ändern.",
               aviso_dig="Hinweis: Dieser Link ist ein Partnerlink. Kaufst du darüber, erhalten wir eine Provision; der Preis ändert sich für dich nicht."),
    "en": dict(escolha="Our top picks at a glance", melhor="Best overall", custo="Best value", premium="Premium pick",
               botao="Check price on Amazon", tabela="Comparison table", produto="Product", ideal="Best for", nota="Our rating",
               pros="Pros", contras="Cons", dados="Key facts", ver="View", como="How we chose",
               vencedor="Our pick", tambem="Also great", veredito="Verdict", ranking="The best, ranked", criterios="Scores in detail",
               sim="yes", nao="no", recebe="What you get", paraquem="Right for you if…", naopara="Skip it if…",
               garantia="Guarantee", botao_dig="Go to the official site", resumo="Quick summary",
               aviso_amz="As an Amazon Associate we earn from qualifying purchases, at no extra cost to you. Prices and availability change.",
               aviso_dig="Disclosure: this is an affiliate link. If you buy through it we may earn a commission at no extra cost to you."),
    "es": dict(escolha="Nuestras recomendaciones de un vistazo", melhor="La mejor opción", custo="Mejor calidad-precio", premium="Opción premium",
               botao="Ver precio en Amazon", tabela="Tabla comparativa", produto="Producto", ideal="Ideal para", nota="Calificación de la redacción",
               pros="Ventajas", contras="Desventajas", dados="Datos clave", ver="Ver", como="Cómo elegimos",
               vencedor="Nuestra elección", tambem="También muy bueno", veredito="Veredicto", ranking="Los mejores, en orden", criterios="Calificación detallada",
               sim="sí", nao="no", recebe="Lo que recibes", paraquem="Es para ti si…", naopara="Mejor no, si…",
               garantia="Garantía", botao_dig="Ir al sitio oficial", resumo="En resumen",
               aviso_amz="Como afiliados de Amazon, ganamos una comisión por compras que cumplen los requisitos, sin costo extra para ti. Precios y disponibilidad pueden cambiar.",
               aviso_dig="Aviso: este es un enlace de afiliado. Si compras a través de él, recibimos una comisión sin costo extra para ti."),
    "pt": dict(escolha="Nossas recomendações", melhor="Melhor escolha", custo="Melhor custo-benefício", premium="Opção premium",
               botao="Ver preço na Amazon", tabela="Tabela comparativa", produto="Produto", ideal="Ideal para", nota="Nota da redação",
               pros="Pontos fortes", contras="Pontos fracos", dados="Dados principais", ver="Ver", como="Como escolhemos",
               vencedor="Nossa escolha", tambem="Também é ótimo", veredito="Veredito", ranking="Os melhores, em ordem", criterios="Notas em detalhe",
               sim="sim", nao="não", recebe="O que você recebe", paraquem="É para você se…", naopara="Não é para você se…",
               garantia="Garantia", botao_dig="Ir para o site oficial", resumo="Resumo rápido",
               aviso_amz="Como associados da Amazon, ganhamos com compras qualificadas, sem custo extra para você. Preços e disponibilidade podem mudar.",
               aviso_dig="Aviso: este é um link de afiliado. Se você comprar por ele, recebemos uma comissão, sem custo extra para você."),
}
TL = {  # textos dos modelos locais
    "pt": dict(whats="Chamar no WhatsApp", ligar="Ligar agora", orc="Pedir orçamento grátis", servicos="Serviços", bairros="Atendemos em",
               passos="Como funciona", porque="Por que escolher", nome="Seu nome", tel="WhatsApp ou telefone", msg="O que você precisa?",
               enviar="Enviar pedido de orçamento", ok="Recebemos seu pedido! Respondemos em breve.", resposta="Resposta rápida, sem compromisso",
               etapa="Passo", fazemos="O que fazemos", ou_form="ou peça orçamento pelo formulário ↓", local="Atendimento em",
               garantias=["Orçamento sem compromisso", "Resposta rápida pelo WhatsApp", "Atendimento em toda a cidade"],
               fale="Fale agora com um especialista", fale_sub="Conte o problema pelo WhatsApp ou deixe seu contato que retornamos."),
    "de": dict(whats="Per WhatsApp schreiben", ligar="Jetzt anrufen", orc="Kostenloses Angebot anfordern", servicos="Leistungen", bairros="Einsatzgebiet",
               passos="So funktioniert's", porque="Warum wir", nome="Ihr Name", tel="Telefon", msg="Worum geht es?", enviar="Anfrage senden",
               ok="Danke! Wir melden uns in Kürze.", resposta="Schnelle Antwort, unverbindlich", etapa="Schritt", fazemos="Unsere Leistungen", ou_form="oder Angebot per Formular anfordern ↓", local="Im Einsatz in", garantias=["Unverbindliches Angebot", "Schnelle Antwort per WhatsApp", "Im ganzen Stadtgebiet"], fale="Jetzt mit einem Fachmann sprechen", fale_sub="Schildern Sie das Problem per WhatsApp oder hinterlassen Sie Ihre Nummer."),
    "en": dict(whats="Message us on WhatsApp", ligar="Call now", orc="Get a free quote", servicos="Services", bairros="Areas we serve",
               passos="How it works", porque="Why choose us", nome="Your name", tel="Phone", msg="What do you need?", enviar="Request my quote",
               ok="Thanks! We'll get back to you shortly.", resposta="Fast reply, no obligation", etapa="Step", fazemos="What we do", ou_form="or request a quote with the form ↓", local="Serving", garantias=["Free, no-obligation quote", "Fast reply on WhatsApp", "We cover the whole city"], fale="Talk to a specialist now", fale_sub="Describe the problem on WhatsApp or leave your number and we will call you back."),
    "es": dict(whats="Escríbenos por WhatsApp", ligar="Llamar ahora", orc="Pide tu cotización gratis", servicos="Servicios", bairros="Zonas que atendemos",
               passos="Cómo funciona", porque="Por qué elegirnos", nome="Tu nombre", tel="WhatsApp o teléfono", msg="¿Qué necesitas?",
               enviar="Enviar solicitud", ok="¡Recibimos tu solicitud! Te respondemos pronto.", resposta="Respuesta rápida, sin compromiso", etapa="Paso", fazemos="Lo que hacemos", ou_form="o pide tu cotización con el formulario ↓", local="Atendemos en", garantias=["Cotización sin compromiso", "Respuesta rápida por WhatsApp", "Atendemos toda la ciudad"], fale="Habla ahora con un especialista", fale_sub="Cuéntanos el problema por WhatsApp o deja tu número y te llamamos."),
}

MODELOS: dict[str, dict[str, Any]] = {
    "loja": {"familia": "fisico", "nome": "Loja", "inspiracao": "vitrines de comparação de preço",
             "descricao": "3 destaques com selo logo no começo, tabela comparativa e um cartão completo por produto. Bom para 'beste X' com muitos produtos."},
    "revista": {"familia": "fisico", "nome": "Revista (vencedor + alternativas)", "inspiracao": "Wirecutter e Stiftung Warentest",
                "descricao": "Um vencedor em destaque com veredito, depois 'também é ótimo' e como testamos. Passa confiança; bom para temas de saúde."},
    "ranking": {"familia": "fisico", "nome": "Ranking com notas", "inspiracao": "RTINGS (notas por critério)",
                "descricao": "Lista numerada 1, 2, 3 com barras de nota por critério (precisão, uso, custo-benefício). Bom para 'Test' e 'Top 5'."},
    "comparador": {"familia": "fisico", "nome": "Comparador lado a lado", "inspiracao": "comparadores de ficha técnica",
                   "descricao": "Tabela grande com ✓/✗ por recurso e cartões curtos. Bom para 'X vs Y' e produtos técnicos."},
    "produto": {"familia": "fisico", "nome": "Produto unico (review)", "inspiracao": "paginas de review de um produto, busca 'Marca Modelo Erfahrungen'",
                "descricao": "Um produto em destaque: veredito, nota por criterio, para quem e, pros/contras, dados tecnicos e botao forte; alternativas no fim."},
    "review": {"familia": "digital", "nome": "Review de infoproduto", "inspiracao": "reviews honestas de cursos e programas",
               "descricao": "Caixa de resumo com nota, o que você recebe, para quem é e para quem não é, garantia, prós/contras e veredito."},
    "bridge": {"familia": "digital", "nome": "Página ponte (pré-venda)", "inspiracao": "bridge pages de afiliados de marketplace",
               "descricao": "Curta e direta: problema, o que o produto propõe, 3 benefícios, garantia e botão. Para Digistore24/ClickBank/Hotmart."},
    "servico": {"familia": "local", "nome": "Serviço local", "inspiracao": "sites de rank & rent de serviços",
                "descricao": "Faixa com WhatsApp e telefone no topo, serviços, bairros atendidos, como funciona e formulário de orçamento."},
    "landing": {"familia": "pagina", "nome": "Página principal (landing)", "inspiracao": "landing pages de serviços locais que mais convertem",
                "descricao": "Página inteira de vendas para a home do site de aluguel: chamada forte, WhatsApp e telefone, serviços, como funciona, bairros, dúvidas e formulário."},
    "portal": {"familia": "pagina", "nome": "Portal de conteúdo (home)", "inspiracao": "Healthline, Verywell e portais de reviews",
               "descricao": "Home de site de infoprodutos: chamada de autoridade, artigo em destaque, guias recentes, temas e como trabalhamos. Passa confiança antes do clique no produto."},
    "vitrine": {"familia": "pagina", "nome": "Vitrine de guias de compra (home)", "inspiracao": "Wirecutter, Tom's Guide e comparadores",
                "descricao": "Home de site de marketplace: categorias em destaque, guias 'os melhores' em cartões de loja, comparativos e como escolhemos os produtos."},
    "jornal": {"familia": "pagina", "nome": "Jornal (manchete + lista)", "inspiracao": "primeira página de portal de notícias de saúde",
               "descricao": "Home em estilo jornal: manchete grande à esquerda, lista de últimas matérias à direita, depois faixas por tema."},
    "mosaico": {"familia": "pagina", "nome": "Mosaico de temas", "inspiracao": "hubs de temas de revistas de bem-estar",
                "descricao": "Home com blocos grandes de temas (um por categoria) e grade de artigos; ótima para navegar por dor ou assunto."},
    "classico": {"familia": "pagina", "nome": "Blog clássico (lista)", "inspiracao": "blogs editoriais limpos",
                 "descricao": "Home limpa de blog: cabeçalho curto e lista de artigos em linhas com imagem ao lado; leitura rápida e foco em conteúdo."},
    "destaque": {"familia": "digital", "nome": "Destaque do produto", "inspiracao": "cartão de produto em guias de saúde",
                 "descricao": "Cartão de destaque com nome, 3 benefícios e botão logo depois da introdução; fecha com faixa de veredito curta."},
    "caixa": {"familia": "digital", "nome": "Caixa de avaliação", "inspiracao": "boxes de avaliação editorial",
              "descricao": "Caixa compacta com nota, prós e contras e botão no meio do texto; sem blocos longos."},
    "faixa": {"familia": "digital", "nome": "Faixa de confiança", "inspiracao": "artigos de conteúdo com faixa de garantia",
              "descricao": "Faixa fina de CTA com garantia no topo e um bloco de pergunta-resposta curto no fim; mantém o texto como protagonista."},
    "orcamento": {"familia": "local", "nome": "Orçamento rápido", "inspiracao": "landing pages de geração de contatos",
                  "descricao": "Formulário de orçamento em destaque logo no começo, 3 passos e botão de WhatsApp fixo. Para pegar o máximo de contatos."},
}


AREA_DO_MODELO = {"loja": "marketplace", "revista": "marketplace", "ranking": "marketplace", "comparador": "marketplace", "vitrine": "marketplace",
                  "review": "info", "bridge": "info", "portal": "info", "jornal": "info", "mosaico": "info", "classico": "info", "destaque": "info", "caixa": "info", "faixa": "info", "servico": "aluguel", "orcamento": "aluguel", "landing": "aluguel"}
for _k, _m in MODELOS.items():
    _m["area"] = AREA_DO_MODELO.get(_k, "")
    _m["tipo"] = "home" if _k in ("portal", "vitrine", "landing", "jornal", "mosaico", "classico") else "artigo"


def _e(s: Any) -> str:
    return html.escape(str(s or ""))


def _t(lang: str) -> dict:
    return T.get(lang, T["en"])


def _estrelas(n: float) -> str:
    c = round(float(n or 0) * 2) / 2
    return "".join("★" if i + 1 <= c else ("⯪" if i + 0.5 == c else "☆") for i in range(5))


REL = 'rel="sponsored nofollow noopener" target="_blank"'
SEL = ("melhor", "custo", "premium")


def _selo(p: dict, t: dict) -> str:
    s = p.get("selo")
    return f'<span class="bap-lx-badge bap-lx-b-{_e(s)}">{_e(t[s])}</span>' if s in SEL else ""


def _btn(href: str, txt: str, extra: str = "") -> str:
    return f'<a class="bap-lx-btn {extra}" href="{_e(href)}" {REL}>{_e(txt)}</a>'


def _pc(p: dict, t: dict) -> str:
    return (f'<div class="bap-lx-pc"><div><p class="bap-lx-pro">{_e(t["pros"])}</p><ul>' + "".join(f"<li>{_e(x)}</li>" for x in p.get("pros") or []) +
            f'</ul></div><div><p class="bap-lx-con">{_e(t["contras"])}</p><ul>' + "".join(f"<li>{_e(x)}</li>" for x in p.get("contras") or []) + "</ul></div></div>")


def _specs(p: dict, t: dict) -> str:
    d = p.get("dados") or []
    return (f'<table class="bap-lx-specs"><caption>{_e(t["dados"])}</caption>' +
            "".join(f'<tr><th>{_e(x["k"])}</th><td>{_e(x["v"])}</td></tr>' for x in d) + "</table>") if d else ""


def _nota(p: dict) -> str:
    return f'<span class="bap-lx-stars">{_estrelas(p.get("nota"))}</span> <b>{float(p.get("nota") or 0):.1f}</b>'


def _pimg(p: dict, link) -> str:
    """Imagem do produto (desenhada pelo sistema), clicavel para o link de afiliado."""
    u = p.get("imagem")
    return (f'<a class="bap-lx-pimg" href="{_e(link(p))}" {REL}><img src="{_e(u)}" alt="{_e(p["nome"])}" loading="lazy" {'width="200" height="200" style="max-width:220px;height:auto"' if p.get("quadrada") else 'width="1200" height="630"'}></a>' if u else "")


def _aviso(txt: str) -> str:
    return f'<p class="bap-lx-disc">{_e(txt)}</p>'


# ---------------- fisicos ----------------

HERO = {
    "de": dict(tag="🏆 Unsere Top-Empfehlung", btn="Aktuellen Preis auf Amazon ansehen →", mais="Weitere starke Alternativen", btn2="Zum Angebot →",
               chips=["Unabhängig recherchiert", "Für dich ohne Mehrkosten", "Verfügbarkeit direkt prüfen"], kicker="Jetzt Empfehlung ansehen"),
    "en": dict(tag="🏆 Our top pick", btn="See today's price on Amazon →", mais="More strong alternatives", btn2="View deal →",
               chips=["Independently researched", "No extra cost to you", "Check availability now"], kicker="See the winner now"),
    "es": dict(tag="🏆 Nuestra mejor elección", btn="Ver el precio de hoy en Amazon →", mais="Otras alternativas muy buenas", btn2="Ver oferta →",
               chips=["Investigado de forma independiente", "Sin costo extra para ti", "Comprueba la disponibilidad"], kicker="Ver la ganadora"),
    "pt": dict(tag="🏆 Nossa melhor escolha", btn="Ver o preço de hoje na Amazon →", mais="Outras boas alternativas", btn2="Ver oferta →",
               chips=["Pesquisa independente", "Sem custo extra para você", "Confira a disponibilidade"], kicker="Ver a vencedora"),
}


def _hero(lang: str, ps: list, link, t: dict, img: str = "", ordenar: bool = True) -> str:
    """Topo de venda: cartao grande da melhor opcao (imagem clicavel + botao forte) e as outras duas logo abaixo."""
    h = HERO.get(lang, HERO["en"])
    ps = sorted(ps, key=lambda p: -float(p.get("nota") or 0)) if ordenar else list(ps)
    if not ps:
        return ""
    top, outros = ps[0], ps[1:3]
    foto = (f'<a class="bap-hr-img" href="{_e(link(top))}" {REL}><img src="{_e(img)}" alt="{_e(top["nome"])}" loading="eager"{' style="object-fit:contain;background:#fff;padding:8px"' if top.get("quadrada") else ""}></a>' if img else "")
    chips = "".join(f"<li>{_e(c)}</li>" for c in h["chips"])
    alt = "".join(f'<div class="bap-hr-mini">{_selo(p, t)}<b>{_e(p["nome"])}</b><span>{_nota(p)}</span>'
                  f'<a class="bap-hr-go bap-hr-go2" href="{_e(link(p))}" {REL}>{_e(h["btn2"])}</a></div>' for p in outros)
    return (f'<div class="bap-lx bap-hr"><p class="bap-hr-tag">{_e(h["tag"])}</p><div class="bap-hr-main">{foto}<div class="bap-hr-body">'
            f'{_selo(top, t)}<p class="bap-hr-name">{_e(top["nome"])}</p><p class="bap-hr-st">{_nota(top)} <span>· {_e(t["nota"])}</span></p>'
            f'<p class="bap-hr-v">{_e(top.get("veredito") or top.get("resumo") or "")}</p>'
            f'<a class="bap-hr-go" href="{_e(link(top))}" {REL}>{_e(h["btn"])}</a><ul class="bap-hr-chips">{chips}</ul></div></div>'
            + (f'<p class="bap-hr-more">{_e(h["mais"])}</p><div class="bap-hr-row">{alt}</div>' if alt else "") + '</div>')

def _loja(lang, d, link):
    t, ps = _t(lang), d.get("produtos") or []
    dest = [p for p in ps if p.get("selo") in SEL][:3] or ps[:3]
    topo = _hero(lang, ps, link, t, d.get("imagem", "")) + (f'<div class="bap-lx bap-lx-loja-top"><p class="bap-lx-h">{_e(t["escolha"])}</p><div class="bap-lx-grid">' +
            "".join(f'<div class="bap-lx-pick">{_selo(p, t)}<p class="bap-lx-name">{_e(p["nome"])}</p><p>{_nota(p)}</p>'
                    f'<p class="bap-lx-for">{_e(t["ideal"])}: {_e(p.get("ideal_para"))}</p>{_btn(link(p), t["botao"])}</div>' for p in dest) +
            f'</div>{_aviso(t["aviso_amz"])}</div>')
    tab = (f'<div class="bap-lx"><p class="bap-lx-h">{_e(t["tabela"])}</p><div class="bap-lx-scroll"><table><thead><tr><th>{_e(t["produto"])}</th>'
           f'<th>{_e(t["nota"])}</th><th>{_e(t["ideal"])}</th><th></th></tr></thead><tbody>' +
           "".join(f'<tr><td><b>{_e(p["nome"])}</b><br>{_selo(p, t)}</td><td>{_nota(p)}</td><td>{_e(p.get("ideal_para"))}</td>'
                   f'<td>{_btn(link(p), t["ver"], "bap-lx-sm")}</td></tr>' for p in ps) + "</tbody></table></div></div>")
    cards = "".join(f'<div class="bap-lx bap-lx-card" id="product-{i + 1}">{_selo(p, t)}<h3 class="bap-lx-title">{i + 1}. {_e(p["nome"])}</h3>{_pimg(p, link)}'
                    f'<p>{_nota(p)} <span class="bap-lx-mut">· {_e(t["nota"])}</span></p><p>{_e(p.get("resumo"))}</p>'
                    f'<p class="bap-lx-for"><b>{_e(t["ideal"])}:</b> {_e(p.get("ideal_para"))}</p>{_pc(p, t)}{_specs(p, t)}'
                    f'{_btn(link(p), t["botao"], "bap-lx-big")}</div>' for i, p in enumerate(ps))
    como = f'<p class="bap-lx-how"><b>{_e(t["como"])}:</b> {_e(d.get("como_escolhemos"))}</p>' if d.get("como_escolhemos") else ""
    return {"topo": topo, "alto": "1", "corpo": tab + como + cards + _aviso(t["aviso_amz"])}


def _revista(lang, d, link):
    t, ps = _t(lang), d.get("produtos") or []
    if not ps:
        return {"topo": "", "corpo": ""}
    w = next((p for p in ps if p.get("selo") == "melhor"), ps[0])
    outros = [p for p in ps if p is not w]
    topo = (f'<div class="bap-lx bap-lx-rev"><p class="bap-lx-kicker">{_e(t["vencedor"])}</p><h3 class="bap-lx-title">{_e(w["nome"])}</h3>'
            f'<p class="bap-lx-verdict">{_e(w.get("veredito") or w.get("resumo"))}</p><p>{_nota(w)} <span class="bap-lx-mut">· {_e(t["nota"])}</span></p>'
            f'{_btn(link(w), t["botao"])}' +
            (f'<div class="bap-lx-also"><p class="bap-lx-kicker2">{_e(t["tambem"])}</p>' +
             "".join(f'<p><b>{_e(t[p["selo"]]) + ": " if p.get("selo") in SEL else ""}{_e(p["nome"])}</b> — {_e(p.get("ideal_para"))} '
                     f'<a href="{_e(link(p))}" {REL}>{_e(t["ver"])} →</a></p>' for p in outros[:3]) + "</div>" if outros else "") +
            f'{_aviso(t["aviso_amz"])}</div>')
    corpo = (f'<div class="bap-lx bap-lx-rev-how"><p class="bap-lx-h">{_e(t["como"])}</p><p>{_e(d.get("como_escolhemos"))}</p></div>' if d.get("como_escolhemos") else "")
    corpo += "".join(f'<div class="bap-lx bap-lx-card bap-lx-rev-card">{_selo(p, t)}<h3 class="bap-lx-title">{_e(p["nome"])}</h3>'
                     f'<p class="bap-lx-verdict">{_e(p.get("veredito") or p.get("resumo"))}</p><p>{_nota(p)}</p>{_pc(p, t)}{_specs(p, t)}'
                     f'{_btn(link(p), t["botao"], "bap-lx-big")}</div>' for p in ps)
    return {"topo": topo, "alto": "1", "corpo": corpo + _aviso(t["aviso_amz"])}


def _barras(p: dict) -> str:
    cs = p.get("criterios") or []
    return ('<div class="bap-lx-bars">' + "".join(
        f'<div class="bap-lx-bar"><span>{_e(c["k"])}</span><i><b style="width:{max(0, min(100, float(c.get("nota") or 0) * 10)):.0f}%"></b></i>'
        f'<em>{float(c.get("nota") or 0):.1f}</em></div>' for c in cs) + "</div>") if cs else ""


def _ranking(lang, d, link):
    t, ps = _t(lang), d.get("produtos") or []
    ps = sorted(ps, key=lambda p: -float(p.get("nota") or 0))
    topo = _hero(lang, ps, link, t, d.get("imagem", "")) + (f'<div class="bap-lx bap-lx-rank-top"><p class="bap-lx-h">{_e(t["ranking"])}</p><ol class="bap-lx-ol">' +
            "".join(f'<li><a href="#product-{i + 1}"><span class="bap-lx-n">{i + 1}</span><span class="bap-lx-rn">{_e(p["nome"])}</span>'
                    f'<span class="bap-lx-score">{float(p.get("nota") or 0) * 2:.1f}</span></a></li>' for i, p in enumerate(ps)) +
            f'</ol>{_aviso(t["aviso_amz"])}</div>')
    corpo = "".join(f'<div class="bap-lx bap-lx-card bap-lx-rank-card" id="product-{i + 1}"><div class="bap-lx-rhead"><span class="bap-lx-big-n">{i + 1}</span>'
                    f'<div><h3 class="bap-lx-title">{_e(p["nome"])}</h3>{_selo(p, t)}</div><span class="bap-lx-score bap-lx-score-big">{float(p.get("nota") or 0) * 2:.1f}</span></div>{_pimg(p, link)}'
                    f'<p>{_e(p.get("resumo"))}</p>{_barras(p)}<p class="bap-lx-for"><b>{_e(t["ideal"])}:</b> {_e(p.get("ideal_para"))}</p>'
                    f'{_pc(p, t)}{_btn(link(p), t["botao"], "bap-lx-big")}</div>' for i, p in enumerate(ps))
    return {"topo": topo, "alto": "1", "corpo": corpo + _aviso(t["aviso_amz"])}


def _produto(lang, d, link):
    """Pagina de UM produto (busca 'Marca Modelo Erfahrungen'): o 1o produto e o foco; os demais sao alternativas."""
    t, ps = _t(lang), d.get("produtos") or []
    if not ps:
        return {"topo": "", "corpo": ""}
    p, alt = ps[0], ps[1:4]
    h = HERO.get(lang, HERO["en"])
    topo = _hero(lang, ps[:1], link, t, d.get("imagem", ""), ordenar=False)
    corpo = (f'<div class="bap-lx bap-lx-card bap-lx-rank-card"><p class="bap-lx-h">{_e(p["nome"])}</p>{_pimg(p, link)}'
             f'<p>{_e(p.get("resumo"))}</p>{_barras(p)}<p class="bap-lx-for"><b>{_e(t["ideal"])}:</b> {_e(p.get("ideal_para"))}</p>'
             f'{_pc(p, t)}{_specs(p, t)}<div class="bap-lx-verdict-box"><p class="bap-lx-kicker">{_e(t["veredito"])}</p><p>{_e(p.get("veredito"))}</p>'
             f'{_btn(link(p), h["btn"], "bap-lx-big")}</div></div>')
    if alt:
        corpo += (f'<div class="bap-lx"><p class="bap-lx-h">{_e(h["mais"])}</p><div class="bap-hr-row">' +
                  "".join(f'<div class="bap-hr-mini"><b>{_e(a["nome"])}</b><span>{_nota(a)}</span><span class="bap-lx-for">{_e(a.get("ideal_para"))}</span>'
                          f'<a class="bap-hr-go bap-hr-go2" href="{_e(link(a))}" {REL}>{_e(h["btn2"])}</a></div>' for a in alt) + '</div></div>')
    return {"topo": topo, "alto": "1", "corpo": corpo + _aviso(t["aviso_amz"])}


def _comparador(lang, d, link):
    t, ps = _t(lang), d.get("produtos") or []
    chaves: list[str] = []
    for p in ps:
        for x in p.get("dados") or []:
            if x["k"] not in chaves:
                chaves.append(x["k"])
    chaves = chaves[:8]

    def cel(p, k):
        v = next((x["v"] for x in p.get("dados") or [] if x["k"] == k), None)
        if v is None:
            return '<td class="bap-lx-x">✗</td>'
        if str(v).strip().lower() in ("ja", "yes", "sí", "si", "sim", "✓"):
            return '<td class="bap-lx-ok">✓</td>'
        return f"<td>{_e(v)}</td>"
    tab = (f'<div class="bap-lx bap-lx-cmp"><p class="bap-lx-h">{_e(t["tabela"])}</p><div class="bap-lx-scroll"><table><thead><tr><th></th>' +
           "".join(f'<th>{_e(p["nome"])}<br>{_selo(p, t)}</th>' for p in ps) + "</tr></thead><tbody>" +
           f'<tr><th>{_e(t["nota"])}</th>' + "".join(f"<td>{_nota(p)}</td>" for p in ps) + "</tr>" +
           "".join(f"<tr><th>{_e(k)}</th>" + "".join(cel(p, k) for p in ps) + "</tr>" for k in chaves) +
           f'<tr><th>{_e(t["ideal"])}</th>' + "".join(f"<td>{_e(p.get('ideal_para'))}</td>" for p in ps) + "</tr>" +
           "<tr><th></th>" + "".join(f"<td>{_btn(link(p), t['ver'], 'bap-lx-sm')}</td>" for p in ps) + "</tr>" +
           f'</tbody></table></div>{_aviso(t["aviso_amz"])}</div>')
    corpo = '<div class="bap-lx-mini">' + "".join(
        f'<div class="bap-lx bap-lx-card">{_selo(p, t)}<p class="bap-lx-name">{_e(p["nome"])}</p><p>{_e(p.get("resumo"))}</p>{_pc(p, t)}'
        f'{_btn(link(p), t["botao"])}</div>' for p in ps) + "</div>"
    return {"topo": _hero(lang, ps, link, t, d.get("imagem", "")) + tab, "alto": "1", "corpo": corpo + _aviso(t["aviso_amz"])}


# ---------------- digitais ----------------
def _review(lang, d, link):
    t = _t(lang)
    p = d.get("produto") or {}
    href = link(p)
    lista = lambda xs: "<ul>" + "".join(f"<li>{_e(x)}</li>" for x in xs or []) + "</ul>"  # noqa: E731
    foto = (f'<a class="bap-lx-pimg" href="{_e(href)}" {REL}><img src="{_e(d.get("imagem"))}" alt="{_e(p.get("nome"))}" loading="lazy" width="200" style="max-width:220px;height:auto;margin:0 0 12px"></a>' if d.get("imagem") else "")
    topo = (f'<div class="bap-lx bap-lx-dig">{foto}<div class="bap-lx-dhead"><div><p class="bap-lx-kicker">{_e(t["resumo"])}</p>'
            f'<h3 class="bap-lx-title">{_e(p.get("nome"))}</h3><p>{_e(p.get("oque_e"))}</p></div>'
            f'<div class="bap-lx-dscore"><b>{float(p.get("nota") or 0):.1f}</b><span>{_estrelas(p.get("nota"))}</span><small>{_e(t["nota"])}</small></div></div>'
            f'{_btn(href, t["botao_dig"], "bap-lx-big bap-lx-green")}{_aviso(t["aviso_dig"])}</div>')
    corpo = (f'<div class="bap-lx bap-lx-dig2"><div class="bap-lx-cols"><div><p class="bap-lx-h">{_e(t["recebe"])}</p>{lista(p.get("oque_recebe"))}</div>'
             f'<div><p class="bap-lx-h">{_e(t["paraquem"])}</p>{lista(p.get("para_quem"))}<p class="bap-lx-h">{_e(t["naopara"])}</p>{lista(p.get("nao_para_quem"))}</div></div>'
             f'{_pc(p, t)}' + (f'<p class="bap-lx-guar">🛡 <b>{_e(t["garantia"])}:</b> {_e(p.get("garantia"))}</p>' if p.get("garantia") else "") +
             f'<div class="bap-lx-verdict-box"><p class="bap-lx-kicker">{_e(t["veredito"])}</p><p>{_e(p.get("veredito"))}</p>{_btn(href, t["botao_dig"], "bap-lx-big bap-lx-green")}</div>'
             f'{_aviso(t["aviso_dig"])}</div>')
    return {"topo": topo, "corpo": corpo}


def _bridge(lang, d, link):
    t = _t(lang)
    p = d.get("produto") or {}
    href = link(p)
    topo = (f'<div class="bap-lx bap-lx-bridge"><p class="bap-lx-problem">{_e(p.get("problema"))}</p><h3 class="bap-lx-title">{_e(p.get("nome"))}</h3>'
            f'<p>{_e(p.get("oque_e"))}</p><ul class="bap-lx-checks">' + "".join(f"<li>{_e(x)}</li>" for x in (p.get("beneficios") or p.get("oque_recebe") or [])[:3]) +
            "</ul>" + (f'<p class="bap-lx-guar">🛡 {_e(p.get("garantia"))}</p>' if p.get("garantia") else "") +
            f'{_btn(href, t["botao_dig"], "bap-lx-big bap-lx-green")}{_aviso(t["aviso_dig"])}</div>')
    corpo = (f'<div class="bap-lx bap-lx-bridge bap-lx-bridge2"><p class="bap-lx-h">{_e(t["veredito"])}</p><p>{_e(p.get("veredito"))}</p>'
             f'{_btn(href, t["botao_dig"], "bap-lx-big bap-lx-green")}</div>')
    return {"topo": topo, "corpo": corpo}


def _destaque(lang, d, link):
    t = _t(lang)
    p = d.get("produto") or {}
    href = link(p)
    foto = (f'<a href="{_e(href)}" {REL}><img src="{_e(d.get("imagem"))}" alt="{_e(p.get("nome"))}" loading="lazy" width="160" style="max-width:160px;height:auto;border-radius:12px"></a>' if d.get("imagem") else "")
    itens = "".join(f"<li>{_e(x)}</li>" for x in (p.get("beneficios") or p.get("oque_recebe") or [])[:3])
    topo = (f'<div class="bap-lx bap-lx-dest"><div class="bap-lx-dest-img">{foto}</div><div><p class="bap-lx-kicker">{_e(t["resumo"])}</p>'
            f'<h3 class="bap-lx-title">{_e(p.get("nome"))}</h3><p>{_e(p.get("oque_e"))}</p><ul class="bap-lx-checks">{itens}</ul>'
            f'{_btn(href, t["botao_dig"], "bap-lx-big bap-lx-green")}{_aviso(t["aviso_dig"])}</div></div>')
    corpo = (f'<div class="bap-lx bap-lx-faixa2"><p class="bap-lx-kicker">{_e(t["veredito"])}</p><p>{_e(p.get("veredito"))}</p>'
             f'{_btn(href, t["botao_dig"], "bap-lx-green")}</div>')
    return {"topo": topo, "corpo": corpo}


def _caixa(lang, d, link):
    t = _t(lang)
    p = d.get("produto") or {}
    href = link(p)
    topo = (f'<div class="bap-lx bap-lx-caixa"><div class="bap-lx-caixa-h"><b>{_e(p.get("nome"))}</b>'
            f'<span class="bap-lx-nota">{float(p.get("nota") or 0):.1f}/10 {_estrelas(p.get("nota"))}</span></div>'
            f'{_pc(p, t)}{_btn(href, t["botao_dig"], "bap-lx-green")}{_aviso(t["aviso_dig"])}</div>')
    return {"topo": topo, "corpo": ""}


def _faixa(lang, d, link):
    t = _t(lang)
    p = d.get("produto") or {}
    href = link(p)
    g = f' · 🛡 {_e(p.get("garantia"))}' if p.get("garantia") else ""
    topo = (f'<div class="bap-lx bap-lx-faixa"><span><b>{_e(p.get("nome"))}</b>{g}</span>{_btn(href, t["botao_dig"], "bap-lx-green")}</div>')
    corpo = (f'<div class="bap-lx bap-lx-faixa2"><p class="bap-lx-kicker">{_e(t["veredito"])}</p><p>{_e(p.get("veredito"))}</p>'
             f'{_btn(href, t["botao_dig"], "bap-lx-green")}{_aviso(t["aviso_dig"])}</div>')
    return {"topo": topo, "corpo": corpo}


# ---------------- locais (aluguel de sites) ----------------
def _wa(txt: str, extra: str = "") -> str:  # o plugin troca #bap-wa pelo WhatsApp atual do inquilino
    return f'<a class="bap-lx-btn bap-lx-wa {extra}" href="#bap-wa" data-bap-lead="whatsapp">{_e(txt)}</a>'


def _tel(txt: str) -> str:
    return f'<a class="bap-lx-btn bap-lx-tel" href="#bap-tel" data-bap-lead="telefone">{_e(txt)}</a>'


def _form(tl: dict) -> str:
    return (f'<form class="bap-lead-form" data-bap-lead="form"><input type="text" name="nome" placeholder="{_e(tl["nome"])}" required>'
            f'<input type="tel" name="telefone" placeholder="{_e(tl["tel"])}" required><textarea name="mensagem" rows="3" placeholder="{_e(tl["msg"])}"></textarea>'
            f'<input type="text" name="site" class="bap-hp" tabindex="-1" autocomplete="off"><button type="submit" class="bap-lx-btn bap-lx-big">{_e(tl["enviar"])}</button>'
            f'<p class="bap-lead-ok" hidden>{_e(tl["ok"])}</p></form>')


def _servico(lang, d, link):
    tl = TL.get(lang, TL["pt"])
    cidade = d.get("cidade") or ""
    gar = "".join(f"<li>{_e(x)}</li>" for x in tl["garantias"])
    topo = (f'<div class="bap-lx bap-sv-hero"><div class="bap-sv-txt">'
            + (f'<p class="bap-sv-kicker">📍 {_e(tl["local"])} {_e(cidade)}</p>' if cidade else "")
            + f'<p class="bap-sv-title">{_e(d.get("chamada") or tl["orc"])}</p><ul class="bap-sv-check">{gar}</ul></div>'
            f'<div class="bap-sv-act">{_wa("💬 " + tl["whats"], "bap-sv-big")}{_tel("📞 " + tl["ligar"])}'
            f'<a class="bap-sv-link" href="#orcamento">{_e(tl["ou_form"])}</a></div></div>')
    corpo = ""
    sv = d.get("servicos") or []
    if sv:
        corpo += (f'<div class="bap-lx bap-sv-sec"><p class="bap-sv-h">{_e(tl["fazemos"])}</p><div class="bap-sv-grid">' +
                  "".join(f'<div class="bap-sv-card"><span class="bap-sv-ic">✓</span><p class="bap-sv-ct">{_e(s.get("titulo"))}</p><p>{_e(s.get("texto"))}</p></div>' for s in sv) +
                  "</div></div>")
    if d.get("passos"):
        corpo += (f'<div class="bap-lx bap-sv-sec bap-sv-alt"><p class="bap-sv-h">{_e(tl["passos"])}</p><ol class="bap-sv-steps">' +
                  "".join(f"<li><span>{i + 1}</span><p>{_e(x)}</p></li>" for i, x in enumerate(d["passos"][:3])) + "</ol></div>")
    if d.get("bairros"):
        corpo += (f'<div class="bap-lx bap-sv-sec"><p class="bap-sv-h">{_e(tl["bairros"])}</p><p class="bap-sv-chips">' +
                  "".join(f"<span>📍 {_e(b)}</span>" for b in d["bairros"]) + "</p></div>")
    corpo += (f'<div class="bap-lx bap-sv-final" id="orcamento"><div class="bap-sv-fl"><p class="bap-sv-title">{_e(tl["fale"])}</p>'
              f'<p>{_e(tl["fale_sub"])}</p><ul class="bap-sv-check">{gar}</ul>{_wa("💬 " + tl["whats"], "bap-sv-big")}</div>'
              f'<div class="bap-sv-fr"><p class="bap-sv-h">{_e(tl["orc"])}</p>{_form(tl)}</div></div>')
    return {"topo": topo, "corpo": corpo}


def _orcamento(lang, d, link):
    tl = TL.get(lang, TL["pt"])
    topo = (f'<div class="bap-lx bap-lx-local bap-lx-orc" id="orcamento"><div class="bap-lx-cols"><div><p class="bap-lx-h">{_e(d.get("chamada") or tl["orc"])}</p>'
            f'<ol class="bap-lx-steps">' + "".join(f"<li>{_e(x)}</li>" for x in (d.get("passos") or [])[:3]) + f'</ol>{_wa(tl["whats"])}</div>'
            f'<div>{_form(tl)}</div></div></div>')
    corpo = (f'<div class="bap-lx bap-lx-local"><p class="bap-lx-h">{_e(tl["orc"])}</p><div class="bap-lx-row">{_wa(tl["whats"])}{_tel(tl["ligar"])}'
             f'<a class="bap-lx-btn" href="#orcamento">{_e(tl["enviar"])}</a></div></div>')
    return {"topo": topo, "corpo": corpo}


def landing(lang: str, d: dict) -> str:
    """Pagina principal inteira (home do site de aluguel). d: titulo, subtitulo, garantias[], servicos[], passos[], bairros[], faq[], chamada_final."""
    tl = TL.get(lang, TL["pt"])
    gar = "".join(f"<li>{_e(x)}</li>" for x in (d.get("garantias") or [])[:4])
    sv = "".join(f'<div class="bap-lp-card"><h3>{_e(x.get("titulo"))}</h3><p>{_e(x.get("texto"))}</p>'
                 + (f'<a href="{_e(x.get("link"))}">{_e(d.get("saiba_mais") or "Saiba mais")} →</a>' if x.get("link") else "") + "</div>"
                 for x in d.get("servicos") or [])
    passos = "".join(f"<li>{_e(x)}</li>" for x in d.get("passos") or [])
    bairros = "".join(f"<span>{_e(b)}</span>" for b in d.get("bairros") or [])
    faq = "".join(f'<details><summary>{_e(q.get("pergunta"))}</summary><p>{_e(q.get("resposta"))}</p></details>' for q in d.get("faq") or [])
    return (f'<div class="bap-lx bap-landing">'
            f'<section class="bap-lp-hero"><div class="bap-lp-hero-txt"><p class="bap-lp-kicker">{_e(d.get("kicker"))}</p><h1>{_e(d.get("titulo"))}</h1>'
            f'<p class="bap-lp-sub">{_e(d.get("subtitulo"))}</p><div class="bap-lx-row">{_wa(tl["whats"], "bap-lp-big")}{_tel(tl["ligar"])}</div>'
            f'<ul class="bap-lp-gar">{gar}</ul></div>'
            f'<div class="bap-lp-hero-form" id="orcamento"><p class="bap-lx-h">{_e(tl["orc"])}</p><p class="bap-lx-mut">{_e(tl["resposta"])}</p>{_form(tl)}</div></section>'
            + (f'<section class="bap-lp-sec"><h2>{_e(tl["servicos"])}</h2><div class="bap-lp-grid">{sv}</div></section>' if sv else "")
            + (f'<section class="bap-lp-sec bap-lp-alt"><h2>{_e(tl["passos"])}</h2><ol class="bap-lx-steps bap-lp-steps">{passos}</ol></section>' if passos else "")
            + (f'<section class="bap-lp-sec"><h2>{_e(tl["bairros"])}</h2><p class="bap-lx-tags">{bairros}</p></section>' if bairros else "")
            + (f'<section class="bap-lp-sec bap-lp-alt"><h2>{_e(d.get("faq_titulo") or "Dúvidas frequentes")}</h2><div class="bap-lp-faq">{faq}</div></section>' if faq else "")
            + f'<section class="bap-lp-final"><h2>{_e(d.get("chamada_final"))}</h2><div class="bap-lx-row">{_wa(tl["whats"], "bap-lp-big")}{_tel(tl["ligar"])}'
              f'<a class="bap-lx-btn" href="#orcamento">{_e(tl["orc"])}</a></div></section></div>')


def ctas_meio(html_body: str, lang: str, tema: str, max_ctas: int = 3) -> str:
    """Caixas de contato no meio do artigo (a cada 2 secoes), para quem nao chega ao fim falar com a empresa."""
    tl = TL.get(lang, TL["pt"])
    frases = [f"Precisa de {tema} agora?", "Prefere falar com um profissional?", "Quer um orçamento sem compromisso?"]
    pos = [m.start() for m in re.finditer(r"<h2", html_body)]
    alvos = pos[2::2][:max_ctas]  # antes da 3a, 5a, 7a secao
    for i, p in enumerate(sorted(alvos, reverse=True)):
        caixa = (f'<div class="bap-lx bap-sv-banner"><span class="bap-sv-bi">💬</span><div class="bap-sv-bt"><p class="bap-sv-bh">{_e(frases[(len(alvos) - 1 - i) % len(frases)])}</p>'
                 f'<p class="bap-sv-bs">{_e(tl["resposta"])}</p></div><div class="bap-sv-ba">{_wa(tl["whats"])}<a class="bap-lx-btn bap-sv-ghost" href="#orcamento">{_e(tl["orc"])}</a></div></div>')
        html_body = html_body[:p] + caixa + html_body[p:]
    return html_body


RENDER: dict[str, Callable] = {"produto": _produto, "loja": _loja, "revista": _revista, "ranking": _ranking, "comparador": _comparador,
                               "review": _review, "bridge": _bridge, "destaque": _destaque, "caixa": _caixa, "faixa": _faixa, "servico": _servico, "orcamento": _orcamento}


def escolher(familia: str, keyword: str, preferido: str | None = None) -> str:
    """Modelo a usar: o pedido no artigo/ajuste, ou automatico pela palavra-chave."""
    if preferido and preferido in MODELOS and MODELOS[preferido]["familia"] == familia:
        return preferido
    k = f" {keyword.lower()} "
    if familia == "fisico":
        if re.search(r"\bvs\.?\b|versus| oder | o | or ", k):
            return "comparador"
        if any(x in k for x in (" test", "testsieger", " top ", "ranking", " mejores ", " best ")):
            return "ranking"
        if any(x in k for x in ("beste ", "empfehlung", "mejor ", "recomend", "melhor ")):
            return "revista"
        return "loja"
    if familia == "digital":
        if not any(x in k for x in ("review", "erfahrung", "test", "opinion", "opiniones", "funciona", "seriös", "legit", "scam", "avis")):
            return ("bridge", "destaque", "caixa", "faixa")[sum(map(ord, k)) % 4]
        return "review" if any(x in k for x in ("review", "erfahrung", "test", "opinion", "opiniones", "funciona", "seriös", "legit", "scam")) else "bridge"
    return "servico"


def render(modelo: str, lang: str, dados: dict, link: Callable[[dict], str]) -> dict[str, str]:
    return RENDER[modelo](lang, dados, link)


def inserir(html_body: str, partes: dict[str, str]) -> str:
    """Topo depois da introducao (antes do 1o H2); corpo antes do FAQ/fontes, ou no fim."""
    h2 = [m.start() for m in re.finditer(r"<h2", html_body)]
    pos_topo = h2[0] if h2 else 0
    if partes.get("alto"):  # guia de compra: produtos logo depois do primeiro paragrafo da introducao
        for m in re.finditer(r"</p>", html_body):
            ate = html_body[:m.end()]
            if ate.count("<div") == ate.count("</div>") and m.end() <= pos_topo:
                pos_topo = m.end()
                break
    m = re.search(r'<(?:h2|div)[^>]*>\s*(?:Häufige Fragen|FAQ|Preguntas frecuentes|Perguntas frequentes|Frequently Asked|Quellen|Fuentes|Fontes|Sources)', html_body)
    pos_corpo = m.start() if m and m.start() >= pos_topo else len(html_body)
    return html_body[:pos_topo] + partes.get("topo", "") + html_body[pos_topo:pos_corpo] + partes.get("corpo", "") + html_body[pos_corpo:]


TH = {  # textos fixos das homes de infoproduto e marketplace
    "pt": dict(destaque="Em destaque", recentes="Guias e artigos recentes", temas="Temas", como="Como trabalhamos", ler="Ler o artigo",
               guias="Guias de compra", ver="Ver os melhores", escolher="Como escolhemos", aviso="Podemos receber comissão quando você compra pelos nossos links, sem custo extra para você."),
    "de": dict(destaque="Im Fokus", recentes="Neueste Ratgeber", temas="Themen", como="So arbeiten wir", ler="Artikel lesen",
               guias="Kaufberatung", ver="Zu den Testsiegern", escolher="So wählen wir aus", aviso="Wir erhalten ggf. eine Provision, wenn Sie über unsere Links kaufen – ohne Mehrkosten für Sie."),
    "en": dict(destaque="Featured", recentes="Latest guides", temas="Topics", como="How we work", ler="Read the article",
               guias="Buying guides", ver="See the best picks", escolher="How we choose", aviso="We may earn a commission when you buy through our links, at no extra cost to you."),
    "es": dict(destaque="Destacado", recentes="Guías recientes", temas="Temas", como="Cómo trabajamos", ler="Leer el artículo",
               guias="Guías de compra", ver="Ver los mejores", escolher="Cómo elegimos", aviso="Podemos recibir una comisión si compras a través de nuestros enlaces, sin costo extra para ti."),
    "fr": dict(destaque="À la une", recentes="Derniers guides", temas="Thèmes", como="Notre méthode", ler="Lire l'article",
               guias="Guides d'achat", ver="Voir les meilleurs", escolher="Comment nous choisissons", aviso="Nous pouvons percevoir une commission si vous achetez via nos liens, sans frais supplémentaires."),
}


def _card(p: dict, cls: str, botao: str) -> str:
    img = f'<img src="{_e(p.get("img"))}" alt="{_e(p.get("titulo"))}" loading="lazy">' if p.get("img") else '<div class="bap-hm-noimg"></div>'
    tag = f'<span class="bap-hm-tag">{_e(p.get("categoria"))}</span>' if p.get("categoria") else ""
    return (f'<a class="{cls}" href="{_e(p.get("link"))}"><div class="bap-hm-img">{img}{tag}</div><div class="bap-hm-ct">'
            f'<h3>{_e(p.get("titulo"))}</h3><p>{_e(p.get("resumo"))}</p><span class="bap-hm-go">{_e(botao)} →</span></div></a>')


def _linha(p: dict, botao: str) -> str:
    img = f'<img src="{_e(p.get("img"))}" alt="{_e(p.get("titulo"))}" loading="lazy">' if p.get("img") else ""
    tag = f'<span class="bap-hm-tag2">{_e(p.get("categoria"))}</span>' if p.get("categoria") else ""
    return (f'<a class="bap-hm-linha" href="{_e(p.get("link"))}"><div class="bap-hm-limg">{img}</div><div class="bap-hm-lct">{tag}'
            f'<h3>{_e(p.get("titulo"))}</h3><p>{_e(p.get("resumo"))}</p><span class="bap-hm-go">{_e(botao)} →</span></div></a>')


def _home_var(modelo: str, th: dict, d: dict, posts: list, temas: str, selos: str, sec_passos: str) -> str:
    cab = (f'<p class="bap-hm-kicker">{_e(d.get("kicker"))}</p><h1>{_e(d.get("titulo"))}</h1><p class="bap-hm-sub">{_e(d.get("subtitulo"))}</p>')
    aviso = f'<p class="bap-hm-aviso">{_e(th["aviso"])}</p>'
    selos_h = f"<ul class=bap-hm-selos>{selos}</ul>" if selos else ""
    if modelo == "jornal":
        lead = posts[0] if posts else None
        lista = "".join(f'<li><a href="{_e(p.get("link"))}">{_e(p.get("titulo"))}</a></li>' for p in posts[1:9])
        resto = "".join(_card(p, "bap-hm-card", th["ler"]) for p in posts[9:15])
        return (f'<div class="bap-lx bap-landing bap-hm bap-hm-jornal"><section class="bap-hm-hero">{cab}{selos_h}</section>'
                + (f'<section class="bap-hm-sec"><div class="bap-hm-jn"><div>{_card(lead, "bap-hm-card bap-hm-big", th["ler"])}</div>'
                   f'<aside><h2>{_e(th["recentes"])}</h2><ol class="bap-hm-ult">{lista}</ol></aside></div></section>' if lead else "")
                + (f'<section class="bap-hm-sec"><div class="bap-hm-grid">{resto}</div></section>' if resto else "")
                + (f'<section class="bap-hm-sec"><h2>{_e(th["temas"])}</h2><div class="bap-hm-chips bap-hm-chips2">{temas}</div></section>' if temas else "")
                + aviso + "</div>")
    if modelo == "mosaico":
        tl = [x for x in re.findall(r'<a href="([^"]*)">([^<]*)</a>', temas)][:6]
        blocos = "".join(f'<a class="bap-hm-bloco bap-hm-b{i % 4}" href="{u}"><span>{n}</span></a>' for i, (u, n) in enumerate(tl))
        cards = "".join(_card(p, "bap-hm-card", th["ler"]) for p in posts[:12])
        return (f'<div class="bap-lx bap-landing bap-hm bap-hm-mosaico"><section class="bap-hm-hero">{cab}{selos_h}</section>'
                + (f'<section class="bap-hm-sec"><h2>{_e(th["temas"])}</h2><div class="bap-hm-blocos">{blocos}</div></section>' if blocos else "")
                + f'<section class="bap-hm-sec"><h2>{_e(th["recentes"])}</h2><div class="bap-hm-grid">{cards}</div></section>' + sec_passos + aviso + "</div>")
    linhas = "".join(_linha(p, th["ler"]) for p in posts[:12])
    return (f'<div class="bap-lx bap-landing bap-hm bap-hm-classico"><section class="bap-hm-hero">{cab}</section>'
            f'<section class="bap-hm-sec"><h2>{_e(th["recentes"])}</h2><div class="bap-hm-linhas">{linhas}</div></section>'
            + (f'<section class="bap-hm-sec"><h2>{_e(th["temas"])}</h2><div class="bap-hm-chips bap-hm-chips2">{temas}</div></section>' if temas else "")
            + aviso + "</div>")


def home(modelo: str, lang: str, d: dict) -> str:
    """Home de infoproduto ('portal') ou de marketplace ('vitrine').
    d: kicker, titulo, subtitulo, selos[], posts[{titulo,resumo,link,img,categoria}], temas[{nome,link}], passos[]"""
    th = TH.get(lang, TH["en"])
    posts = d.get("posts") or []
    temas = "".join(f'<a href="{_e(t.get("link"))}">{_e(t.get("nome"))}</a>' for t in (d.get("temas") or [])[:12])
    selos = "".join(f"<li>{_e(x)}</li>" for x in (d.get("selos") or [])[:4])
    passos = "".join(f"<li><span>{i}</span><p>{_e(x)}</p></li>" for i, x in enumerate((d.get("passos") or [])[:3], 1))
    sec_passos = (f'<section class="bap-hm-sec"><h2>{_e(th["escolher"])}</h2><ol class="bap-hm-passos">{passos}</ol></section>' if passos else "")
    if modelo in ("jornal", "mosaico", "classico"):
        return _home_var(modelo, th, d, posts, temas, selos, sec_passos)
    if modelo == "vitrine":
        cards = "".join(_card(p, "bap-hm-card bap-hm-shop", th["ver"]) for p in posts[:12])
        return (f'<div class="bap-lx bap-landing bap-hm bap-hm-vitrine">'
                f'<section class="bap-hm-hero"><p class="bap-hm-kicker">{_e(d.get("kicker"))}</p><h1>{_e(d.get("titulo"))}</h1>'
                f'<p class="bap-hm-sub">{_e(d.get("subtitulo"))}</p>{f"<div class=bap-hm-chips>{temas}</div>" if temas else ""}'
                f'{f"<ul class=bap-hm-selos>{selos}</ul>" if selos else ""}</section>'
                f'<section class="bap-hm-sec"><h2>{_e(th["guias"])}</h2><div class="bap-hm-grid">{cards}</div></section>'
                + sec_passos
                + f'<p class="bap-hm-aviso">{_e(th["aviso"])}</p></div>')
    dest = posts[0] if posts else None
    lado = "".join(_card(p, "bap-hm-card bap-hm-mini", th["ler"]) for p in posts[1:3])
    resto = "".join(_card(p, "bap-hm-card", th["ler"]) for p in posts[3:12])
    return (f'<div class="bap-lx bap-landing bap-hm bap-hm-portal">'
            f'<section class="bap-hm-hero"><p class="bap-hm-kicker">{_e(d.get("kicker"))}</p><h1>{_e(d.get("titulo"))}</h1>'
            f'<p class="bap-hm-sub">{_e(d.get("subtitulo"))}</p>{f"<ul class=bap-hm-selos>{selos}</ul>" if selos else ""}</section>'
            + (f'<section class="bap-hm-sec"><h2>{_e(th["destaque"])}</h2><div class="bap-hm-dest">{_card(dest, "bap-hm-card bap-hm-big", th["ler"])}'
               f'<div class="bap-hm-lado">{lado}</div></div></section>' if dest else "")
            + (f'<section class="bap-hm-sec"><h2>{_e(th["recentes"])}</h2><div class="bap-hm-grid">{resto}</div></section>' if resto else "")
            + (f'<section class="bap-hm-sec"><h2>{_e(th["temas"])}</h2><div class="bap-hm-chips bap-hm-chips2">{temas}</div></section>' if temas else "")
            + sec_passos.replace('class="bap-hm-sec"', 'class="bap-hm-sec bap-hm-alt"').replace(_e(th["escolher"]), _e(th["como"]))
            + f'<p class="bap-hm-aviso">{_e(th["aviso"])}</p></div>')


HOME_CSS = """.bap-hm{font-family:inherit}.bap-hm h2{font-size:clamp(18px,2.2vw,22px)!important;font-weight:800!important;margin:0 0 12px!important}
.bap-hm-hero{border-radius:14px;padding:clamp(18px,3vw,30px) clamp(18px,3.4vw,34px);margin:0 0 6px}.bap-hm-kicker{display:inline-block;border-radius:99px;padding:4px 12px;font-weight:700;font-size:.85em;margin:0 0 8px!important}
.bap-hm h1{font-size:clamp(23px,3vw,32px)!important;line-height:1.18!important;font-weight:800!important;margin:.1em 0 .25em!important}.bap-hm-sub{font-size:1em;max-width:720px;margin:0!important}
.bap-hm-selos{list-style:none;padding:0!important;margin:14px 0 0!important;display:flex;flex-wrap:wrap;gap:8px 18px}.bap-hm-selos li::before{content:"✓ ";font-weight:900}
.bap-hm-sec{padding:clamp(14px,2.4vw,24px) 0}.bap-hm-alt{background:#f6f7f9;border-radius:18px;padding:clamp(20px,4vw,36px)}
.bap-hm-grid{display:grid;gap:14px;grid-template-columns:repeat(auto-fill,minmax(230px,1fr))}
.bap-hm-card{display:flex;flex-direction:column;background:#fff;border:1px solid #e5e7eb;border-radius:14px;overflow:hidden;text-decoration:none!important;color:inherit!important;transition:transform .15s,box-shadow .15s}
.bap-hm-card:hover{transform:translateY(-3px);box-shadow:0 12px 26px rgba(0,0,0,.1)}.bap-hm-img{position:relative;aspect-ratio:16/9;background:#eef2f7;overflow:hidden}
.bap-hm-img img{width:100%;height:100%;object-fit:cover;display:block}.bap-hm-noimg{width:100%;height:100%}
.bap-hm-tag{position:absolute;left:10px;top:10px;background:rgba(17,24,39,.85);color:#fff;font-size:.72em;font-weight:700;border-radius:6px;padding:3px 8px;text-transform:uppercase;letter-spacing:.03em}
.bap-hm-ct{padding:14px 16px 16px;display:flex;flex-direction:column;gap:6px;flex:1}.bap-hm-ct h3{font-size:1.08em!important;line-height:1.3!important;margin:0!important;font-weight:800!important}
.bap-hm-ct p{margin:0!important;color:#4b5563;font-size:.93em;display:-webkit-box;-webkit-line-clamp:3;-webkit-box-orient:vertical;overflow:hidden}.bap-hm-go{margin-top:auto;font-weight:800;font-size:.92em}
.bap-hm-dest{display:grid;gap:18px;grid-template-columns:minmax(0,1.6fr) minmax(0,1fr)}.bap-hm-big h3{font-size:1.45em!important}.bap-hm-lado{display:grid;gap:18px}
.bap-hm-big .bap-hm-img{flex:1 1 auto;aspect-ratio:auto;min-height:190px}.bap-hm-big .bap-hm-img img{position:absolute;inset:0}.bap-hm-mini .bap-hm-img{aspect-ratio:21/9}.bap-hm-chips{display:flex;flex-wrap:wrap;gap:8px;margin-top:14px}.bap-hm-chips a{border-radius:99px;padding:7px 14px;font-weight:700;font-size:.9em;text-decoration:none!important}
.bap-hm-passos{list-style:none;padding:0!important;margin:0!important;display:grid;gap:14px;grid-template-columns:repeat(auto-fit,minmax(200px,1fr))}
.bap-hm-passos li{display:flex;gap:12px;align-items:flex-start;background:#fff;border-radius:14px;padding:16px;border:1px solid #e5e7eb}.bap-hm-passos span{flex:none;width:34px;height:34px;border-radius:50%;display:grid;place-items:center;font-weight:900}
.bap-hm-passos p{margin:4px 0 0!important}.bap-hm-aviso{font-size:.82em;color:#6b7280;text-align:center;margin:10px 0 30px!important}
.bap-hm-portal .bap-hm-hero{background:linear-gradient(135deg,#0f3d2e,#14532d 55%,#166534);color:#fff}.bap-hm-portal .bap-hm-kicker{background:rgba(255,255,255,.15)}
.bap-hm-portal .bap-hm-sub{color:#dcfce7}.bap-hm-portal .bap-hm-go{color:#15803d}.bap-hm-portal .bap-hm-selos li::before{color:#86efac}
.bap-hm-portal .bap-hm-chips2 a{background:#ecfdf5;color:#065f46!important;border:1px solid #a7f3d0}.bap-hm-portal .bap-hm-passos span{background:#16a34a;color:#fff}
.bap-hm-vitrine .bap-hm-hero{background:linear-gradient(135deg,#131921,#232f3e);color:#fff}.bap-hm-vitrine .bap-hm-kicker{background:#febd69;color:#131921}
.bap-hm-vitrine .bap-hm-sub{color:#e5e7eb}.bap-hm-vitrine .bap-hm-chips a{background:#fff;color:#131921!important}.bap-hm-vitrine .bap-hm-selos li::before{color:#febd69}
.bap-hm-vitrine .bap-hm-shop .bap-hm-go{display:block;text-align:center;background:#ffd814;border:1px solid #fcd200;border-radius:99px;padding:9px;color:#0f1111}
.bap-hm-vitrine .bap-hm-tag{background:#c45500}.bap-hm-vitrine .bap-hm-passos span{background:#febd69;color:#131921}
.bap-hm-portal .bap-hm-hero,.bap-hm-vitrine .bap-hm-hero{background:none!important;color:inherit!important;padding:0!important;margin:0 0 8px!important;border-radius:0!important}
.bap-hm-portal .bap-hm-hero .bap-hm-kicker,.bap-hm-portal .bap-hm-hero .bap-hm-sub,.bap-hm-portal .bap-hm-hero .bap-hm-selos,.bap-hm-vitrine .bap-hm-hero .bap-hm-kicker,.bap-hm-vitrine .bap-hm-hero .bap-hm-sub,.bap-hm-vitrine .bap-hm-hero .bap-hm-selos{display:none!important}
.bap-hm-portal .bap-hm-hero h1,.bap-hm-vitrine .bap-hm-hero h1{font-size:clamp(20px,2.4vw,26px)!important;margin:0!important}
.bap-hm-portal .bap-hm-hero,.bap-hm-vitrine .bap-hm-hero{position:absolute!important;width:1px!important;height:1px!important;overflow:hidden!important;clip:rect(0,0,0,0)!important;margin:0!important;padding:0!important;border:0!important}
.bap-hm-portal,.bap-hm-vitrine{margin-top:0!important;padding-top:0!important}.bap-hm-portal>.bap-hm-sec:first-of-type,.bap-hm-vitrine>.bap-hm-sec:first-of-type{margin-top:0!important;padding-top:0!important}
@media(max-width:760px){.bap-hm-dest{grid-template-columns:1fr}.bap-hm-hero{padding:24px 18px;border-radius:14px}.bap-hm h1{font-size:28px!important}.bap-hm-grid{grid-template-columns:1fr}}"""


CSS = """
.bap-lx{all:revert;box-sizing:border-box;font-family:inherit;border:1px solid #e3e6e6;border-radius:12px;background:#fff;padding:18px 20px;margin:26px 0;color:#0f1111;line-height:1.5}
.bap-lx *{box-sizing:border-box}.bap-lx p{margin:.4em 0}.bap-lx ul,.bap-lx ol{margin:.3em 0;padding-left:20px}
.bap-lx-h{font-weight:800;font-size:1.12em;margin:0 0 10px!important}.bap-lx-mut{color:#565959;font-size:.9em}
.bap-lx-grid{display:grid;gap:12px;grid-template-columns:repeat(auto-fit,minmax(190px,1fr))}
.bap-lx-pick{background:#fff;border:1px solid #e3e6e6;border-radius:10px;padding:14px;display:flex;flex-direction:column;gap:4px}
.bap-lx-loja-top{background:#f7fafa;border-color:#d5d9d9}
.bap-lx-name{font-weight:700;margin:0}.bap-lx-for{font-size:.93em;color:#333}
.bap-lx-stars{color:#de7921;letter-spacing:1px}
.bap-lx-badge{display:inline-block;align-self:flex-start;font-size:.72em;font-weight:700;padding:3px 9px;border-radius:4px;background:#232f3e;color:#fff;text-transform:uppercase;letter-spacing:.03em}
.bap-lx-b-melhor{background:#c45500}.bap-lx-b-custo{background:#067d62}.bap-lx-b-premium{background:#232f3e}
.bap-lx-btn{display:inline-block;text-align:center;background:#ffd814;border:1px solid #fcd200;color:#0f1111!important;text-decoration:none!important;font-weight:700;border-radius:999px;padding:10px 18px;margin-top:auto;font-size:.95em;box-shadow:0 2px 5px rgba(0,0,0,.08);cursor:pointer}
.bap-lx-btn:hover{filter:brightness(.96)}.bap-lx-big{display:block;max-width:380px;margin:14px 0 0;padding:13px 18px;font-size:1.02em}.bap-lx-sm{padding:6px 12px;font-size:.85em}
.bap-lx-green{background:#16a34a;border-color:#15803d;color:#fff!important}
.bap-lx-scroll{overflow-x:auto;-webkit-overflow-scrolling:touch}
.bap-lx table{width:100%;border-collapse:collapse;font-size:.93em;margin:0}
.bap-lx th,.bap-lx td{border-bottom:1px solid #e3e6e6;padding:9px 8px;text-align:left;vertical-align:middle}
.bap-lx thead th{background:#f0f2f2}
.bap-lx-title{margin:6px 0 4px!important;font-size:1.25em!important;line-height:1.25!important}
.bap-lx-pc{display:grid;gap:10px;grid-template-columns:1fr 1fr;margin:10px 0}
.bap-lx-pro{color:#067d62;font-weight:700}.bap-lx-con{color:#b12704;font-weight:700}
.bap-lx-specs{margin-top:8px!important}.bap-lx-specs caption{text-align:left;font-weight:700;padding:6px 0}.bap-lx-specs th{width:42%;background:#f7fafa;font-weight:600}
.bap-lx-disc{font-size:.78em!important;color:#565959}.bap-lx-how{font-size:.95em;color:#333}
.bap-lx-rev{border:0;border-top:4px solid #111;border-radius:0;background:#faf8f3;padding:22px}
.bap-lx-kicker{font-size:.78em;font-weight:800;letter-spacing:.06em;text-transform:uppercase;color:#b45309;margin:0!important}
.bap-lx-kicker2{font-weight:800;margin:14px 0 4px!important}
.bap-lx-verdict{font-size:1.05em;font-style:italic}.bap-lx-also{border-top:1px solid #e7e2d6;margin-top:14px;padding-top:6px}
.bap-lx-also a{color:#b45309;font-weight:700}
.bap-lx-rank-top{background:#0f172a;color:#f8fafc;border:0}.bap-lx-rank-top .bap-lx-disc{color:#94a3b8}
.bap-lx-ol{list-style:none;padding:0!important}.bap-lx-ol a{display:flex;align-items:center;gap:12px;color:#f8fafc!important;text-decoration:none!important;padding:8px 0;border-bottom:1px solid #1e293b}
.bap-lx-n{width:28px;height:28px;border-radius:50%;background:#f59e0b;color:#0f172a;font-weight:800;display:grid;place-items:center;flex:none}
.bap-lx-rn{flex:1}.bap-lx-score{font-weight:800;background:#22c55e;color:#04210f;border-radius:6px;padding:2px 8px}
.bap-lx-rhead{display:flex;align-items:center;gap:12px}.bap-lx-big-n{font-size:2.4em;font-weight:900;color:#cbd5e1;line-height:1}
.bap-lx-rhead>div{flex:1}.bap-lx-score-big{font-size:1.3em;padding:6px 10px}
.bap-lx-bars{display:grid;gap:6px;margin:10px 0}.bap-lx-bar{display:grid;grid-template-columns:minmax(90px,30%) 1fr 34px;align-items:center;gap:8px;font-size:.9em}
.bap-lx-bar i{height:8px;background:#e5e7eb;border-radius:9px;overflow:hidden}.bap-lx-bar b{display:block;height:100%;background:#22c55e}.bap-lx-bar em{font-style:normal;font-weight:700;text-align:right}
.bap-lx-cmp th{background:#f8fafc;white-space:nowrap}.bap-lx-cmp thead th{vertical-align:bottom}
.bap-lx-ok{color:#16a34a;font-weight:800;font-size:1.1em}.bap-lx-x{color:#dc2626;font-weight:800}
.bap-lx-mini{display:grid;gap:12px;grid-template-columns:repeat(auto-fit,minmax(230px,1fr))}.bap-lx-mini .bap-lx{margin:0}
.bap-lx-dig{background:linear-gradient(135deg,#f0fdf4,#fff);border-color:#bbf7d0}
.bap-lx-dhead{display:flex;gap:16px;align-items:flex-start}.bap-lx-dhead>div:first-child{flex:1}
.bap-lx-dscore{text-align:center;background:#16a34a;color:#fff;border-radius:12px;padding:10px 14px;min-width:96px}
.bap-lx-dscore b{font-size:2em;display:block;line-height:1}.bap-lx-dscore span{color:#fde68a;display:block}.bap-lx-dscore small{font-size:.7em;opacity:.9}
.bap-lx-cols{display:grid;gap:16px;grid-template-columns:1fr 1fr}
.bap-lx-guar{background:#fefce8;border:1px dashed #eab308;border-radius:8px;padding:10px 12px}
.bap-lx-verdict-box{background:#f8fafc;border-radius:10px;padding:14px;margin-top:12px}
.bap-lx-bridge{border:2px solid #16a34a;background:#fff}.bap-lx-problem{font-weight:700;color:#b91c1c}
.bap-lx-checks{list-style:none;padding:0!important}.bap-lx-checks li{padding-left:28px;position:relative;margin:6px 0}
.bap-lx-checks li::before{content:"✓";position:absolute;left:0;top:-1px;width:20px;height:20px;border-radius:50%;background:#16a34a;color:#fff;font-size:.8em;display:grid;place-items:center}
.bap-lx-local{background:#0b3b5c;color:#fff;border:0}.bap-lx-local .bap-lx-mut{color:#cfe3f1}
.bap-lx-row{display:flex;flex-wrap:wrap;gap:10px;margin-top:10px}
.bap-lx-wa{background:#25d366;border-color:#1ebe5b;color:#fff!important}.bap-lx-tel{background:#fff;border-color:#fff}
.bap-lx-steps{counter-reset:s;list-style:none;padding:0!important}.bap-lx-steps li{counter-increment:s;padding-left:38px;position:relative;margin:10px 0}
.bap-lx-steps li::before{content:counter(s);position:absolute;left:0;top:-2px;width:28px;height:28px;border-radius:50%;background:#f59e0b;color:#111;font-weight:800;display:grid;place-items:center}
.bap-lx-tags span{display:inline-block;background:#eef2f7;border-radius:99px;padding:4px 12px;margin:3px;font-size:.9em}
.bap-lead-form{display:grid;gap:8px}.bap-lead-form input,.bap-lead-form textarea{width:100%;font:inherit;font-size:16px;padding:12px;border:1px solid #cbd5e1;border-radius:8px;color:#111;background:#fff}
.bap-hp{position:absolute!important;left:-9999px!important}.bap-lead-ok{background:#dcfce7;color:#14532d;border-radius:8px;padding:10px}
.bap-lx-orc .bap-lx-cols{align-items:start}
.bap-lx-cta-meio{padding:16px 18px}
.bap-sv-hero{display:grid;grid-template-columns:minmax(0,1.4fr) minmax(0,1fr);gap:22px;align-items:center;background:linear-gradient(135deg,#0b3b5c 0%,#0f5e8c 60%,#1277b0 100%);color:#fff;border:0;border-radius:18px;padding:clamp(20px,3.5vw,34px);box-shadow:0 14px 34px rgba(11,59,92,.28)}
.bap-sv-kicker{display:inline-block;background:rgba(255,255,255,.15);border-radius:99px;padding:4px 12px;font-weight:700;font-size:.85em;margin:0 0 8px!important}
.bap-sv-title{font-size:clamp(21px,2.6vw,28px);font-weight:800;line-height:1.2;margin:0 0 10px!important}
.bap-sv-check{list-style:none;padding:0!important;margin:6px 0 0!important;display:grid;gap:5px}
.bap-sv-check li{padding-left:26px;position:relative}.bap-sv-check li::before{content:"✓";position:absolute;left:0;top:0;width:19px;height:19px;border-radius:50%;background:#22c55e;color:#fff;font-size:.75em;font-weight:900;display:grid;place-items:center}
.bap-sv-act{display:flex;flex-direction:column;gap:10px}
.bap-sv-act .bap-lx-btn{margin:0;width:100%}.bap-sv-big{font-size:1.08em!important;padding:15px 18px!important;box-shadow:0 8px 20px rgba(37,211,102,.35)!important}
.bap-sv-link{color:#cfe8fb!important;text-align:center;font-size:.9em}
.bap-sv-sec{border:0;padding:clamp(18px,3vw,28px);background:#fff}.bap-sv-alt{background:#f1f6fb;border-radius:18px}
.bap-sv-h{font-size:clamp(20px,2.4vw,26px);font-weight:800;margin:0 0 14px!important;color:#0b3b5c}
.bap-sv-grid{display:grid;gap:14px;grid-template-columns:repeat(auto-fit,minmax(210px,1fr))}
.bap-sv-card{position:relative;background:#fff;border:1px solid #dbe7f1;border-radius:14px;padding:18px 16px 14px 56px;box-shadow:0 2px 8px rgba(15,94,140,.06);transition:transform .15s,box-shadow .15s}
.bap-sv-card:hover{transform:translateY(-2px);box-shadow:0 10px 22px rgba(15,94,140,.14)}
.bap-sv-ic{position:absolute;left:16px;top:18px;width:28px;height:28px;border-radius:9px;background:#e0f2fe;color:#0f5e8c;font-weight:900;display:grid;place-items:center}
.bap-sv-ct{font-weight:800;margin:0 0 4px!important;color:#0b3b5c}
.bap-sv-steps{list-style:none;padding:0!important;margin:0!important;display:grid;gap:14px;grid-template-columns:repeat(auto-fit,minmax(180px,1fr))}
.bap-sv-steps li{background:#fff;border-radius:14px;padding:16px;display:flex;gap:12px;align-items:flex-start;box-shadow:0 2px 8px rgba(15,94,140,.06)}
.bap-sv-steps li span{flex:none;width:34px;height:34px;border-radius:50%;background:#f59e0b;color:#111;font-weight:900;display:grid;place-items:center}
.bap-sv-steps li p{margin:4px 0 0!important}
.bap-sv-chips span{display:inline-block;background:#eef5fb;border:1px solid #dbe7f1;border-radius:99px;padding:5px 12px;margin:4px;font-size:.9em}
.bap-sv-final{display:grid;grid-template-columns:minmax(0,1fr) minmax(0,1fr);gap:0;padding:0;border:0;border-radius:18px;overflow:hidden;box-shadow:0 14px 34px rgba(11,59,92,.22)}
.bap-sv-fl{background:linear-gradient(135deg,#0b3b5c,#0f5e8c);color:#fff;padding:clamp(20px,3vw,30px)}.bap-sv-fl .bap-lx-btn{margin-top:16px}
.bap-sv-fr{background:#fff;padding:clamp(20px,3vw,30px)}
.bap-sv-banner{display:flex;align-items:center;gap:16px;flex-wrap:wrap;background:#fff8e1;border:1px solid #fde68a;border-left:6px solid #f59e0b;border-radius:14px;padding:16px 18px}
.bap-sv-bi{flex:none;width:46px;height:46px;border-radius:50%;background:#25d366;display:grid;place-items:center;font-size:1.3em}
.bap-sv-bt{flex:1;min-width:180px}.bap-sv-bh{font-weight:800;font-size:1.08em;margin:0!important;color:#7c2d12}.bap-sv-bs{margin:2px 0 0!important;color:#78350f;font-size:.92em}
.bap-sv-ba{display:flex;gap:8px;flex-wrap:wrap}.bap-sv-ba .bap-lx-btn{margin:0}
.bap-sv-ghost{background:#fff;border-color:#f59e0b}
@media(max-width:700px){.bap-sv-hero,.bap-sv-final{grid-template-columns:1fr}.bap-sv-ba{width:100%}.bap-sv-ba .bap-lx-btn{flex:1}}.bap-lx-cta-meio .bap-lx-h{margin:0 0 4px!important}
.bap-landing{padding:0;border:0;border-radius:0;background:transparent;margin:0}
.bap-landing h1{font-size:clamp(30px,5vw,48px)!important;line-height:1.08!important;margin:.2em 0 .3em!important;color:#fff!important}
.bap-landing h2{font-size:clamp(24px,3.4vw,34px)!important;line-height:1.15!important;margin:0 0 18px!important}
.bap-lp-hero{display:grid;grid-template-columns:minmax(0,1.25fr) minmax(0,1fr);gap:28px;align-items:center;background:linear-gradient(135deg,#0b3b5c,#0f5e8c);color:#fff;border-radius:18px;padding:clamp(22px,4vw,48px)}
.bap-lp-kicker{display:inline-block;background:rgba(255,255,255,.14);border-radius:99px;padding:4px 12px;font-weight:700;font-size:.85em;margin:0}
.bap-lp-sub{font-size:1.15em;color:#dbeafe}
.bap-lp-big{font-size:1.08em;padding:14px 24px}
.bap-lp-gar{list-style:none;padding:0!important;margin:16px 0 0!important;display:grid;gap:6px}
.bap-lp-gar li{padding-left:26px;position:relative}.bap-lp-gar li::before{content:"✓";position:absolute;left:0;color:#4ade80;font-weight:900}
.bap-lp-hero-form{background:#fff;color:#111;border-radius:14px;padding:20px;box-shadow:0 18px 40px rgba(0,0,0,.25)}
.bap-lp-hero-form .bap-lx-mut{color:#475569}
.bap-lp-sec{padding:clamp(26px,4vw,48px) 4px}.bap-lp-alt{background:#f1f5f9;border-radius:18px;padding:clamp(22px,4vw,44px)}
.bap-lp-grid{display:grid;gap:14px;grid-template-columns:repeat(auto-fit,minmax(220px,1fr))}
.bap-lp-card{background:#fff;border:1px solid #e2e8f0;border-radius:14px;padding:18px}.bap-lp-card h3{margin:0 0 6px!important;font-size:1.15em!important}
.bap-lp-card a{font-weight:700;color:#0f5e8c}
.bap-lp-steps li{font-size:1.05em}
.bap-lp-faq details{background:#fff;border:1px solid #e2e8f0;border-radius:10px;padding:12px 16px;margin:8px 0}
.bap-lp-faq summary{font-weight:700;cursor:pointer}
.bap-lp-final{text-align:center;background:#0b3b5c;color:#fff;border-radius:18px;padding:clamp(24px,4vw,48px);margin:10px 0 30px}
.bap-lp-final h2{color:#fff!important}.bap-lp-final .bap-lx-row{justify-content:center}
@media(max-width:760px){.bap-lp-hero{grid-template-columns:1fr}}
.bap-barra{position:fixed;left:0;right:0;bottom:0;z-index:99998;display:none;gap:0;background:#0b3b5c;box-shadow:0 -4px 16px rgba(0,0,0,.2);padding-bottom:env(safe-area-inset-bottom)}
.bap-barra a{flex:1;text-align:center;color:#fff!important;text-decoration:none!important;font:700 15px/1.2 system-ui,sans-serif;padding:14px 6px}
.bap-barra a.bap-b-wa{background:#25d366}.bap-barra a.bap-b-orc{background:#f59e0b;color:#111!important}
@media(max-width:820px){.bap-barra{display:flex}body.bap-tem-barra{padding-bottom:58px}}
@media(max-width:600px){.bap-lx{padding:14px;border-radius:10px}.bap-lx-pc,.bap-lx-cols{grid-template-columns:1fr}.bap-lx-big{max-width:none}.bap-lx-dhead{flex-direction:column}}
"""
CSS += """
.bap-lx-card .bap-lx-big{background:linear-gradient(180deg,#ff9a1f,#ea580c)!important;border:0!important;color:#fff!important;font-weight:900;border-radius:12px;max-width:none;padding:15px 18px!important;box-shadow:0 6px 16px rgba(234,88,12,.4)}
.bap-lx-card .bap-lx-big::after{content:" →"}.bap-lx-sm{background:linear-gradient(180deg,#ff9a1f,#ea580c)!important;border:0!important;color:#fff!important;font-weight:800}
.bap-lx-pimg{display:block;margin:10px 0;border-radius:12px;overflow:hidden;box-shadow:0 4px 14px rgba(0,0,0,.15)}.bap-lx-pimg img{display:block;width:100%;height:auto;transition:transform .3s}.bap-lx-pimg:hover img{transform:scale(1.03)}
.bap-hr{background:linear-gradient(135deg,#fff7ed,#fff);border:2px solid #fb923c!important;box-shadow:0 10px 30px rgba(234,88,12,.15);padding:20px!important}
.bap-hr-tag{display:inline-block;background:#ea580c;color:#fff;font-weight:800;border-radius:99px;padding:5px 14px;margin:0 0 12px!important;font-size:.95em}
.bap-hr-main{display:grid;grid-template-columns:minmax(0,.9fr) minmax(0,1.3fr);gap:18px;align-items:center}.bap-hr-main:not(:has(.bap-hr-img)){grid-template-columns:1fr}
.bap-hr-img{display:block;border-radius:12px;overflow:hidden;box-shadow:0 6px 18px rgba(0,0,0,.18)}.bap-hr-img img{display:block;width:100%;height:100%;max-height:300px;object-fit:cover;transition:transform .3s}.bap-hr-img:hover img{transform:scale(1.05)}
.bap-hr-name{font-size:1.45em;font-weight:900;line-height:1.2;margin:.3em 0!important}.bap-hr-st span{color:#565959;font-size:.9em}.bap-hr-v{font-size:1.02em;color:#222}
.bap-hr-go{display:block;text-align:center;background:linear-gradient(180deg,#ff9a1f,#ea580c);color:#fff!important;font-weight:900;font-size:1.15em;text-decoration:none!important;border-radius:12px;padding:16px 20px;margin:14px 0 8px;box-shadow:0 8px 20px rgba(234,88,12,.45);animation:bapHr 2.2s ease-in-out infinite}
.bap-hr-go:hover{filter:brightness(1.07);transform:translateY(-1px)}@keyframes bapHr{0%,100%{transform:scale(1)}50%{transform:scale(1.025)}}
.bap-hr-chips{list-style:none!important;padding:0!important;margin:0!important;display:flex;flex-wrap:wrap;gap:6px 14px;font-size:.88em;color:#374151}.bap-hr-chips li::before{content:"✓ ";color:#16a34a;font-weight:900}
.bap-hr-more{font-weight:800;margin:16px 0 8px!important}.bap-hr-row{display:grid;gap:12px;grid-template-columns:repeat(auto-fit,minmax(220px,1fr))}
.bap-hr-mini{background:#fff;border:1px solid #fed7aa;border-radius:12px;padding:12px;display:flex;flex-direction:column;gap:4px}.bap-hr-go2{font-size:1em;padding:11px 14px;margin:8px 0 0;animation:none;box-shadow:0 4px 12px rgba(234,88,12,.3)}
@media(max-width:700px){.bap-hr-main{grid-template-columns:1fr}.bap-hr-go{font-size:1.08em}}
@media(prefers-reduced-motion:reduce){.bap-hr-go{animation:none}}
"""
CSS += HOME_CSS

CSS += """
.bap-hm-jornal .bap-hm-hero{background:#fff;border:0;border-bottom:4px solid #111;border-radius:0;padding:24px 0}.bap-hm-jornal .bap-hm-kicker{background:#b91c1c;color:#fff}.bap-hm-jornal h1{font-family:Georgia,serif!important}
.bap-hm-jn{display:grid;gap:26px;grid-template-columns:minmax(0,1.7fr) minmax(0,1fr)}.bap-hm-ult{margin:0!important;padding:0 0 0 22px!important}.bap-hm-ult li{padding:10px 0;border-bottom:1px solid #e5e7eb;font-weight:700}.bap-hm-ult a{text-decoration:none!important}
.bap-hm-jornal .bap-hm-go{color:#b91c1c}.bap-hm-jornal .bap-hm-chips2 a{background:#f3f4f6;color:#111!important}
.bap-hm-mosaico .bap-hm-hero{background:linear-gradient(135deg,#312e81,#6d28d9);color:#fff}.bap-hm-mosaico .bap-hm-kicker{background:rgba(255,255,255,.18)}.bap-hm-mosaico .bap-hm-sub{color:#ede9fe}.bap-hm-mosaico .bap-hm-selos li::before{color:#c4b5fd}
.bap-hm-blocos{display:grid;gap:14px;grid-template-columns:repeat(auto-fill,minmax(220px,1fr))}.bap-hm-bloco{display:flex;align-items:flex-end;min-height:130px;border-radius:16px;padding:16px;color:#fff!important;text-decoration:none!important;font-weight:800;font-size:1.15em}
.bap-hm-b0{background:linear-gradient(135deg,#0ea5e9,#2563eb)}.bap-hm-b1{background:linear-gradient(135deg,#f97316,#ea580c)}.bap-hm-b2{background:linear-gradient(135deg,#10b981,#047857)}.bap-hm-b3{background:linear-gradient(135deg,#ec4899,#be185d)}
.bap-hm-mosaico .bap-hm-go{color:#6d28d9}
.bap-hm-classico .bap-hm-hero{background:#fafaf9;border:1px solid #e7e5e4;color:#1c1917}.bap-hm-classico .bap-hm-kicker{background:#e7e5e4}.bap-hm-classico .bap-hm-go{color:#0f766e}
.bap-hm-linhas{display:grid;gap:16px}.bap-hm-linha{display:grid;grid-template-columns:200px 1fr;gap:16px;text-decoration:none!important;color:inherit!important;border-bottom:1px solid #e7e5e4;padding-bottom:16px}
.bap-hm-limg{aspect-ratio:4/3;background:#eef2f7;border-radius:12px;overflow:hidden}.bap-hm-limg img{width:100%;height:100%;object-fit:cover}.bap-hm-lct h3{margin:4px 0!important;font-size:1.15em!important;font-weight:800!important}.bap-hm-lct p{margin:0 0 6px!important;color:#57534e}
.bap-hm-tag2{font-size:.72em;font-weight:800;text-transform:uppercase;letter-spacing:.04em;color:#0f766e}
@media(max-width:700px){.bap-hm-jn{grid-template-columns:1fr}.bap-hm-linha{grid-template-columns:110px 1fr}}
.bap-lx-dest{display:grid;grid-template-columns:auto 1fr;gap:18px;align-items:start;border:2px solid #16a34a;border-radius:16px;padding:18px;margin:18px 0;background:#f0fdf4}@media(max-width:600px){.bap-lx-dest{grid-template-columns:1fr}}
.bap-lx-caixa{border:1px solid #d1d5db;border-radius:14px;padding:16px;margin:18px 0;background:#fff}.bap-lx-caixa-h{display:flex;justify-content:space-between;gap:10px;align-items:center;margin-bottom:8px}.bap-lx-nota{font-weight:800;color:#b45309}
.bap-lx-faixa{display:flex;flex-wrap:wrap;gap:10px 16px;align-items:center;justify-content:space-between;background:#ecfdf5;border:1px solid #a7f3d0;border-radius:12px;padding:12px 16px;margin:16px 0}
.bap-lx-faixa2{background:#f8fafc;border-left:5px solid #16a34a;border-radius:10px;padding:14px 18px;margin:22px 0}
"""
CSS += """
.page .inside-article:has(.bap-hm){padding:14px!important}.page .inside-article:has(.bap-hm) .entry-header{display:none}
.bap-hm-selos{margin:8px 0 0!important;font-size:.9em}.bap-hm-kicker{font-size:.78em!important;padding:3px 10px!important}
.bap-hm-classico .bap-hm-linha{grid-template-columns:150px 1fr;gap:14px;padding-bottom:12px}.bap-hm-lct h3{font-size:1.05em!important}.bap-hm-lct p{font-size:.9em;display:-webkit-box;-webkit-line-clamp:2;-webkit-box-orient:vertical;overflow:hidden}
.bap-hm-ct h3{font-size:1em!important}.bap-hm-big h3{font-size:1.25em!important}
"""
