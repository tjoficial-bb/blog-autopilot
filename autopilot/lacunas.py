"""Lacunas de palavra-chave e perguntas longas, a partir do Search Console (gratis).

lacunas: buscas em que o Google ja mostra o site mas nenhuma pagina foi escrita para elas -> viram pautas
         (agrupadas, as de posicao 8-30 e mais impressoes na frente da fila).
perguntas: buscas longas (varias palavras, CTR baixo) em que a pagina aparece mas nao responde logo no inicio ->
           poe a pergunta como titulo H2 + resposta de 2 frases logo depois da abertura da pagina.
"""
from __future__ import annotations

import re
from datetime import datetime
from urllib.parse import urlparse

from . import keywords, llm, seo_data
from .config import Blog
from .planner import PROIBIDOS
from .storage import read_json, write_json
from .wordpress import WordPress

_STOP = {"der", "die", "das", "und", "ein", "eine", "für", "mit", "bei", "was", "wie", "the", "and", "for", "with", "what", "how",
         "los", "las", "una", "por", "para", "con", "que", "como", "les", "des", "une", "pour", "avec", "est", "jak", "czy", "nie"}


def _tk(t: str) -> set[str]:
    return {w[:5] for w in re.findall(r"[^\W_]+", keywords._norm(t)) if len(w) > 2 and w not in _STOP}


def _marca(blog: Blog) -> set[str]:
    nome = re.sub(r"[^a-z0-9]", "", (urlparse(blog.url).netloc or blog.key).lower().replace("www.", "").split(".")[0])
    return {nome[:5], blog.key.replace("_", "")[:5]}


def _dados(blog: Blog, dias: int = 90):
    svc = seo_data._gsc(write=True) or seo_data._gsc()
    prop = blog.get("gsc_property")
    if not svc or not prop:
        return None
    return seo_data._gsc_query(svc, prop, ["query", "page"], days=dias, limit=25000)


def lacunas(blog: Blog, aplicar: bool = True, topo: int = 10) -> str:
    if blog.get("tipo") == "local":
        return "site local: pulado"
    linhas = _dados(blog)
    if linhas is None:
        return "sem Search Console configurado"
    wp = WordPress(blog)
    posts = wp.all_posts()
    titulos = [(_tk(re.sub(r"<[^>]+>", " ", (p.get("title") or {}).get("rendered", "")) + " " + (p.get("slug") or "").replace("-", " ")), p["link"]) for p in posts]
    marca = _marca(blog)
    fila = read_json(blog.data_dir / "queue.json", [])
    na_fila = [_tk(q.get("keyword", "")) for q in fila]
    por_q: dict[str, dict] = {}
    for r in linhas:
        d = por_q.setdefault(r["query"], {"q": r["query"], "imp": 0, "cli": 0, "pos_x": 0.0})
        d["imp"] += r["impressoes"]
        d["cli"] += r["cliques"]
        d["pos_x"] += r["posicao"] * r["impressoes"]
    lac = []
    for d in por_q.values():
        q = d["q"]
        tk = _tk(q)
        if d["imp"] < 8 or len(tk) < 2 or (tk & marca) or PROIBIDOS.search(q):
            continue
        pos = d["pos_x"] / max(1, d["imp"])
        if pos > 50:
            continue
        melhor = max((len(tk & t) / len(tk) for t, _ in titulos), default=0)
        if melhor >= 0.6:  # ja existe artigo cujo tema e essa busca
            continue
        if any(len(tk & t) / max(1, len(tk | t)) >= 0.6 for t in na_fila):
            continue
        d["pos"] = round(pos, 1)
        lac.append(d)
    grupos: list[dict] = []
    for d in sorted(lac, key=lambda x: -x["imp"]):
        tk = _tk(d["q"])
        for g in grupos:
            if len(tk & g["tk"]) / max(1, len(tk | g["tk"])) >= 0.5:
                g["outras"].append(d["q"]); g["imp"] += d["imp"]; g["cli"] += d["cli"]
                break
        else:
            grupos.append({"principal": d["q"], "outras": [], "imp": d["imp"], "cli": d["cli"], "pos": d["pos"], "tk": tk})
    for g in grupos:
        g["prioridade"] = g["imp"] * (2 if 8 <= g["pos"] <= 30 else 1)
        del g["tk"]
    grupos.sort(key=lambda g: -g["prioridade"])
    write_json(blog.data_dir / "lacunas.json", {"atualizado": datetime.now().isoformat(timespec="seconds"), "grupos": grupos[:100]})
    novas = []
    if aplicar:
        agora = datetime.now().isoformat(timespec="seconds")
        for g in grupos[:topo]:
            novas.append({"keyword": g["principal"], "secondary": g["outras"][:4], "intent": "informational", "article_type": "guia",
                          "angle": f"Responder a busca '{g['principal']}' (Google ja mostra o site: {g['imp']} impressoes, posicao {g['pos']})",
                          "why": "Lacuna no Search Console", "priority": 100, "product_id": "", "category": "", "volume": g["imp"],
                          "difficulty": None, "origem": "lacuna_gsc", "added_at": agora})
        write_json(blog.data_dir / "queue.json", novas + fila)
    return f"{len(grupos)} lacunas; {len(novas)} pautas na frente da fila"


def pautas_volume(blog: Blog, aplicar: bool = True, topo: int = 8, minimo: int = 1000) -> str:
    """Buscas de alto volume (Planejador de Palavras-chave) sem artigo viram pautas na frente da fila."""
    vol = read_json(blog.data_dir / "volumes_google.json", {}).get("palavras") or {}
    if not vol or blog.get("tipo") == "local":
        return "sem volumes"
    wp = WordPress(blog)
    titulos = [_tk(re.sub(r"<[^>]+>", " ", (p.get("title") or {}).get("rendered", "")) + " " + (p.get("slug") or "").replace("-", " ")) for p in wp.all_posts()]
    marca = _marca(blog)
    fila = read_json(blog.data_dir / "queue.json", [])
    na_fila = [_tk(q.get("keyword", "")) for q in fila]
    cand = []
    for q, d in vol.items():
        v = d.get("vol", 0)
        tk = _tk(q)
        if v < minimo or len(tk) < 2 or (tk & marca) or PROIBIDOS.search(q) or len(q.split()) > 9:
            continue
        if max((len(tk & t) / len(tk) for t in titulos), default=0) >= 0.6:
            continue
        if any(len(tk & t) / max(1, len(tk | t)) >= 0.6 for t in na_fila):
            continue
        cand.append((v, q, tk))
    cand.sort(reverse=True)
    esc: list = []
    for v, q, tk in cand:
        if any(len(tk & t) / max(1, len(tk | t)) >= 0.5 for _, _, t in esc):
            continue
        esc.append((v, q, tk))
        if len(esc) >= topo:
            break
    if aplicar and esc:
        agora = datetime.now().isoformat(timespec="seconds")
        novas = [{"keyword": q, "secondary": [], "intent": "informational", "article_type": "guia",
                  "angle": f"Busca com {v} pesquisas/mes no Google (Planejador de Palavras-chave) e o site ainda nao tem artigo sobre isso",
                  "why": "Volume Google Ads", "priority": 100, "product_id": "", "category": "", "volume": v,
                  "difficulty": None, "origem": "volume_google", "added_at": agora} for v, q, _ in esc]
        write_json(blog.data_dir / "queue.json", novas + fila)
    return f"{len(cand)} candidatas; {len(esc)} pautas: " + "; ".join(f"{q} ({v})" for v, q, _ in esc)


SCHEMA = {"type": "object", "properties": {
    "pular": {"type": "boolean"}, "titulo": {"type": "string"}, "resposta": {"type": "string"}},
    "required": ["pular", "titulo", "resposta"], "additionalProperties": False}


def perguntas(blog: Blog, aplicar: bool = True, maximo: int = 10, palavras: int = 6, forcar: bool = False) -> str:
    if blog.get("tipo") == "local":
        return "site local: pulado"
    linhas = _dados(blog, 90)
    if linhas is None:
        return "sem Search Console configurado"
    arq = blog.data_dir / "perguntas.json"
    feito = read_json(arq, {"itens": []})
    ja = {x["q"] for x in feito["itens"]}
    vols = read_json(blog.data_dir / "volumes_google.json", {}).get("palavras", {}) if forcar else {}
    if forcar:  # buscas grandes (volume do Planejador do Google) em que o site aparece fora do top 10
        cand = [r for r in linhas if vols.get(r["query"], {}).get("vol", 0) >= 5000 and r["posicao"] > 10 and r["query"] not in ja
                and not PROIBIDOS.search(r["query"])]
    else:
        cand = [r for r in linhas if len(r["query"].split()) >= palavras and r["impressoes"] >= 5 and r["ctr"] < 1 and r["posicao"] <= 50
                and r["query"] not in ja and not PROIBIDOS.search(r["query"])]
    cand.sort(key=lambda r: (0 if 8 <= r["posicao"] <= 15 else 1, -r["impressoes"]))
    wp = WordPress(blog)
    por_link = {p["link"].rstrip("/"): p for p in wp.all_posts()}
    feitos = 0
    usadas: dict[str, int] = {}
    for r in cand:
        if feitos >= maximo:
            break
        link = r["page"].rstrip("/")
        p = por_link.get(link)
        if not p or usadas.get(link, 0) >= (2 if forcar else 1):
            print(f"  sem pagina publicada para '{r['query']}' ({link[-50:]})" if not p else f"  pagina ja recebeu o maximo: {link[-50:]}")
            continue
        try:
            raw = wp.get_post(p["id"])["content"]["raw"]
            if "bap-pq" in raw and keywords._norm(r["query"]) in keywords._norm(raw):
                print(f"  '{r['query']}' ja respondida na pagina")
                continue
            texto = re.sub(r"<[^>]+>", " ", raw)
            texto = re.sub(r"\s+", " ", texto)[:3500]
            out = llm.structured(
                f"Busca real do Google: \"{r['query']}\".\nTexto da pagina que aparece para ela:\n{texto}\n\n"
                "Escreva (no idioma da busca) um titulo H2 que seja a pergunta/busca, ajustada so para ficar uma frase natural, e uma resposta direta de "
                "NO MAXIMO 2 frases, usando SOMENTE fatos que estao no texto da pagina. Linguagem de bem-estar, sem prometer cura nem diagnostico. "
                f"IDIOMA OBRIGATORIO: tudo (titulo e resposta) em {blog.language_code}, o mesmo idioma da pagina, nunca em portugues se a pagina nao for em portugues. "
                "Escreva na voz do proprio artigo: NUNCA diga 'laut Text', 'laut der Seite', 'o texto explica', 'the article says' ou similar. "
                "Se a pagina nao traz a resposta com seguranca ou a busca nao e algo que a pagina deve responder, pular=true.",
                SCHEMA, model=blog.model, max_tokens=700, tag="perguntas")
        except Exception as e:  # noqa: BLE001
            print(f"  {link}: pulado ({str(e)[:70]})")
            continue
        item = {"q": r["query"], "pagina": link, "imp": r["impressoes"], "pos": r["posicao"], "feito": False}
        if not out["pular"] and out["titulo"].strip() and out["resposta"].strip():
            item.update({"titulo": out["titulo"].strip(), "resposta": out["resposta"].strip()})
            if aplicar:
                from html import escape
                bloco = f'<h2 class="bap-pq">{escape(item["titulo"])}</h2><p>{escape(item["resposta"])}</p>'
                pos_p = [m.end() for m in re.finditer(r"</p>", raw)]
                alvo_p = pos_p[min(len(pos_p) - 1, 2 * usadas.get(link, 0))] if pos_p else -1
                n = 1 if alvo_p >= 0 else 0
                novo = raw[:alvo_p] + bloco + raw[alvo_p:] if n else raw
                if n:
                    wp.update_post(p["id"], {"content": novo})
                    item["feito"] = True
                    usadas[link] = usadas.get(link, 0) + 1
                    feitos += 1
        feito["itens"].append(item)
    write_json(arq, feito)
    if aplicar and feitos:
        try:
            wp.session.post(f"{blog.url}/wp-json/autopilot/v1/purge", timeout=60)
        except Exception:  # noqa: BLE001
            pass
    return f"{len(cand)} perguntas candidatas; {feitos} paginas atualizadas"


def desfazer(blog: Blog) -> str:
    """Tira todos os blocos H2+resposta que o robo colocou (class bap-pq) e zera perguntas.json, para refazer."""
    wp = WordPress(blog)
    n = 0
    for p in wp.all_posts():
        if "bap-pq" not in (p.get("content") or {}).get("rendered", ""):
            continue
        raw = wp.get_post(p["id"])["content"]["raw"]
        novo = re.sub(r'<h2 class="bap-pq">.*?</h2>\s*<p>.*?</p>', "", raw, flags=re.S)
        if novo != raw:
            wp.update_post(p["id"], {"content": novo})
            n += 1
    write_json(blog.data_dir / "perguntas.json", {"itens": []})
    return f"{n} paginas voltaram ao original"
