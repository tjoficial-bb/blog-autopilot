"""Mapa de artigos equivalentes entre os sites do brasmed (de, fr, es-MX) e hreflang no <head> de cada artigo."""
from __future__ import annotations

import html

from . import llm
from .storage import read_json, write_json
from .wordpress import WordPress

GRUPO = {"brasmed": "de", "brasmed_fr": "fr", "brasmed_mx": "es-MX", "brasmed_es": "es-ES", "brasmed_it": "it"}  # sites ainda nao criados sao ignorados (k not in blogs)
SCHEMA = {"type": "object", "properties": {"pares": {"type": "array", "items": {"type": "object", "properties": {
    "base": {"type": "integer"}, "outro": {"type": "integer"}}, "required": ["base", "outro"], "additionalProperties": False}}},
    "required": ["pares"], "additionalProperties": False}


def _posts(blog):
    try:
        ps = WordPress(blog).all_posts()
    except Exception:  # noqa: BLE001
        ps = WordPress(blog, auth=False).all_posts()
    return [{"id": p["id"], "url": p["link"], "t": html.unescape(p["title"]["rendered"])} for p in ps]


ARQ_PARES = "hreflang_pares.json"
PAREAR_NOVOS = False
SCHEMA_AUD = {"type": "object", "properties": {"errados": {"type": "array", "items": {"type": "integer"}}},
              "required": ["errados"], "additionalProperties": False}
SCHEMA2 = {"type": "object", "properties": {"pares": {"type": "array", "items": {"type": "object", "properties": {
    "alvo": {"type": "integer"}, "base": {"type": "integer"}}, "required": ["alvo", "base"], "additionalProperties": False}}},
    "required": ["pares"], "additionalProperties": False}


def _llm_ok(prompt, schema, mt):
    return llm.structured(prompt, schema, max_tokens=mt, tag="hreflang")


def mapear(blogs) -> list[dict]:
    """Casa os artigos do brasmed.de com os equivalentes dos outros idiomas. Pares ja confirmados ficam TRAVADOS em
    data/hreflang_pares.json (nunca mudam); so artigos novos ainda sem par sao avaliados, em lotes pequenos."""
    from .config import DATA_DIR
    base_k = "brasmed"
    base = _posts(blogs[base_k])
    id2i = {p["id"]: i for i, p in enumerate(base)}
    travados = read_json(DATA_DIR / ARQ_PARES, {})  # {site: {id_do_site: id_no_brasmed_de}}
    grupos = {i: {base_k: (p["id"], p["url"])} for i, p in enumerate(base)}
    for k in GRUPO:
        if k == base_k or k not in blogs:
            continue
        try:
            lst = _posts(blogs[k])
        except Exception as e:  # noqa: BLE001
            print(f"[{k}] hreflang: nao consegui ler os artigos ({str(e)[:80]})")
            continue
        fixos = {int(a): int(b) for a, b in (travados.get(k) or {}).items()}
        ids_lst = {p["id"]: j for j, p in enumerate(lst)}
        # auditoria: pares travados ainda nao verificados sao conferidos (mesmo assunto?); os errados saem e voltam a ser avaliados
        ok = {int(x) for x in (travados.get("_ok") or {}).get(k, [])}
        pend = [a for a in fixos if a in ids_lst and a not in ok and fixos[a] in id2i]
        for ini in range(0, len(pend), 20):
            lote = pend[ini:ini + 20]
            try:
                res = _llm_ok("Cada linha e um par de artigos do mesmo site em idiomas diferentes. Liste em 'errados' o numero dos pares que NAO tratam do "
                "mesmo assunto especifico (ex.: melatonina x vitamina D3 = errado). Pares corretos NAO entram.\n" +
                "\n".join(f"{n}. {lst[ids_lst[a]]['t']}  ||  {base[id2i[fixos[a]]]['t']}" for n, a in enumerate(lote)),
                SCHEMA_AUD, 800)
            except Exception as e:  # noqa: BLE001
                print(f"[{k}] hreflang: auditoria pulada ({str(e)[:70]})")
                break
            erros = {lote[n] for n in res.get("errados", []) if isinstance(n, int) and 0 <= n < len(lote)}
            for a in lote:
                if a in erros:
                    print(f"[{k}] hreflang: par errado removido: {lst[ids_lst[a]]['t'][:50]} x {base[id2i[fixos[a]]]['t'][:50]}")
                    fixos.pop(a)
                else:
                    ok.add(a)
        travados.setdefault("_ok", {})[k] = sorted(ok)
        usados_base = {b for a, b in fixos.items() if a in ids_lst}
        for a, b in fixos.items():
            if a in ids_lst and b in id2i:
                grupos[id2i[b]][k] = (lst[ids_lst[a]]["id"], lst[ids_lst[a]]["url"])
        livres_base = [i for i, p in enumerate(base) if p["id"] not in usados_base]
        alvos = [] if not PAREAR_NOVOS else [j for j, p in enumerate(lst) if p["id"] not in fixos]  # pareamento automatico desligado: errou ~80% dos pares
        for ini in range(0, len(alvos), 15):
            lote = alvos[ini:ini + 15]
            try:
                res = _llm_ok(f"Artigos em {GRUPO[k]} (ALVOS):\n" + "\n".join(f"{j}. {lst[j]['t']}" for j in lote) +
                "\n\nArtigos em alemao (BASE):\n" + "\n".join(f"{i}. {base[i]['t']}" for i in livres_base) +
                "\n\nPara cada ALVO, diga qual BASE trata do MESMO assunto especifico (e o mesmo tema, so em outro idioma). "
                "Se nao houver equivalente claro, NAO inclua o alvo. Cada BASE so pode ser usado uma vez.",
                SCHEMA2, 3000)
            except Exception as e:  # noqa: BLE001
                print(f"[{k}] hreflang: pareamento de artigos novos pulado ({str(e)[:70]})")
                break
            for par in res.get("pares", []):
                j, i = par["alvo"], par["base"]
                if j in lote and i in livres_base and i not in usados_base:
                    usados_base.add(i)
                    grupos[i][k] = (lst[j]["id"], lst[j]["url"])
                    fixos[lst[j]["id"]] = base[i]["id"]
        travados[k] = {str(a): b for a, b in fixos.items()}
    write_json(DATA_DIR / ARQ_PARES, travados)
    return [g for g in grupos.values() if len(g) > 1]


def aplicar(blogs, so_ver: bool = False) -> list[str]:
    out = []
    grupos = mapear(blogs)
    por_site: dict[str, dict] = {}
    for g in grupos:
        for k, (pid, _) in g.items():
            por_site.setdefault(k, {})[pid] = {GRUPO[o]: u for o, (_, u) in g.items() if o != k}
    write_json(blogs["brasmed"].data_dir.parent / "hreflang.json", por_site)
    for k, m in por_site.items():
        out.append(f"[{k}] {len(m)} artigos com equivalente em outro idioma")
        if so_ver:
            continue
        try:
            wp = WordPress(blogs[k])
            r = wp.session.post(f"{blogs[k].url.rstrip('/')}/wp-json/autopilot/v1/hreflang", json={"self": GRUPO[k], "mapa": m}, timeout=90)
            out.append(f"[{k}] hreflang enviado: HTTP {r.status_code} {r.text[:60]}")
            import requests
            pid = next(iter(m))
            alvo = next(p["url"] for p in _posts(blogs[k]) if str(p["id"]) == str(pid))
            h = requests.get(alvo, params={"bap": "1"}, timeout=40, headers={"User-Agent": "Mozilla/5.0"}).text
            out.append(f"[{k}] conferencia ao vivo: {alvo} -> " + ("hreflang presente" if 'hreflang="' in h else "SEM hreflang no HTML"))
        except Exception as e:  # noqa: BLE001
            out.append(f"[{k}] hreflang nao enviado: {str(e)[:80]}")
    return out
