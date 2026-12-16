"""Inteligencia de funil por DOR/NICHO (regra do dono, vale para todos os sites atuais e futuros).

Principio: o artigo nasce da dor ou do problema que o produto resolve e da DEMANDA REAL do Google, nao do produto.
Um produto (ex.: Fungokiller, que trata fungos) abre um NICHO (fungos) com dezenas de assuntos:
  TOPO   - o que e, causas, sintomas, como surge, contagia, fotos, mitos         (busca informativa, volume alto)
  MEIO   - prevencao, cuidados, habitos, alimentacao, quando procurar medico,
           opcoes e comparativos de abordagens                                    (o leitor ja quer resolver)
  FUNDO  - melhor produto, opiniones, precio, donde comprar, funciona            (so 1 a 2 por produto)
O produto aparece como SOLUCAO no ponto certo do texto (bloco/CTA contextual), nunca como unico assunto.
Para cada nicho: sementes da dor -> Planejador de Palavras do Google (volume real) -> LLM classifica etapa e assunto
-> escolhe um conjunto equilibrado e sem canibalizar -> entra na frente da fila com `origem: funil`.
Roda sozinho quando a fila de um blog de afiliado acaba (run.py diario) e pelo painel/Actions: `funil <blog>`."""
from __future__ import annotations

import re
from datetime import datetime, timedelta

from . import google_ads, keywords, llm
from .config import Blog
from .mercados import PAISES
from .planner import PROIBIDOS, _tokens
from .storage import read_json, write_json

# quantas pautas por etapa e por nicho (rodada); o mix privilegia topo e meio, onde esta a maior parte das buscas
MIX = {"topo": 7, "meio": 4, "fundo": 2}
VOLUME_MIN = 50
# nichos sensiveis: so medimos demanda, nunca entram na fila automatica (regra do dono)
SENSIVEL = re.compile(r"pr[oó]stat|diabet|glic|glyc|hiper|hypert|presi[oó]n|pressure|blutdruck|colester|cholest|adelgaz|peso|weight|slim|diet|"
                      r"abnehm|cannabis|cbd|potenc|erec|[ée]rection|testost|impot|masculin|libido|hombre|\bmen\b|insulin|sobrepeso|"
                      r"minceur|maigr|amincis|poids|diab[eè]te|glyc[eé]mie|tension art|cholest[eé]rol|odchud|cukrzyc|ci[śs]nieni|nadci[śs]n|"
                      r"schlank|blutzucker|bluthochdruck|[üu]bergewicht|obesidad|tensi[óo]n alta", re.I)

SCHEMA_SEMENTES = {"type": "object", "properties": {"sementes": {"type": "array", "items": {"type": "string"}}}, "required": ["sementes"]}
SCHEMA_CLASSE = {"type": "object", "properties": {"itens": {"type": "array", "items": {"type": "object", "properties": {
    "i": {"type": "integer"}, "etapa": {"type": "string", "enum": ["topo", "meio", "fundo", "descartar"]},
    "assunto": {"type": "string", "description": "subtema curto em portugues (ex.: causas, prevencao, habitos, alimentacao, comparativo)"}},
    "required": ["i", "etapa", "assunto"]}}}, "required": ["itens"]}


def nichos(blog: Blog) -> dict[str, list]:
    """Agrupa os produtos do blog por nicho/dor (campo `nicho`); o produto que mais paga vira o preferido do grupo."""
    g: dict[str, list] = {}
    for p in blog.products:
        n = (getattr(p, "nicho", "") or (p.topics[0] if p.topics else "")).strip().lower()
        if n:
            g.setdefault(n, []).append(p)
    return g


def _sementes(blog: Blog, nicho: str, prods: list) -> list[str]:
    lang = blog.language_code
    topics = list(dict.fromkeys(t for p in prods for t in p.topics))[:12]
    r = llm.structured(
        f"Nicho/dor de saude e bem-estar: '{nicho}'. Mercado: {blog.country}, idioma '{lang}'. Topicos ja ligados aos produtos: {topics}.\n"
        "Liste 12 buscas curtas (2 a 4 palavras) que pessoas reais digitam no Google sobre ESSA DOR e seus assuntos vizinhos: "
        "o que e, causas, sintomas, como evitar, cuidados, habitos, alimentos, mitos, quando ir ao medico, comparativos de abordagens, "
        "melhor produto/opinioes/preco. NAO use marcas de produto nem nomes de remedios com receita. Escreva no idioma do mercado.",
        SCHEMA_SEMENTES, tag="funil-sementes")
    return [s.strip() for s in r["sementes"] if s.strip()][:12]


def _classificar(blog: Blog, nicho: str, cand: list[dict]) -> list[dict]:
    lista = "\n".join(f"{i}. {c['keyword']} ({c['volume']}/mes)" for i, c in enumerate(cand))
    r = llm.structured(
        f"Nicho/dor: '{nicho}'. Classifique cada busca do Google ({blog.country}, '{blog.language_code}') pela etapa do funil:\n"
        "topo = informativa sobre o problema (o que e, causas, sintomas, fotos, contagio, mitos); "
        "meio = o leitor quer resolver (prevencao, cuidados, habitos, alimentacao, remedios caseiros x produtos, quando ir ao medico, comparativos); "
        "fundo = intencao de compra (melhor X, opinioes, precio, donde comprar, funciona). "
        "Use 'descartar' para o que nao tem a ver com a dor, marcas/farmacos com receita, diabetes, pressao alta, emagrecimento, "
        "colesterol, CBD, ou que ja e a mesma busca de outra (mantenha so a de maior volume).\n" + lista,
        SCHEMA_CLASSE, tag="funil-classe")
    out = []
    for x in r["itens"]:
        if 0 <= x["i"] < len(cand) and x["etapa"] != "descartar":
            out.append({**cand[x["i"]], "etapa": x["etapa"], "assunto": x["assunto"]})
    return out


def _angulo(etapa: str, nicho: str, prod_nome: str, kw: str) -> str:
    base = {"topo": f"Artigo informativo centrado na DOR e na busca '{kw}' (nicho {nicho}): responda a duvida completa; produto so como opcao no fim, sem foco nele.",
            "meio": f"Guia pratico para quem ja quer resolver '{kw}' (nicho {nicho}): habitos, cuidados e opcoes; mencione {prod_nome} como uma das solucoes, no ponto certo do texto.",
            "fundo": f"Analise independente e honesta para quem decide comprar ('{kw}', nicho {nicho}): criterios, o que esperar, comparativo e {prod_nome} como opcao."}[etapa]
    return base + " Linguagem de bem-estar, sem promessa de cura."


def planejar(blog: Blog, por_nicho: bool = True, max_nichos: int = 15) -> list[str]:
    """Gera pautas de funil para cada nicho do blog e poe na FRENTE da fila. Devolve o log."""
    log: list[str] = []
    lang = PAISES.get(blog.country, blog.language_code)
    fila = [q for q in read_json(blog.data_dir / "queue.json", []) if isinstance(q, dict)]
    hist = read_json(blog.data_dir / "history.json", [])
    ja = {keywords._norm(q.get("keyword", "")) for q in fila + hist if isinstance(q, dict)}
    toks_ja = [_tokens(q.get("keyword", "")) for q in fila + hist if isinstance(q, dict)]
    agora = datetime.now().isoformat(timespec="seconds")
    novas: list[dict] = []
    feitos = read_json(blog.data_dir / "funil.json", {})
    for nicho, prods in list(nichos(blog).items())[:max_nichos]:
        if SENSIVEL.search(nicho) or SENSIVEL.search(" ".join(prods[0].topics[:2])):
            log.append(f"{nicho}: sensivel, fora da fila automatica")
            continue
        try:
            if datetime.now() - datetime.fromisoformat(feitos.get(nicho, "2000-01-01")) < timedelta(days=30):
                log.append(f"{nicho}: ja planejado nos ultimos 30 dias")
                continue
        except ValueError:
            pass
        try:
            sem = _sementes(blog, nicho, prods)
            ideias = google_ads.keyword_ideas(sem, blog.country, lang, limit=300)
        except Exception as e:  # noqa: BLE001
            log.append(f"{nicho}: sem dados de demanda ({str(e)[:70]})")
            continue
        cand = [i for i in ideias if i["volume"] >= VOLUME_MIN and not PROIBIDOS.search(i["keyword"])
                and keywords._norm(i["keyword"]) not in ja and not keywords.local_excluido(blog, i["keyword"])][:120]
        if not cand:
            log.append(f"{nicho}: nenhuma busca nova com volume")
            continue
        cls = _classificar(blog, nicho, cand)
        rod = 0
        cont = {"topo": 0, "meio": 0, "fundo": 0}
        usados: list[set] = []
        for c in sorted(cls, key=lambda c: -c["volume"]):
            e = c["etapa"]
            if cont[e] >= MIX[e]:
                continue
            tk = _tokens(c["keyword"])
            if any(len(tk & t) / max(1, len(tk | t)) >= 0.5 for t in usados + toks_ja):
                continue
            usados.append(tk)
            cont[e] += 1
            prod = prods[rod % len(prods)]   # reveza os produtos do nicho entre as pautas
            rod += 1
            novas.append({"keyword": c["keyword"], "secondary": [], "intent": "commercial" if e == "fundo" else "informational",
                          "article_type": "review" if e == "fundo" else "guia", "layout": "",
                          "angle": _angulo(e, nicho, prod.name, c["keyword"]),
                          "why": f"Funil {e} ({c['assunto']}): {c['volume']} buscas/mes; nicho {nicho}",
                          "priority": {"topo": 90, "meio": 91, "fundo": 92}[e], "product_id": prod.id, "category": "",
                          "volume": c["volume"], "difficulty": None, "cpc": c.get("cpc"), "funil": e, "assunto": c["assunto"],
                          "origem": "funil", "added_at": agora})
        feitos[nicho] = agora
        log.append(f"{nicho}: {cont['topo']} topo, {cont['meio']} meio, {cont['fundo']} fundo (de {len(cand)} buscas com demanda)")
    if novas:
        # intercala as etapas para o blog nao publicar so topo ou so fundo em sequencia
        ordem = {"topo": 0, "meio": 1, "fundo": 2}
        novas.sort(key=lambda q: (ordem[q["funil"]], -q["volume"]))
        mix = [x for trio in zip(*[[q for q in novas if q["funil"] == e] for e in ("topo", "meio", "fundo")]) for x in trio]
        mix += [q for q in novas if q not in mix]
        write_json(blog.data_dir / "queue.json", mix + [q for q in fila if q.get("origem") != "funil" or q["keyword"] not in {n["keyword"] for n in mix}])
    write_json(blog.data_dir / "funil.json", feitos)
    log.append(f"[{blog.key}] {len(novas)} pautas de funil na frente da fila")
    return log


def bloco_prompt(item: dict) -> str:
    """Instrucao extra para o redator, conforme a etapa do funil (vazio se a pauta nao veio do funil)."""
    e = item.get("funil")
    if not e:
        return ""
    regra = {"topo": "ETAPA TOPO: o leitor ainda quer ENTENDER o problema. Foque 100% na dor e na busca; o produto aparece so como opcao discreta perto do fim.",
             "meio": "ETAPA MEIO: o leitor quer RESOLVER. Entregue passos, habitos e criterios; apresente o produto como uma das solucoes, em um bloco contextual no meio do texto e no fim.",
             "fundo": "ETAPA FUNDO: o leitor vai DECIDIR. Analise honesta, o que esperar, para quem serve e para quem nao; o produto e o destaque, com CTA claro."}[e]
    return f"\nESTRATEGIA DE FUNIL (regra do dono): {regra}\nO artigo responde a busca do Google, nao e propaganda do produto. Assunto: {item.get('assunto', '')}.\n"
