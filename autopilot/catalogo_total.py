"""Catalogo completo SEM filtro de preco (regra do dono: volume acima de comissao).
Liga a cada blog de afiliado TODAS as ofertas AdCombo de saude do pais do blog (exceto temas sensiveis e nao-saude) em data/<blog>/produtos.json,
com nicho e topicos no idioma do site (LLM). Acao `catalogo-total [blog]`. Dr Cash, WebVork e SmartADV precisam de campanha/stream criado no painel
(feito no navegador); o que faltar aparece em data/ofertas/catalogo_pendente.json."""
from __future__ import annotations

import re
from datetime import date

from . import llm
from .config import DATA_DIR, Blog
from .storage import read_json, write_json

PAIS_DO_BLOG = {"brasmed": ["DE", "AT", "CH"], "brasmed_mx": ["MX"], "brasmed_fr": ["FR"], "brasmed_es": ["ES"], "brasmed_pl": ["PL"], "mywebsite_en": ["US"]}
EXCLUIR = re.compile(r"diabet|glyc|gluc|insulin|hypert|blood pressure|pressure|cardio|cholest|weight|diet|slim|keto|burn|fat|obes|cannabis|cbd|hemp|prostat|potency|"
                     r"enhancement|erect|penis|libido|sex|adult|betting|casino|white products|accessor|amulet|gadget|smoking|alcohol|male|men'?s", re.I)
SCHEMA = {"type": "object", "properties": {"itens": {"type": "array", "items": {"type": "object", "properties": {
    "id": {"type": "integer"}, "nome": {"type": "string", "description": "nome comercial limpo, sem pais nem COD"},
    "nicho": {"type": "string"}, "topicos": {"type": "array", "items": {"type": "string"}},
    "saude": {"type": "boolean", "description": "false se NAO for produto de saude/bem-estar para o corpo"}},
    "required": ["id", "nome", "nicho", "topicos", "saude"]}}}, "required": ["itens"]}


def _novos(blog: Blog, paises: list[str]) -> list[dict]:
    atuais = read_json(blog.data_dir / "produtos.json", [])
    ids = {str(p.get("offer_id")) for p in atuais if p.get("network") == "adcombo"} | {p["id"] for p in atuais}
    out = []
    for o in read_json(DATA_DIR / "ofertas" / "adcombo.json", {}).get("ofertas", []):
        if not set(o.get("countries", [])) & set(paises) or o.get("visibility") not in (None, "regular", "public"):
            continue
        if f"ac-{o['id']}" in ids or str(o["id"]) in ids or not o.get("url"):
            continue
        if EXCLUIR.search(" ".join(o.get("categories", [])) + " " + o["name"]) or not o.get("landing_urls"):
            continue
        out.append(o)
    return out


def ligar(blog: Blog) -> list[str]:
    paises = PAIS_DO_BLOG.get(blog.key)
    if not paises:
        return [f"{blog.key}: sem pais mapeado"]
    novos = _novos(blog, paises)
    if not novos:
        return [f"{blog.key}: nada novo ({'/'.join(paises)})"]
    d = read_json(blog.data_dir / "produtos.json", [])
    total = 0
    for i in range(0, len(novos), 25):
        lote = novos[i:i + 25]
        r = llm.structured(
            f"Site de saude e bem-estar em '{blog.language_code}' ({blog.country}). Para cada oferta de afiliado abaixo devolva: nome comercial limpo, "
            f"nicho (a dor/area, 1-2 palavras no idioma do site), 5 topicos de busca que pessoas digitam sobre essa dor (no idioma do site, sem marca) e "
            f"saude=false se nao for suplemento/creme/produto de saude do corpo (ex.: gadget, acessorio, travesseiro).\n"
            + "\n".join(f"{o['id']}: {o['name']} | {', '.join(o.get('categories', []))}" for o in lote),
            SCHEMA, tag="catalogo-total")
        por_id = {x["id"]: x for x in r["itens"]}
        for o in lote:
            x = por_id.get(o["id"])
            if not x or not x["saude"]:
                continue
            pay = (o.get("payout") or [{}])[0].get("amount")
            d.append({"id": f"ac-{o['id']}", "name": x["nome"], "network": "adcombo", "hoplink": o["url"].replace("http://erhhewrh.cc", "https://erhhewrh.cc"),
                      "tracking_param": "", "topics": x["topicos"], "selling_points": [], "guarantee": "", "offer": "", "nicho": x["nicho"],
                      "motivo": f"Oferta AdCombo {'/'.join(paises)}, payout {pay}$ (sem filtro de preco)", "risco": "Sem prometer curas; linguagem de bem-estar",
                      "offer_id": o["id"], "sales_page": "", "precisa_aprovacao": False, "selecionado_em": date.today().isoformat()})
            total += 1
    write_json(blog.data_dir / "produtos.json", d)
    return [f"{blog.key}: +{total} produtos AdCombo ({len(novos)} candidatos) | total {len(d)}"]


def rodar(blogs: dict, so: str = "") -> list[str]:
    log = []
    for k, b in blogs.items():
        if so and k != so:
            continue
        if k in PAIS_DO_BLOG:
            try:
                log += ligar(b)
            except Exception as e:  # noqa: BLE001
                log.append(f"{k}: falhou ({str(e)[:100]})")
    return log
