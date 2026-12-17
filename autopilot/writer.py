"""Pesquisa + redacao do artigo com o Claude."""
from __future__ import annotations

from .ano import ANO

import re
from typing import Any

from . import funil, llm
from .config import Blog, Product
from .cta import CTA_COPY_SCHEMA
from .design import COMPONENT_GUIDE

LANG_NAMES = {"de": "alemão (Alemanha)", "fr": "francês (França)", "en": "inglês",
              "es": "espanhol (México)", "pt": "português (Brasil)"}

ARTICLE_SCHEMA = {
    "type": "object",
    "properties": {
        "h1": {"type": "string", "description": "Titulo do artigo (H1)"},
        "seo_title": {"type": "string", "description": "Title tag, MAXIMO 60 caracteres, keyword no inicio, com um gatilho de clique honesto (numero, ano " + ANO + ", beneficio, passo a passo, pergunta)"},
        "slug": {"type": "string", "description": "slug curto, sem acentos, com a keyword"},
        "meta_description": {"type": "string", "description": "120-155 caracteres, com beneficio concreto e uma chamada para clicar"},
        "excerpt": {"type": "string"},
        "html": {"type": "string", "description": "Corpo do artigo em HTML (sem H1)"},
        "faq": {"type": "array", "items": {"type": "object", "properties": {
            "q": {"type": "string"}, "a": {"type": "string"}}, "required": ["q", "a"]}},
        "tags": {"type": "array", "items": {"type": "string"}},
        "cta_copy": CTA_COPY_SCHEMA,
        "images": {
            "type": "array",
            "description": "Exatamente 3 imagens, na ordem dos marcadores <!--IMG:1-->, <!--IMG:2-->, <!--IMG:3-->",
            "items": {"type": "object", "properties": {
                "photo_query_en": {"type": "string",
                                   "description": "busca EM INGLES (3 a 5 palavras) que remete ao tema/produto/benefício do artigo com cena concreta (ex.: 'senior couple walking park', 'turmeric root powder bowl'); nunca paisagem aleatoria"},
                "alt": {"type": "string", "description": "alt text descritivo no idioma do blog, com a keyword quando natural"},
                "caption": {"type": "string", "description": "legenda curta no idioma do blog"},
                "tip": {"type": "string", "description": "frase-chave de ate 15 palavras (usada se nao houver foto)"},
            }, "required": ["photo_query_en", "alt", "caption", "tip"]},
        },
        "cover_query_en": {"type": "string", "description": "busca em ingles para a foto de fundo da capa"},
        "sources": {"type": "array", "description": "Fontes usadas (das notas de pesquisa)",
                    "items": {"type": "object", "properties": {
                        "title": {"type": "string"}, "url": {"type": "string"}},
                        "required": ["title", "url"]}},
    },
    "required": ["h1", "seo_title", "slug", "meta_description", "excerpt", "html", "faq", "tags",
                 "cta_copy", "images", "cover_query_en", "sources"],
}

REVISION_SCHEMA = {
    "type": "object",
    "properties": {
        "inserts": {"type": "array", "description": "trechos NOVOS em HTML, cada um inserido depois de um H2 existente",
                    "items": {"type": "object", "properties": {
                        "after_heading": {"type": "string", "description": "texto exato de um H2 do artigo"},
                        "html": {"type": "string"}}, "required": ["after_heading", "html"]}},
        "replacements": {"type": "array", "description": "frases a trocar (promessas proibidas, termos faltando)",
                         "items": {"type": "object", "properties": {
                             "old": {"type": "string", "description": "trecho EXATO como esta no HTML"},
                             "new": {"type": "string"}}, "required": ["old", "new"]}},
        "seo_title": {"type": "string"},
        "meta_description": {"type": "string"},
        "changes": {"type": "string", "description": "o que mudou (em portugues)"},
    },
    "required": ["inserts", "replacements", "seo_title", "meta_description", "changes"],
}


def research(blog: Blog, item: dict[str, Any], product: Product | None) -> str:
    """Pesquisa na web com a ferramenta de busca do Claude. Devolve notas com fontes."""
    if not blog.get("research", True):
        return ""
    if blog.get("tipo") == "local":
        fontes = """1. Fatos e numeros confiaveis do setor (normas tecnicas, Procon/defesa do consumidor, associacoes do setor, fabricantes).
2. Faixas de preco e o que muda o preco (sem inventar valores exatos).
3. Cuidados de seguranca e quando chamar um profissional."""
    else:
        fontes = """1. Fatos e numeros confiaveis (orgaos de saude, estudos, associacoes medicas, orgaos de consumidor).
2. O que a ciencia diz e NAO diz (limites das evidencias).
3. Riscos, contraindicacoes e interacoes relevantes."""
    prompt = f"""Pesquise para um artigo de blog sobre "{item['keyword']}"
(publico: {blog.country}, idioma {blog.language_code}).
Angulo: {item.get('angle')}
Produto relacionado: {product.name if product else 'nenhum'}

Traga em notas curtas (em portugues), cada uma com a URL da fonte:
{fontes}
4. Duvidas reais das pessoas sobre o tema.
Prefira fontes do proprio pais ({blog.country}). Nao invente nada."""
    # economia: a mesma pesquisa serve por 120 dias (melhorias e artigos parecidos nao pagam a busca de novo)
    import hashlib
    from datetime import datetime as _dt
    from .storage import read_json as _rj, write_json as _wj
    _ch = re.sub(r"[^a-z0-9]+", "-", str(item.get("keyword", "")).lower()).strip("-")[:60] or "x"
    _arq = blog.data_dir / "pesquisas" / f"{_ch}-{hashlib.md5(_ch.encode()).hexdigest()[:6]}.json"
    _c = _rj(_arq, {})
    try:
        if _c.get("notas") and (_dt.now() - _dt.fromisoformat(_c["data"])).days < 120:
            return _c["notas"]
    except Exception:  # noqa: BLE001
        pass
    try:
        llm.checar_orcamento()
        resp = llm.client().messages.create(
            model=blog.model,
            max_tokens=3000,
            tools=[{"type": blog.get("web_search_tool", "web_search_20250305"),
                    "name": "web_search", "max_uses": 1}],
            messages=[{"role": "user", "content": prompt}],
        )
        llm.record(resp, blog.model, "pesquisa")
        notas = "\n".join(b.text for b in resp.content if getattr(b, "type", "") == "text")
        if len(notas) > 300:
            _wj(_arq, {"data": _dt.now().isoformat(timespec="seconds"), "keyword": item.get("keyword"), "notas": notas})
        return notas
    except Exception as e:  # noqa: BLE001 - busca e opcional
        print(f"  (pesquisa web indisponivel: {e})")
        return ""


def write_article(
    blog: Blog,
    item: dict[str, Any],
    brief: dict[str, Any] | None,
    product: Product | None,
    internal_links: list[dict[str, str]],
    notes: str,
    existing: dict[str, Any] | None = None,
) -> dict[str, Any]:
    wc_target = (brief or {}).get("word_count_target") or 0
    # sempre acima do minimo (2000) e um pouco acima da media dos concorrentes
    wc = max(blog.word_count_min + 200, min(blog.word_count_max, int(int(wc_target) * 1.1)))

    product_block = "Nenhum produto: use CTA para o artigo mais relevante do blog."
    if product:
        product_block = f"""Produto de afiliado: {product.name}
Pontos de venda reais (use apenas estes, nao invente outros): {product.selling_points}
Garantia: {product.guarantee}
Oferta: {product.offer}"""

    system = f"""Você é um redator nativo de {LANG_NAMES.get(blog.language_code, blog.language_code)},
especialista em SEO e copywriting de afiliados, escrevendo para {blog.url}.
Persona do autor: {blog.author_persona}
Tom: {blog.tone}
Escreva TODO o artigo no idioma do blog, como um nativo de {blog.country} escreveria (nada de tradução).
"""

    refresh_block = ""
    if existing:
        refresh_block = f"""
ATUALIZAÇÃO DE UM ARTIGO JÁ PUBLICADO (URL: {existing['url']})
- O slug é FIXO: use exatamente "{existing['slug']}".
- Aproveite o que está correto e bom no texto atual, corrija o que estiver desatualizado,
  impreciso ou fraco, e expanda para cobrir a intenção de busca melhor que os concorrentes.
- Mantenha o tema e a palavra-chave do artigo (o Google já associa esta URL a ela).
- Remova promessas de cura/garantia que existirem no texto antigo.
- Não use links internos para a própria URL.

TÍTULO ATUAL: {existing['title']}
CONTEÚDO ATUAL (HTML):
{existing['html'][:60000]}
"""
    from .areas import AREAS, area as _area
    try:
        area_block = AREAS[_area(blog)]["estilo"]
    except Exception:  # noqa: BLE001
        area_block = ""
    local_block = ""
    pal = item.get("palavras") or {}
    if pal.get("cidade"):  # site de aluguel: artigo para quem busca NA cidade, com as buscas reais
        sec = ", ".join(f"{s['keyword']} ({s.get('volume') or 0} buscas/mes)" for s in pal.get("secundarias") or []) or "nenhuma"
        local_block = f"""
FOCO LOCAL: o artigo e para quem mora ou precisa do servico em {pal['cidade']}{', ' + pal['uf'] if pal.get('uf') else ''}.
- Fale da cidade e dos bairros/regioes reais DENTRO de {pal['cidade']} (nunca apresente outra cidade como se fosse a mesma area).
- Use as buscas reais abaixo com naturalidade: a principal no primeiro paragrafo e as secundarias nos H2 e na FAQ, quando couber. Nao repita a mesma busca em excesso.
- BUSCAS REAIS NA CIDADE (volume/mes): principal = {pal['principal'].get('keyword')} ({pal['principal'].get('volume') or 0}); secundarias = {sec}.
"""
    if item.get("layout") == "produto":
        area_block += ("\nPAGINA DE UM PRODUTO (review honesto): o h1 deve conter marca + modelo exatos e uma destas ideias: 'Erfahrungen', "
                       "'Bewertung', 'lohnt sich das?', 'Vor- und Nachteile'. NAO use 'Test'/'Testsieger'/'getestet' (a redacao nao testou o produto). "
                       "Responda direto: para quem serve, para quem nao serve, pontos fortes e fracos, alternativas. Sem avaliacoes inventadas. Se for suplemento (capsulas, comprimidos): nenhuma promessa de cura ou tratamento, so alegacoes permitidas na UE, lembrar que nao substitui alimentacao variada nem consulta medica, e citar dosagem do rotulo apenas se constar da pesquisa.\n")
    elif item.get("layout") in ("loja", "revista", "ranking", "comparador"):
        area_block += ("\nREGRAS DE TITULO DO GUIA DE COMPRA (obrigatorias): NAO afirme que a redacao testou os produtos. Nao use 'Test', "
                       "'Testsieger' nem 'getestet' no h1/seo_title (a redacao analisa testes e dados de fabricantes, nao testa em laboratorio). "
                       "Varie o formato: 'X kaufen: N Modelle im Vergleich', 'Welche X ist die richtige? Ratgeber " + ANO + "', 'X Empfehlungen: so waehlst du richtig', "
                       "'Die besten X im Ueberblick'. No texto, diga com honestidade: 'Wir haben Testberichte, Herstellerangaben und Nutzerfeedback ausgewertet'.\n")
    area_block += ("\nTITULO E DESCRICAO PARA CLIQUE (obrigatorio): o seo_title tem NO MAXIMO 60 caracteres (o Google corta acima disso), a palavra principal "
                   "no inicio e um gatilho honesto (numero, o ano " + ANO + ", beneficio concreto, passo a passo, pergunta ou o que evitar). A meta_description tem 120 a 155 "
                   "caracteres, com beneficio e chamada para clicar. Sem clickbait enganoso e sem prometer cura.\n")
    prompt = f"""Escreva o artigo completo.
{refresh_block}
{area_block}
{local_block}

PALAVRA-CHAVE PRINCIPAL: {item['keyword']}
Secundárias: {item.get('secondary')}
Intenção de busca: {item.get('intent')} | Tipo: {item.get('article_type')}
Ângulo único: {item.get('angle')}{funil.bloco_prompt(item)}
Tamanho: NO MÍNIMO {wc} palavras de texto corrido no html (sem contar FAQ e CTAs).
Conteúdo denso e útil — profundidade, exemplos, tabelas e passo a passo; nada de enchimento.

{product_block}

BRIEFING DO NEURONWRITER (use os termos de forma natural, sem enchimento):
{brief or 'indisponível — siga a intenção de busca e as perguntas reais do público'}

NOTAS DE PESQUISA (única base para fatos, números e fontes):
{notes or 'sem notas: não cite números nem estudos específicos'}

LINKS INTERNOS disponíveis (use de 2 a 4 onde fizer sentido, com âncora natural):
{internal_links[:40]}

ESTRUTURA
- Introdução curta que espelha a dor/dúvida do leitor e promete a resposta (sem enrolação).
  A palavra-chave aparece na primeira frase.
- Logo após a introdução: um bloco "resposta rápida" (<div class="bap-summary">) com 3-5 bullets.
- H2/H3 claros, cobrindo a intenção de busca melhor que os concorrentes.

OTIMIZAÇÃO PARA IAs (ChatGPT, Gemini, Google AI Overviews, Perplexity, Copilot)
- A maioria dos H2 deve ser uma pergunta real que as pessoas fazem.
- Logo abaixo de cada H2, um parágrafo de 40-60 palavras que responde direto e sozinho
  (a IA precisa conseguir copiar esse trecho como resposta). Depois aprofunde.
- Defina conceitos numa frase objetiva ("X é ...").
- Use fatos concretos com número e fonte nomeada no texto ("Segundo a [instituição], ...").
- Nomeie entidades por completo (produto, ingrediente, instituição); evite "ele/isso" ambíguo.
- Pelo menos 1 tabela comparativa e 1 lista numerada.
- FAQ com 6-8 perguntas que as pessoas digitam no Google/ChatGPT, respostas de 2-3 frases.

{COMPONENT_GUIDE}
IMAGENS
- Coloque no html, sozinhos numa linha, os marcadores <!--IMG:1-->, <!--IMG:2--> e <!--IMG:3-->,
  bem distribuídos (o 1º depois do primeiro H2, o 3º perto do fim). Descreva cada um em images.
- FOTOS (photo_query_en e cover_query_en): a busca deve remeter ao tema do artigo e ao PRODUTO/benefício, de forma concreta e visual, em 3 a 5 palavras
  em inglês: a situação de vida que o produto resolve (ex.: dor nas articulações -> "senior couple walking park"; sono ruim -> "woman sleeping peacefully bed";
  hemorroidas -> "man relaxing sofa comfortable"), o ingrediente/alimento/ambiente (ex.: "turmeric root powder bowl", "green tea cup morning") ou o objeto
  do guia (ex.: "blood pressure monitor arm"). Nunca paisagem aleatória, pasto, campo vazio, pessoa genérica sem relação, partes do corpo clínicas ou
  imagens médicas desagradáveis. Em sites de pets, o animal certo fazendo a atividade do tema. Cada uma das 3 fotos mostra uma cena diferente.
- Se houver produto: uma seção honesta sobre ele (o que é, para quem faz sentido, para quem NÃO
  faz, prós e contras, como comprar com segurança no site oficial).
- Tabela comparativa ou checklist quando ajudar.
- FAQ (vai no campo faq, NÃO repita no html).
- Conclusão com recomendação clara.

CTAs (fortes e chamativos)
- Coloque no html, sozinhos numa linha, os marcadores exatos:
  <!--CTA:top--> depois da resposta rápida;
  <!--CTA:mid--> logo após a seção que descreve o problema/dor;
  <!--CTA:box--> dentro/depois da seção do produto;
  <!--CTA:final--> no fim, depois da conclusão.
- Escreva os textos em cta_copy: gatilhos de curiosidade, benefício concreto, garantia,
  escassez/urgência ligada à oferta real, prova de que é o site oficial. Botões com verbo de ação.

REGRAS DE CONFORMIDADE (obrigatórias)
- Proibido prometer cura, resultado garantido, "sem efeitos colaterais", "clinicamente comprovado"
  ou dizer que substitui médico/remédio.
- Proibido inventar depoimentos, estudos, estatísticas, preços, selos ou nomes de médicos.
- Fale do produto pelo que ele é e pelos motivos de compra, não como tratamento de doença.
- Inclua quando consultar um médico e contraindicações/interações relevantes.
- Fontes: cite 5-8 fontes das notas de pesquisa com link no texto
  (<a href="..." target="_blank" rel="noopener">) e liste-as em sources. Só URLs que estão nas notas.

HTML permitido: h2, h3, p, ul, ol, li, strong, em, a, table, thead, tbody, tr, th, td, blockquote, div, span.
Sem H1, sem <html>/<body>, sem estilos inline (exceto nos marcadores de CTA, que serão substituídos).
"""
    from . import aprendizados
    prompt += ("\n\nREGRAS QUE OS ARTIGOS DA 1a PAGINA DO GOOGLE SEGUEM (aprendidas nas analises de concorrentes; "
               "aplique todas):\n" + aprendizados.texto())
    if item.get("instrucoes_extra"):
        prompt += ("\n\nPLANO DE MELHORIA (analise tecnica dos concorrentes que estao na 1a pagina do Google). "
                   "Aplique TODOS os pontos abaixo no artigo:\n" + str(item["instrucoes_extra"])[:6000])
    model = blog.get("model_premium", blog.model) if item.get("premium") else blog.model
    try:
        return llm.structured(prompt, ARTICLE_SCHEMA, system=system, model=model, max_tokens=16000, tag="escrita")
    except RuntimeError as e:
        # o modelo economico as vezes "dispara" e repete texto ate o limite: tenta de novo com ele mesmo
        # (o modelo forte custava ~20x mais e era o maior gasto por artigo)
        if "max_tokens" not in str(e):
            raise
        aviso = ("\n\nIMPORTANTE: no maximo 3000 palavras no total. Nao repita trechos, "
                 "nao liste palavras-chave, termine o JSON corretamente.")
        try:
            return llm.structured(prompt + aviso, ARTICLE_SCHEMA, system=system, model=model,
                                  max_tokens=14000, tag="escrita-retry")
        except RuntimeError as e2:
            if "max_tokens" not in str(e2):
                raise
            # 3a tentativa, ainda com o modelo economico (o forte custava ~US$0,35 por artigo): texto bem mais curto
            aviso2 = ("\n\nIMPORTANTE: escreva um artigo ENXUTO de 1500 a 2000 palavras. Cada seção com no máximo "
                      "3 parágrafos curtos. FAQ com no máximo 4 perguntas curtas. Nao repita nada e termine o JSON.")
            return llm.structured(prompt + aviso2, ARTICLE_SCHEMA, system=system, model=model,
                                  max_tokens=12000, tag="escrita-retry2")


def revise(blog: Blog, article: dict[str, Any], missing: list[str], banned: list[str],
           score: float | None, min_words: int = 0, words: int = 0) -> dict[str, Any]:
    length_rule = ""
    if min_words and words < min_words:
        length_rule = (f"\nO texto tem {words} palavras e precisa de NO MÍNIMO {min_words + 150}. "
                       "Expanda com seções novas e úteis (exemplos, passo a passo, comparações, "
                       "erros comuns, para quem é/não é), no mesmo padrão de H2-pergunta + resposta direta.\n")
    prompt = f"""Melhore este artigo (idioma: {blog.language_code}) SEM reescrevê-lo inteiro (para economizar):
- em "inserts", mande só parágrafos/seções NOVAS (HTML) e diga depois de qual H2 entram;
- em "replacements", troque só frases específicas (copie o trecho antigo EXATO).
Mantenha idioma, tom, marcadores <!--CTA:...--> e <!--IMG:...--> e links.
{length_rule}

Nota atual de SEO: {score} de 100. A META É 100: cubra todos os termos e perguntas abaixo.
Para cada termo, prefira criar frases/parágrafos novos e úteis (exemplo, dado, explicação) em vez de
enfiar a palavra em frases existentes. Nunca repita a mesma frase nem faça listas de palavras-chave.
Termos recomendados que faltam ou aparecem pouco:
{missing}

Trechos com promessas proibidas (reescreva sem prometer cura/garantia):
{banned}

SEO title atual: {article['seo_title']}
Meta description atual: {article['meta_description']}

HTML:
{article['html']}
"""
    rev = llm.structured(prompt, REVISION_SCHEMA, model=blog.model, max_tokens=12000, tag="revisao")
    html_body = article["html"]
    for r in rev.get("replacements", []):
        if r.get("old") and r["old"] in html_body:
            html_body = html_body.replace(r["old"], r["new"], 1)
    for ins in rev.get("inserts", []):
        heads = list(re.finditer(r"<h2[^>]*>(.*?)</h2>", html_body, flags=re.S))
        target = next((m for m in heads if ins["after_heading"].strip().lower()
                       in re.sub(r"<[^>]+>", "", m.group(1)).lower()), None)
        if target:  # insere no fim da secao (antes do proximo H2)
            nxt = html_body.find("<h2", target.end())
            pos = nxt if nxt >= 0 else len(html_body)
        else:       # sem H2 correspondente: antes da conclusao
            pos = heads[-1].start() if heads else len(html_body)
        html_body = html_body[:pos] + ins["html"] + html_body[pos:]
    return {"html": html_body, "seo_title": rev["seo_title"], "meta_description": rev["meta_description"],
            "changes": rev["changes"]}
