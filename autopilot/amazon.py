"""Artigos de compra com produtos da Amazon (Kaufberatung / Best of / Los mejores).

Monta, dentro do artigo, uma pagina de vendas no estilo de loja:
  1. "Nossa escolha" logo depois da introducao (3 destaques: melhor, custo-beneficio, premium)
  2. Tabela comparativa
  3. Um cartao por produto: selo, nota da redacao, para quem e, pontos fortes/fracos, dados principais, botao
  4. Aviso de afiliado obrigatorio da Amazon

Regras da Amazon respeitadas (Operating Agreement):
  - nada de preco nem estrelas/avaliacoes da Amazon (so podem vir da API oficial, com data/hora)
  - nada de foto copiada da Amazon (fotos so via API, quando ela estiver liberada: 10 vendas em 30 dias)
  - links com a tag do blog, rel="sponsored nofollow", aviso de afiliado visivel
  - nao usa a marca/logo da Amazon como enfeite; o botao so diz onde a pessoa vai

A tag de cada pais fica em config/afiliados.yaml (amazon: {de: xxx-21, us: xxx-20, mx: xxx-20}).
"""
from __future__ import annotations

import html
import re
from typing import Any
from urllib.parse import quote_plus

import yaml

from .config import CONFIG_DIR, Blog

LOJA = {"DE": "www.amazon.de", "US": "www.amazon.com", "MX": "www.amazon.com.mx", "FR": "www.amazon.fr"}
PAIS_TAG = {"DE": "de", "US": "us", "MX": "mx", "FR": "fr"}

TXT = {
    "de": {"escolha": "Unsere Empfehlungen auf einen Blick", "melhor": "Unsere Empfehlung", "custo": "Preis-Leistungs-Tipp",
           "premium": "Premium-Wahl", "botao": "Preis auf Amazon prüfen", "tabela": "Vergleichstabelle",
           "produto": "Produkt", "ideal": "Ideal für", "nota": "Bewertung der Redaktion", "pros": "Vorteile",
           "contras": "Nachteile", "dados": "Wichtigste Daten", "ver": "Ansehen",
           "aviso": "Als Amazon-Partner verdienen wir an qualifizierten Verkäufen. Für dich ändert sich der Preis nicht. "
                    "Preise und Verfügbarkeit können sich ändern; maßgeblich ist die Angabe auf Amazon zum Zeitpunkt des Kaufs.",
           "como": "So haben wir ausgewählt"},
    "en": {"escolha": "Our top picks at a glance", "melhor": "Best overall", "custo": "Best value",
           "premium": "Premium pick", "botao": "Check price on Amazon", "tabela": "Comparison table",
           "produto": "Product", "ideal": "Best for", "nota": "Our rating", "pros": "Pros", "contras": "Cons",
           "dados": "Key facts", "ver": "View",
           "aviso": "As an Amazon Associate we earn from qualifying purchases, at no extra cost to you. "
                    "Prices and availability change; the price shown on Amazon at the time of purchase applies.",
           "como": "How we chose"},
    "es": {"escolha": "Nuestras recomendaciones de un vistazo", "melhor": "La mejor opción", "custo": "Mejor relación calidad-precio",
           "premium": "Opción premium", "botao": "Ver precio en Amazon", "tabela": "Tabla comparativa",
           "produto": "Producto", "ideal": "Ideal para", "nota": "Calificación de la redacción", "pros": "Ventajas",
           "contras": "Desventajas", "dados": "Datos clave", "ver": "Ver",
           "aviso": "Como afiliados de Amazon, ganamos una comisión por las compras que cumplen los requisitos, sin costo extra para ti. "
                    "Precios y disponibilidad pueden cambiar; vale el precio que muestre Amazon al momento de comprar.",
           "como": "Cómo elegimos"},
}


def tag(blog: Blog) -> str | None:
    from .pipeline import preferencias
    t = str(preferencias(blog).get("amazon_tag") or "").strip()
    if t:
        return t
    try:
        cfg = yaml.safe_load((CONFIG_DIR / "afiliados.yaml").read_text(encoding="utf-8")) or {}
    except FileNotFoundError:
        return None
    return ((cfg.get("amazon") or {}).get(PAIS_TAG.get(blog.country.upper(), "us")) or None)


def ativo(blog: Blog) -> bool:
    from .pipeline import preferencias
    return bool(tag(blog)) and preferencias(blog).get("amazon_boxes", True) is not False


def eh_artigo_de_compra(keyword: str, intent: str = "") -> bool:
    k = keyword.lower()
    gatilhos = ("test", "beste", "vergleich", "kaufen", "empfehlung", "best ", "best-", "top ", "review", "vs ",
                "mejor", "mejores", "comparativa", "comprar", "recomend", "für ", "for ", "para ")
    return intent in ("commercial", "comparison", "transactional", "review") or any(g in f" {k} " for g in gatilhos)


def link(blog: Blog, produto: dict) -> str:
    loja = LOJA.get(blog.country.upper(), "www.amazon.com")
    t = tag(blog) or ""
    asin = str(produto.get("asin") or "").strip().upper()
    if re.fullmatch(r"[A-Z0-9]{10}", asin):
        return f"https://{loja}/dp/{asin}?tag={t}"
    return f"https://{loja}/s?k={quote_plus(produto.get('busca') or produto['nome'])}&tag={t}"


ESQUEMA = {"type": "object", "properties": {
    "como_escolhemos": {"type": "string"},
    "produtos": {"type": "array", "items": {"type": "object", "properties": {
        "nome": {"type": "string"}, "marca": {"type": "string"}, "asin": {"type": "string"}, "busca": {"type": "string"},
        "selo": {"type": "string", "enum": ["melhor", "custo", "premium", "nenhum"]},
        "nota": {"type": "number"}, "ideal_para": {"type": "string"}, "resumo": {"type": "string"}, "veredito": {"type": "string"},
        "criterios": {"type": "array", "items": {"type": "object", "properties": {"k": {"type": "string"}, "nota": {"type": "number"}},
                                                 "required": ["k", "nota"]}},
        "pros": {"type": "array", "items": {"type": "string"}}, "contras": {"type": "array", "items": {"type": "string"}},
        "dados": {"type": "array", "items": {"type": "object", "properties": {"k": {"type": "string"}, "v": {"type": "string"}},
                                             "required": ["k", "v"]}}},
        "required": ["nome", "marca", "asin", "busca", "selo", "nota", "ideal_para", "resumo", "veredito", "criterios", "pros", "contras", "dados"]}}},
    "required": ["como_escolhemos", "produtos"]}


ASIN_RE = re.compile(r"amazon\.[a-z.]+/(?:[^/\s?\"]+/)?(?:dp|gp/product)/([A-Z0-9]{10})")


def asins_vistos(resp: Any, loja: str = "amazon.de") -> dict[str, str]:
    """{asin: titulo} so dos enderecos de produto da Amazon do pais que apareceram nos resultados REAIS da busca."""
    out: dict[str, str] = {}
    for b in getattr(resp, "content", []) or []:
        if getattr(b, "type", "") != "web_search_tool_result":
            continue
        itens = getattr(b, "content", None)
        if not isinstance(itens, list):
            continue
        for it in itens:
            url = str(getattr(it, "url", "") or "")
            if loja.split("www.")[-1] in url:
                m = ASIN_RE.search(url)
                if m:
                    out[m.group(1)] = str(getattr(it, "title", "") or "")
    return out


def escolher_produtos(blog: Blog, keyword: str, n: int = 5, foco: bool = False) -> dict[str, Any]:
    """Pesquisa na web produtos REAIS vendidos na Amazon do pais e monta os dados (sem preco, sem estrelas da Amazon)."""
    from . import llm
    loja = LOJA.get(blog.country.upper(), "www.amazon.com")
    prompt = (f"Pesquise na web e escolha {n} produtos reais, a venda hoje em {loja}, para quem busca '{keyword}' "
              f"(blog de saude {blog.url}, idioma {blog.language_code}). Use testes independentes (Stiftung Warentest, "
              f"Öko-Test, Consumer Reports, Profeco etc.), especificacoes do fabricante e o que pesa para a saude.\n"
              "- asin: o codigo de 10 caracteres da pagina do produto na Amazon desse pais, SO se voce viu na pesquisa; senao ''.\n"
              "- busca: nome exato para buscar o produto na Amazon (marca + modelo).\n"
              "- selo: exatamente um 'melhor', um 'custo' e um 'premium'; o resto 'nenhum'.\n"
              "- nota: nota da redacao de 1.0 a 5.0 (criterio proprio, nunca as estrelas da Amazon).\n"
              "- dados: 3 a 5 especificacoes objetivas (tamanho, potencia, dose, material...). Nunca preco.\n"
              "- veredito: 1 frase de conclusao da redacao sobre o produto.\n"
              "- criterios: 4 notas de 0 a 10 com os MESMOS nomes para todos os produtos (escritos SEMPRE no idioma do blog; ex. em ingles: accuracy, ease of use, features, value for money; em alemao: Genauigkeit, Bedienung, Funktionen, Preis-Leistung; em espanhol: precision, facilidad de uso, funciones, relacion calidad-precio).\n"
              "- dados: use as MESMAS chaves para todos os produtos (para a tabela comparativa); recurso sim/nao como 'ja'/'yes'/'sí'.\n"
              "- pros 3, contras 2, honestos. Nada de promessa de cura. Textos no idioma do blog.\n"
              "- como_escolhemos: 2 frases no idioma do blog explicando os criterios.")
    if foco:
        prompt += (f"\nATENCAO: a busca e por UM produto especifico ('{keyword}'). O PRIMEIRO item de 'produtos' deve ser exatamente esse produto "
                   "(marca + modelo), com selo 'melhor'. Os demais sao 2 ou 3 alternativas reais e proximas, selo 'nenhum'.")
    notas = ""
    vistos: dict[str, str] = {}
    try:  # 1) pesquisa na web (produtos reais, testes, ASIN)
        llm.checar_orcamento()
        msgs = [{"role": "user", "content": prompt + "\n\nResponda com as anotacoes da pesquisa (produtos, ASIN, links vistos, dados)."}]
        textos: list[str] = []
        for _ in range(4):  # a pesquisa pode pausar no meio; continua de onde parou
            resp = llm.client().messages.create(
                model=blog.model, max_tokens=8000, thinking={"type": "disabled"},
                tools=[{"type": blog.get("web_search_tool", "web_search_20250305"), "name": "web_search", "max_uses": 8}],
                messages=msgs)
            llm.record(resp, blog.model, "amazon-pesquisa")
            textos += [b.text for b in resp.content if getattr(b, "type", "") == "text" and b.text.strip()]
            vistos.update(asins_vistos(resp, loja))
            print(f"  (Amazon pesquisa: stop={resp.stop_reason}, blocos={[getattr(b, 'type', '') for b in resp.content][:8]})", flush=True)
            if resp.stop_reason != "pause_turn":
                break
            msgs = msgs + [{"role": "assistant", "content": resp.content}]
        notas = "\n".join(textos)
    except Exception as e:  # noqa: BLE001
        print(f"  (pesquisa Amazon sem web: {e})")
    # 2) organiza no formato fixo, so com o que foi visto na pesquisa
    print(f"  (Amazon: anotacoes da pesquisa com {len(notas)} caracteres; {len(vistos)} paginas de produto vistas)", flush=True)
    if vistos:
        notas += "\n\nPAGINAS DE PRODUTO DA AMAZON VISTAS NA BUSCA (ASIN: titulo) - use o asin SO se o produto for um destes:\n" + "\n".join(f"{a}: {t}" for a, t in vistos.items())
    regra = ("Use os produtos que aparecem nas anotacoes. Se as anotacoes forem curtas ou vazias, complete com produtos reais e bem conhecidos "
             f"desse mercado em {loja} (marca + modelo que voce tem certeza que existem), com asin '' (o link vai para a busca da Amazon). "
             f"Entregue exatamente {n} produtos. Nao invente marcas nem modelos.")
    idioma = {"en": "INGLES", "de": "ALEMAO", "es": "ESPANHOL (Mexico)", "fr": "FRANCES", "pt": "PORTUGUES"}.get(str(blog.language_code)[:2], str(blog.language_code))
    regra += (f"\nIDIOMA OBRIGATORIO: TODOS os textos de saida (nome do criterio, resumo, ideal_para, veredito, pros, contras, dados, como_escolhemos) "
              f"devem estar em {idioma}. Nada em portugues (as instrucoes estao em portugues, a saida NAO).")
    dados = llm.structured(prompt + "\n\n" + regra + "\n\nANOTACOES DA PESQUISA:\n" + (notas or "nenhuma"),
                           ESQUEMA, model=blog.model, max_tokens=8000, tag="amazon-produtos")
    if str(blog.language_code)[:2] != "pt":  # trava: portugues escapou na saida -> uma segunda tentativa
        import json as _j
        if re.search(r"[ãõç]|\b(não|você|opção|preço)\b", _j.dumps(dados, ensure_ascii=False), re.I):
            print("  (Amazon: texto em portugues na saida; refazendo no idioma do blog)", flush=True)
            dados = llm.structured(prompt + "\n\n" + regra + f"\nATENCAO: a saida anterior veio em portugues. Reescreva TUDO em {idioma}.\n\nANOTACOES DA PESQUISA:\n" + (notas or "nenhuma"),
                                   ESQUEMA, model=blog.model, max_tokens=8000, tag="amazon-produtos")
    for p in dados.get("produtos") or []:  # ASIN inventado nao vale: so os que apareceram nos resultados
        a = str(p.get("asin") or "").strip().upper()
        p["asin"] = a if a in vistos else ""
    com = sum(1 for p in dados.get("produtos") or [] if p.get("asin"))
    print(f"  (Amazon: {com}/{len(dados.get('produtos') or [])} produtos com link direto /dp/ASIN)", flush=True)
    return dados


def _e(s: Any) -> str:
    return html.escape(str(s or ""))


def _estrelas(nota: float) -> str:
    cheias = int(round(float(nota or 0) * 2)) / 2
    return "".join("★" if i + 1 <= cheias else ("⯪" if i + 0.5 == cheias else "☆") for i in range(5))


def _selo(p: dict, sel: dict) -> str:
    s = p.get("selo")
    return f'<span class="bap-amz-badge bap-amz-b-{_e(s)}">{_e(sel[s])}</span>' if s in sel else ""


def blocos(blog: Blog, dados: dict) -> dict[str, str]:
    """Devolve os pedacos de HTML: 'topo' (depois da introducao) e 'corpo' (tabela + cartoes + aviso)."""
    t = TXT.get(blog.language_code, TXT["en"])
    prods = dados.get("produtos") or []
    sel = {"melhor": t["melhor"], "custo": t["custo"], "premium": t["premium"]}
    rel = 'rel="sponsored nofollow noopener" target="_blank"'
    destaques = [p for p in prods if p.get("selo") in sel][:3] or prods[:3]
    topo = (f'<div class="bap-amz bap-amz-top"><p class="bap-amz-h">{_e(t["escolha"])}</p><div class="bap-amz-grid">' +
            "".join(f'<div class="bap-amz-pick"><span class="bap-amz-badge bap-amz-b-{_e(p.get("selo"))}">{_e(sel.get(p.get("selo"), ""))}</span>'
                    f'<p class="bap-amz-name">{_e(p["nome"])}</p><p class="bap-amz-stars" aria-label="{_e(p.get("nota"))}/5">{_estrelas(p.get("nota"))} <b>{float(p.get("nota") or 0):.1f}</b></p>'
                    f'<p class="bap-amz-for">{_e(t["ideal"])}: {_e(p.get("ideal_para"))}</p>'
                    f'<a class="bap-amz-btn" href="{_e(link(blog, p))}" {rel}>{_e(t["botao"])}</a></div>' for p in destaques) +
            f'</div><p class="bap-amz-disc">{_e(t["aviso"])}</p></div>')
    tabela = (f'<div class="bap-amz bap-amz-table"><p class="bap-amz-h">{_e(t["tabela"])}</p><div class="bap-amz-scroll"><table>'
              f'<thead><tr><th>{_e(t["produto"])}</th><th>{_e(t["nota"])}</th><th>{_e(t["ideal"])}</th><th></th></tr></thead><tbody>' +
              "".join(f'<tr><td><b>{_e(p["nome"])}</b>{"<br>" + _selo(p, sel) if p.get("selo") in sel else ""}</td>'
                      f'<td>{_estrelas(p.get("nota"))} {float(p.get("nota") or 0):.1f}</td><td>{_e(p.get("ideal_para"))}</td>'
                      f'<td><a class="bap-amz-btn bap-amz-sm" href="{_e(link(blog, p))}" {rel}>{_e(t["ver"])}</a></td></tr>' for p in prods) +
              "</tbody></table></div></div>")
    cartoes = "".join(
        f'<div class="bap-amz bap-amz-card" id="produto-{i + 1}">'
        f'{_selo(p, sel)}'
        f'<h3 class="bap-amz-title">{i + 1}. {_e(p["nome"])}</h3>'
        f'<p class="bap-amz-stars">{_estrelas(p.get("nota"))} <b>{float(p.get("nota") or 0):.1f}/5</b> <span>· {_e(t["nota"])}</span></p>'
        f'<p>{_e(p.get("resumo"))}</p><p class="bap-amz-for"><b>{_e(t["ideal"])}:</b> {_e(p.get("ideal_para"))}</p>'
        f'<div class="bap-amz-pc"><div><p class="bap-amz-pro">{_e(t["pros"])}</p><ul>' + "".join(f"<li>{_e(x)}</li>" for x in p.get("pros") or []) +
        f'</ul></div><div><p class="bap-amz-con">{_e(t["contras"])}</p><ul>' + "".join(f"<li>{_e(x)}</li>" for x in p.get("contras") or []) +
        f'</ul></div></div><table class="bap-amz-specs"><caption>{_e(t["dados"])}</caption>' +
        "".join(f'<tr><th>{_e(d["k"])}</th><td>{_e(d["v"])}</td></tr>' for d in p.get("dados") or []) +
        f'</table><a class="bap-amz-btn bap-amz-big" href="{_e(link(blog, p))}" {rel}>{_e(t["botao"])}</a></div>'
        for i, p in enumerate(prods))
    como = f'<p class="bap-amz-how"><b>{_e(t["como"])}:</b> {_e(dados.get("como_escolhemos"))}</p>' if dados.get("como_escolhemos") else ""
    corpo = tabela + como + cartoes + f'<p class="bap-amz-disc">{_e(t["aviso"])}</p>'
    return {"topo": topo, "corpo": corpo}


def inserir(html_body: str, partes: dict[str, str]) -> str:
    """Topo depois do primeiro paragrafo/introducao (antes do 2o H2); corpo antes do FAQ/fontes ou no fim."""
    h2 = [m.start() for m in re.finditer(r"<h2", html_body)]
    pos_topo = h2[0] if h2 else 0
    m = re.search(r'<(?:h2|div)[^>]*>\s*(?:Häufige Fragen|FAQ|Preguntas frecuentes|Frequently Asked|Quellen|Fuentes|Sources)', html_body)
    pos_corpo = m.start() if m else len(html_body)
    if pos_corpo < pos_topo:
        pos_corpo = len(html_body)
    return html_body[:pos_topo] + partes["topo"] + html_body[pos_topo:pos_corpo] + partes["corpo"] + html_body[pos_corpo:]


CSS = """
.bap-amz{all:revert;box-sizing:border-box;font-family:inherit;border:1px solid #e3e6e6;border-radius:12px;background:#fff;padding:18px 20px;margin:26px 0;color:#0f1111;line-height:1.5}
.bap-amz *{box-sizing:border-box}
.bap-amz-h{font-weight:800;font-size:1.15em;margin:0 0 12px}
.bap-amz-top{background:#f7fafa;border-color:#d5d9d9}
.bap-amz-grid{display:grid;gap:12px;grid-template-columns:repeat(auto-fit,minmax(190px,1fr))}
.bap-amz-pick{background:#fff;border:1px solid #e3e6e6;border-radius:10px;padding:14px;display:flex;flex-direction:column;gap:6px}
.bap-amz-name{font-weight:700;margin:0;font-size:1em}
.bap-amz-stars{color:#de7921;margin:0;font-size:.95em;letter-spacing:1px}
.bap-amz-stars b{color:#0f1111;letter-spacing:0}.bap-amz-stars span{color:#565959;letter-spacing:0;font-size:.9em}
.bap-amz-for{margin:0;font-size:.92em;color:#333}
.bap-amz-badge{display:inline-block;align-self:flex-start;font-size:.75em;font-weight:700;padding:3px 9px;border-radius:4px;background:#232f3e;color:#fff;text-transform:uppercase;letter-spacing:.03em}
.bap-amz-b-melhor{background:#c45500}.bap-amz-b-custo{background:#067d62}.bap-amz-b-premium{background:#232f3e}
.bap-amz-btn{display:inline-block;text-align:center;background:#ffd814;border:1px solid #fcd200;color:#0f1111 !important;text-decoration:none !important;font-weight:700;border-radius:999px;padding:10px 16px;margin-top:auto;font-size:.95em;box-shadow:0 2px 5px rgba(213,217,217,.5)}
.bap-amz-btn:hover{background:#f7ca00}
.bap-amz-big{display:block;max-width:360px;margin:14px 0 0;padding:13px 18px;font-size:1.02em}
.bap-amz-sm{padding:6px 12px;font-size:.85em}
.bap-amz-scroll{overflow-x:auto;-webkit-overflow-scrolling:touch}
.bap-amz table{width:100%;border-collapse:collapse;font-size:.93em;margin:0}
.bap-amz th,.bap-amz td{border-bottom:1px solid #e3e6e6;padding:9px 8px;text-align:left;vertical-align:middle}
.bap-amz thead th{background:#f0f2f2;font-weight:700}
.bap-amz-card{position:relative}
.bap-amz-title{margin:8px 0 4px !important;font-size:1.25em !important}
.bap-amz-pc{display:grid;gap:10px;grid-template-columns:1fr 1fr;margin:10px 0}
.bap-amz-pc ul{margin:4px 0 0;padding-left:18px}
.bap-amz-pro{color:#067d62;font-weight:700;margin:0}.bap-amz-con{color:#b12704;font-weight:700;margin:0}
.bap-amz-specs{margin-top:8px !important}.bap-amz-specs caption{text-align:left;font-weight:700;padding:6px 0}
.bap-amz-specs th{width:42%;background:#f7fafa;font-weight:600}
.bap-amz-disc{font-size:.78em;color:#565959;margin:10px 0 0}
.bap-amz-how{font-size:.95em;color:#333}
@media(max-width:600px){.bap-amz{padding:14px;border-radius:10px}.bap-amz-pc{grid-template-columns:1fr}.bap-amz-big{max-width:none}}
"""
