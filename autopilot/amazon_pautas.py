"""Pesquisa de oportunidades de guias de compra da Amazon (por site) e cria as pautas na fila.

1) Claude pesquisa na web produtos de saude/bem-estar com busca real no pais, onde os concorrentes sao fracos
   (sites pequenos, forum, Amazon/Idealo no topo) e que convertem (compra recorrente ou de impulso, ticket medio).
2) Cada candidato e medido pelo autocomplete do Google (quantas buscas relacionadas existem = demanda).
3) As melhores viram pautas com layout de loja/ranking/comparador (so essas saem no formato de guia de compra).
"""
from __future__ import annotations

import re
from datetime import datetime
from typing import Any

from . import keywords, llm
from .config import Blog
from .storage import read_json, registrar, write_json

ESQ = {"type": "object", "properties": {"itens": {"type": "array", "items": {"type": "object", "properties": {
    "keyword": {"type": "string"}, "produto": {"type": "string"}, "layout": {"type": "string", "enum": ["ranking", "comparador", "loja", "revista", "produto"]},
    "dificuldade": {"type": "string", "enum": ["baixa", "media", "alta"]}, "demanda": {"type": "string", "enum": ["baixa", "media", "alta"]},
    "porque": {"type": "string"}, "secundarias": {"type": "array", "items": {"type": "string"}}},
    "required": ["keyword", "produto", "layout", "dificuldade", "demanda", "porque", "secundarias"]}}}, "required": ["itens"]}


def pesquisar(blog: Blog, n: int = 30, geral: bool = False, unico: bool = False) -> str:
    llm.checar_orcamento()
    fila = read_json(blog.data_dir / "queue.json", [])
    hist = read_json(blog.data_dir / "history.json", [])
    existentes = {str(x.get("keyword", "")).lower() for x in fila} | {str(x.get("keyword", "")).lower() for x in (hist if isinstance(hist, list) else [])}
    if unico:
        suf = {"de": "Erfahrungen", "en": "review", "es": "opiniones", "fr": "avis", "pt": "review"}.get(str(blog.language_code)[:2], "review")
        nicho = str(blog.get("niche") or "saude e bem-estar")
        pet = bool(re.search(r"dog|pet|perr|cachorro|chien|hund|cão|cao", nicho + " " + blog.url, re.I))
        sup = "" if pet else ("Inclua tambem alguns suplementos em capsulas/comprimidos populares (ex.: Magnesium, Vitamin D3, Omega-3, Zink, Ashwagandha, Kollagen) que as pessoas procuram pelo nome; "
                              "nada de medicamento nem produto com promessa de cura ou alegacao de saude proibida (EU Health Claims). ")
        prompt = (f"Voce e estrategista de afiliados da Amazon. Site {blog.url} (idioma {blog.language_code}, pais {blog.country}, nicho: {nicho}). "
                  f"Pesquise na web e liste {n + 10} PRODUTOS ESPECIFICOS (marca + modelo) vendidos na Amazon do pais, ESTRITAMENTE do nicho do site (nada fora do nicho), "
                  f"que as pessoas procuram pelo nome (ex.: 'Marca Modelo {suf}'). "
                  f"Prefira produtos populares com muitas avaliacoes, concorrencia fraca na pagina 1 e ticket de 25 a 200 (moeda do pais). " + sup +
                  f"Em 'keyword' use 'Marca Modelo {suf}' NO IDIOMA DO SITE ({blog.language_code}); 'produto' e o nome completo (marca + modelo, que tambem sera conferido no Planejador de Palavras-chave); "
                  "'layout' sempre 'produto'. Evite: " + ", ".join(sorted(existentes)[:60]) + ". Em 'porque' 1 frase (demanda x dificuldade); em 'secundarias' 3 buscas relacionadas.")
    else:
      prompt = (f"Voce e estrategista de afiliados da Amazon. Site {blog.url} (idioma {blog.language_code}, pais {blog.country}, nicho: "
              f"{blog.get('niche') or 'saude e bem-estar'}). Pesquise na web e liste {n + 15} oportunidades de GUIA DE COMPRA "
              f"(ex.: 'Blutdruckmessgerät Test', 'beste Massagepistole') de produtos fisicos vendidos na Amazon do pais, " +
              ("de QUALQUER categoria popular (casa, cozinha, ferramentas, tecnologia, esporte, bebe, pets, jardim), nao so saude. "
               "Prefira categorias de compra frequente e ticket medio, onde guias de compra pequenos conseguem ranquear.\n" if geral
               else "ligados a saude/bem-estar.\n") +
              "Prefira: demanda real e constante; concorrencia fraca na pagina 1 (sites pequenos, blogs, foruns, sem grandes portais de teste); "
              "ticket medio de 25 a 150 euros; poucas restricoes legais (nada de medicamento, suplemento com promessa de cura, dispositivo medico de risco). "
              "Palavra-chave no idioma do site, como as pessoas digitam. Evite as que ja existem: " + ", ".join(sorted(existentes)[:60]) +
              ". Em 'porque' diga em 1 frase o motivo (demanda x dificuldade). Em 'secundarias' de 3 a 4 buscas relacionadas.")
    try:
        resp = llm.client().messages.create(
            model=blog.model, max_tokens=6000,
            tools=[{"type": blog.get("web_search_tool", "web_search_20250305"), "name": "web_search", "max_uses": 6}],
            messages=[{"role": "user", "content": prompt + "\n\nResponda com anotacoes da pesquisa (produtos, quem ranqueia, sinais de demanda)."}])
        llm.record(resp, blog.model, "amazon-oportunidades")
        notas = "\n".join(b.text for b in resp.content if getattr(b, "type", "") == "text")
    except Exception as e:  # noqa: BLE001
        notas = ""
        print(f"  (sem pesquisa web: {e})")
    d = llm.structured(prompt + "\n\nANOTACOES DA PESQUISA:\n" + (notas or "nenhuma"), ESQ, model=blog.model, max_tokens=8000, tag="amazon-oportunidades")
    lang, pais = str(blog.language_code)[:2], str(blog.country)
    pts = {"baixa": 0, "media": 1, "alta": 2}
    cand: list[dict[str, Any]] = []
    try:  # volume mensal real do Planejador de Palavras-chave
        from . import dataforseo
        vols = dataforseo.search_volume(list({x for i in d["itens"] for x in (i["keyword"], i["produto"])}), blog.country, blog.language_code)
    except Exception:  # noqa: BLE001
        vols = {}
    import math
    for it in d["itens"]:
        k = it["keyword"].strip()
        if not k or k.lower() in existentes:
            continue
        sug = keywords.autocomplete(k, lang, pais, expand=False)
        vol = max(vols.get(it["keyword"]) or 0, vols.get(it["produto"]) or 0)  # a busca pelo nome do produto tambem conta
        if vols and vol < 10:  # ninguem busca (Planejador): nao vale um artigo
            continue
        score = len(sug) + 4 * pts[it["demanda"]] + 5 * (2 - pts[it["dificuldade"]]) + 4 * math.log10((vol or 0) + 10)
        cand.append({**it, "autocomplete": len(sug), "volume": vol, "score": score})
    cand.sort(key=lambda x: -x["score"])
    novos = cand[:n]
    agora = datetime.now().isoformat(timespec="seconds")
    novas_pautas = []
    for it in novos:
        novas_pautas.append({"keyword": it["keyword"], "secondary": it["secundarias"][:4], "intent": "commercial", "article_type": "guia de compra",
                     "layout": it["layout"], "angle": (f"Review independente do produto: {it['produto']}" if unico else f"Guia de compra independente: {it['produto']}"), "why": it["porque"],
                     "priority": 100, "product_id": "", "category": "", "volume": None, "difficulty": it["dificuldade"], "cpc": None,
                     "origem": "amazon-geral" if geral else ("amazon-produto" if unico else "amazon"), "added_at": agora})
    fila = novas_pautas + fila  # guias de compra entram na FRENTE da fila
    write_json(blog.data_dir / "queue.json", fila)
    write_json(blog.data_dir / "amazon_oportunidades.json", {"em": agora, "itens": cand})
    registrar(blog.data_dir, "pautas amazon", f"{len(novos)} guias de compra adicionados a fila", blog.url, [i["keyword"] for i in novos])
    return f"{len(novos)} pautas da Amazon adicionadas: " + "; ".join(f"{i['keyword']} (demanda {i['demanda']}, dificuldade {i['dificuldade']})" for i in novos[:12])
