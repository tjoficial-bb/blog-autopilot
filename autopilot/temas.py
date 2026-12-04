"""Mapa de temas de cada site: o nucleo, os temas vizinhos que fazem sentido e os proibidos.

Ideia: o site nao fica preso so ao nucleo (ex.: saude), mas tambem nao pula para assuntos sem relacao
(ex.: um site de saude falando de investimentos). Cada tema vizinho tem uma distancia:
  1 = colado no nucleo (ex.: sono, pele, alimentacao)   2 = vizinho (ex.: fitness em casa, cuidados com idosos)
  3 = longe demais (nao entra)

data/<blog>/temas.json:
  {"nucleo": "...", "proibidos": [...], "propostas": [{categoria, descricao, distancia, por_que, seeds, buscas,
   produtos, status: proposta|ativo|recusado}]}
Quando um tema e ativado, ele entra em nichos.json e a acao 'expandir' pesquisa as buscas e poe as pautas na fila.
"""
from __future__ import annotations

from datetime import datetime
from typing import Any

from . import llm
from .storage import log, read_json, registrar, write_json

# Vale para todos os sites de conteudo (info e marketplace)
PROIBIDOS_PADRAO = [
    "financas, investimentos, previdencia, emprestimos, cartao de credito, ganhar dinheiro",
    "criptomoedas e apostas",
    "politica e religiao",
    "conteudo adulto e potencia sexual",
    "armas, drogas e medicamentos com receita para compra",
    "assuntos sem relacao com o publico do site (carros, tecnologia, games, viagens)",
]
# palavras que denunciam tema proibido (usado para limpar fila e filtrar pautas)
_RUIDO = ("afore", "retiro", "pension", "dinero", "money", "credit", "kredit", "prestamo", "crypto", "krypto",
          "bitcoin", "invest", "aktie", "casino", "apuesta", "wette", "manifesting money")

SCHEMA = {
    "type": "object",
    "properties": {
        "nucleo": {"type": "string", "description": "o tema central do site, em portugues, 1 frase"},
        "temas": {"type": "array", "items": {"type": "object", "properties": {
            "categoria": {"type": "string", "description": "nome da categoria no IDIOMA DO SITE, curto (vira categoria do WordPress)"},
            "descricao": {"type": "string", "description": "1 frase no idioma do site: o que a categoria cobre"},
            "distancia": {"type": "integer", "description": "1 colado no nucleo, 2 vizinho, 3 longe demais"},
            "por_que": {"type": "string", "description": "em portugues: por que o mesmo leitor se interessa"},
            "seeds": {"type": "array", "items": {"type": "string"}, "description": "5 buscas reais no idioma do site"},
            "produtos": {"type": "string", "description": "em portugues: que tipo de produto de afiliado vende aqui e em que rede"},
        }, "required": ["categoria", "descricao", "distancia", "por_que", "seeds", "produtos"]}},
    },
    "required": ["nucleo", "temas"],
}


def _ofertas_resumo(blog) -> str:
    """Categorias de produto que ja existem nas redes para o pais do site (para sugerir temas que vendem)."""
    partes = []
    dc = read_json(blog.data_dir.parent / "ofertas" / "drcash.json", {})
    cats = sorted({o.get("categoria") for o in (dc.get("paises") or {}).get(blog.country.upper(), []) if not o.get("evitar")})
    if cats:
        partes.append("Dr.Cash (produtos fisicos, pagamento na entrega): " + ", ".join(c for c in cats if c))
    ds = read_json(blog.data_dir.parent / "ofertas" / "digistore24.json", {})
    lista = ds if isinstance(ds, list) else (ds.get("produtos") or ds.get("items") or [])
    cats = sorted({str(p.get("categoria") or p.get("category") or "") for p in lista if isinstance(p, dict)} - {""})
    if cats:
        partes.append("Digistore24 (cursos e produtos digitais): " + ", ".join(cats[:40]))
    aw = read_json(blog.data_dir.parent / "ofertas" / "awin_programas.json", {})
    progs = aw if isinstance(aw, list) else aw.get("programas") or []
    if progs:
        partes.append("Awin (lojas aprovadas): " + ", ".join(str(p.get("nome") or p.get("name")) for p in progs[:30]))
    return "\n".join(partes) or "(catalogos ainda nao baixados)"


def propor(blog, n: int = 12) -> dict[str, Any]:
    arq = blog.data_dir / "temas.json"
    atual = read_json(arq, {})
    nichos = read_json(blog.data_dir / "nichos.json", [])
    perfil = read_json(blog.data_dir / "profile.json", {})
    prods = read_json(blog.data_dir / "produtos.json", [])
    ja = [x.get("categoria") for x in nichos] + [p.get("categoria") for p in atual.get("propostas", [])]
    proibidos = atual.get("proibidos") or PROIBIDOS_PADRAO
    prompt = (
        f"Site {blog.url}, idioma {blog.language_code}, pais {blog.country}.\n"
        f"Resumo: {perfil.get('niche_summary', '')}\nPublico: {perfil.get('audience', '')}\n"
        f"Produtos de afiliado: {', '.join(p.get('name', '') + ' (' + str(p.get('nicho', '')) + ')' for p in prods[:40])}\n"
        f"Categorias que o site ja tem ou ja avaliou (nao repita): {', '.join(c for c in ja if c)}\n\n"
        f"Ofertas que existem nas redes para este pais:\n{_ofertas_resumo(blog)}\n\n"
        f"PROIBIDO (nunca sugira): {'; '.join(proibidos)}.\n\n"
        f"Sugira {n} categorias NOVAS para o site crescer alem do nucleo, sem perder a identidade: temas que o MESMO "
        "leitor tambem procura (ex.: num site de saude: sono, pele, alimentacao, exercicio em casa, cuidados com "
        "idosos, casa saudavel, bem-estar emocional). Prefira temas com muita busca e com produto de afiliado "
        "para vender. Distancia 1 = colado no nucleo, 2 = vizinho ainda natural. Se precisar citar algo que ficou "
        "longe demais, use distancia 3. As seeds devem ser buscas reais e informativas no idioma do site."
    )
    r = llm.structured(prompt, SCHEMA, model="claude-sonnet-5-5", max_tokens=8000, tag="temas-propor")
    novos = [t for t in r.get("temas", []) if 1 <= int(t.get("distancia") or 3) <= 2
             and not any(w in (t["categoria"] + " " + " ".join(t["seeds"])).lower() for w in _RUIDO)]
    # buscas por mes das sementes (DataForSEO), para ordenar
    try:
        from . import dataforseo
        if dataforseo.enabled():
            vol = dataforseo.search_volume([s for t in novos for s in t["seeds"]], blog.country, blog.language_code)
            for t in novos:
                t["buscas"] = sum(vol.get(s, 0) or 0 for s in t["seeds"])
    except Exception as e:  # noqa: BLE001
        log(blog.data_dir, f"temas: volumes {e}")
    agora = datetime.now().isoformat(timespec="seconds")
    props = atual.get("propostas", [])
    for t in novos:
        props.append({**t, "status": "proposta", "sugerido": agora})
    res = {"nucleo": r.get("nucleo") or atual.get("nucleo", ""), "proibidos": proibidos, "atualizado": agora, "propostas": props}
    write_json(arq, res)
    registrar(blog.data_dir, "temas vizinhos", f"{len(novos)} temas novos sugeridos para o site crescer", blog.url,
              [f"{t['categoria']} (distancia {t['distancia']}, {t.get('buscas', '?')} buscas)" for t in novos])
    return res


def decidir(blog, categorias: list[str], status: str, automatico: bool = False) -> list[str]:
    """Ativa (vai para nichos.json -> expandir poe pautas na fila) ou recusa temas sugeridos."""
    arq = blog.data_dir / "temas.json"
    t = read_json(arq, {})
    nichos = read_json(blog.data_dir / "nichos.json", [])
    feitos = []
    alvo = {c.strip().lower() for c in categorias if c.strip()}
    for p in t.get("propostas", []):
        if p["categoria"].lower() not in alvo:
            continue
        p["status"] = status
        p["automatico"] = automatico
        p["decidido"] = datetime.now().isoformat(timespec="seconds")
        feitos.append(p["categoria"])
        if status == "ativo" and not any(n.get("categoria", "").lower() == p["categoria"].lower() for n in nichos):
            nichos.append({"categoria": p["categoria"], "descricao": p.get("descricao", ""), "seeds": p["seeds"], "n": 8, "feito": False})
    if status == "recusado" and feitos:
        # retirar: some a categoria dos temas ativos e as pautas dela que ainda nao foram escritas saem da fila
        alvo_n = {f.lower() for f in feitos}
        pautas = {k.lower() for n in nichos if n.get("categoria", "").lower() in alvo_n for k in n.get("pautas", [])}
        nichos = [n for n in nichos if n.get("categoria", "").lower() not in alvo_n]
        q = read_json(blog.data_dir / "queue.json", [])
        write_json(blog.data_dir / "queue.json", [x for x in q if str(x.get("keyword", "")).lower() not in pautas])
    write_json(arq, t)
    write_json(blog.data_dir / "nichos.json", nichos)
    return feitos


def permitido(blog, keyword: str) -> bool:
    """Falso se a busca cai num tema proibido ou recusado (usado para limpar a fila e filtrar pautas)."""
    k = keyword.lower()
    if any(w in k for w in _RUIDO):
        return False
    t = read_json(blog.data_dir / "temas.json", {})
    recusados = [p for p in t.get("propostas", []) if p.get("status") == "recusado"]
    return not any(s.lower() == k for p in recusados for s in p.get("seeds", []))


def limpar_fila(blog) -> list[str]:
    """Tira da fila as pautas que caem em tema proibido (ex.: aposentadoria num site de saude)."""
    q = read_json(blog.data_dir / "queue.json", [])
    fora = [x["keyword"] for x in q if not permitido(blog, x.get("keyword", ""))]
    if fora:
        write_json(blog.data_dir / "queue.json", [x for x in q if permitido(blog, x.get("keyword", ""))])
        registrar(blog.data_dir, "fila limpa", f"{len(fora)} pautas fora do tema do site saíram da fila", blog.url, fora)
    return fora


def texto_para_filtro(blog) -> str:
    """Trecho para os prompts que escolhem pautas (concorrencia etc.)."""
    t = read_json(blog.data_dir / "temas.json", {})
    ativos = [p["categoria"] for p in t.get("propostas", []) if p.get("status") == "ativo"]
    ativos += [n.get("categoria") for n in read_json(blog.data_dir / "nichos.json", []) if n.get("categoria")]
    return (f"Temas vizinhos aceitos neste site: {', '.join(dict.fromkeys(a for a in ativos if a))}. "
            f"Proibido: {'; '.join(t.get('proibidos') or PROIBIDOS_PADRAO)}.")
