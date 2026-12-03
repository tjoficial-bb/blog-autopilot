"""Catalogo de ofertas de todas as redes + escolha automatica dos produtos de cada blog.

Fontes (data/ofertas/*.json, uma lista de ofertas normalizadas):
  digistore24.json  - marketplace inteiro (coletado pelo navegador logado)
  (futuro) buygoods.json, nutriprofits.json, drcash.json, terraleads.json, maxweb.json, hotmart.json

Fluxo:  pre-filtro por idioma + palavras de saude  ->  Claude classifica e escolhe
        ->  data/<blog>/produtos.json  (o pipeline usa esses produtos nos CTAs)
"""
from __future__ import annotations

import re
from typing import Any

from . import llm
from .config import DATA_DIR, Blog
from .digistore import promolink
from .storage import log, now, read_json, write_json

HEALTH_WORDS = {
    "de": r"gesund|abnehm|diät|diaet|schlank|fett|darm|verdau|schlaf|schmerz|rücken|gelenk|prostata|blase|"
          r"haut|haar|zahn|immun|vitamin|nährstoff|naehrstoff|ernährung|ernaehrung|detox|entgift|stress|angst|"
          r"panik|burnout|herz|blutdruck|blutzucker|diabet|cholesterin|tinnitus|augen|seh|leber|niere|hormon|"
          r"wechseljahr|menopause|potenz|testosteron|libido|fitness|muskel|yoga|meditation|heil|natur|"
          r"kapsel|supplement|tee|öl|moringa|kurkuma|magnesium|migräne|allergie|entzündung|arthrose|"
          r"rheuma|osteopor|zucker|keto|fasten|intervall|longevity|anti-aging|vital",
    "en": r"health|weight|fat|slim|diet|gut|digest|sleep|pain|back|joint|prostate|bladder|skin|hair|teeth|"
          r"tooth|immun|vitamin|nutrient|nutrition|detox|stress|anxiety|heart|blood pressure|blood sugar|"
          r"diabet|cholesterol|tinnitus|hearing|eye|vision|liver|kidney|hormone|menopause|testosterone|libido|"
          r"fitness|muscle|yoga|meditation|natural|supplement|capsule|tea|oil|keto|fasting|anti-aging|"
          r"neuropathy|memory|brain|energy|wellness|remed",
    "fr": r"santé|sante|poids|minceur|maigrir|régime|regime|digest|sommeil|douleur|dos|articul|prostate|"
          r"peau|cheveu|dent|immun|vitamine|nutrition|détox|detox|stress|anxiété|anxiete|coeur|cœur|tension|"
          r"glycémie|diab|cholest|acouph|yeux|vue|foie|hormone|ménopause|menopause|libido|forme|muscle|yoga|"
          r"méditation|naturel|complément|complement|gélule|thé|huile|jeûne|jeune|bien-être",
    "es": r"salud|peso|adelgaz|grasa|dieta|digest|sueño|dolor|espalda|articul|próstata|prostata|piel|cabello|"
          r"diente|inmun|vitamina|nutri|detox|estrés|estres|ansiedad|corazón|presión|azúcar|diabet|colesterol|"
          r"tinnitus|oído|ojos|vista|hígado|riñón|hormona|menopausia|libido|músculo|yoga|meditación|natural|"
          r"suplemento|cápsula|té|aceite|ayuno|bienestar|remedio",
}
EXCLUDE = r"geld|verdien|money|cash|affiliate|provision|marketing|trading|krypto|crypto|forex|business|funnel|" \
          r"tiktok|instagram|social media|amazon|dropshipping|ki-|ai-|chatgpt|poker|casino|dating|bitcoin"


def load_offers(network: str = "digistore24") -> list[dict[str, Any]]:
    data = read_json(DATA_DIR / "ofertas" / f"{network}.json", {})
    return data.get("ofertas", []) if isinstance(data, dict) else data


def prefilter(offers: list[dict[str, Any]], lang: str) -> list[dict[str, Any]]:
    health = re.compile(HEALTH_WORDS.get(lang, HEALTH_WORDS["en"]), re.I)
    bad = re.compile(EXCLUDE, re.I)
    out = []
    for o in offers:
        if o.get("lang") != lang:
            continue
        text = f"{o.get('label', '')} {o.get('type', '')}"
        if health.search(text) and not bad.search(text):
            out.append(o)
    # melhores primeiro: ganho por clique no formulario, depois conversao
    return sorted(out, key=lambda o: ((o.get("epc") or 0), (o.get("conv") or 0)), reverse=True)


SELECT_SCHEMA = {
    "type": "object",
    "properties": {
        "produtos": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "pid": {"type": "integer"},
                    "id": {"type": "string", "description": "slug curto, ex: ds-prostata-xyz"},
                    "name": {"type": "string"},
                    "nicho": {"type": "string", "description": "em portugues, ex: saude da prostata"},
                    "topics": {"type": "array", "items": {"type": "string"},
                               "description": "5-10 palavras-chave no idioma do blog que ligam artigos ao produto"},
                    "selling_points": {"type": "array", "items": {"type": "string"},
                                       "description": "2-4 pontos neutros, sem promessa de cura, no idioma do blog"},
                    "motivo": {"type": "string", "description": "por que escolheu (em portugues)"},
                    "risco": {"type": "string", "description": "alerta de compliance/qualidade (em portugues), ou vazio"},
                },
                "required": ["pid", "id", "name", "nicho", "topics", "selling_points", "motivo", "risco"],
            },
        }
    },
    "required": ["produtos"],
}


def select_for_blog(blog: Blog, limit: int = 25) -> list[dict[str, Any]]:
    offers = prefilter(load_offers(), blog.language_code)[:250]
    if not offers:
        log(blog.data_dir, "Catalogo: nenhuma oferta de saude no idioma do blog")
        return []
    compact = [{k: o.get(k) for k in ("pid", "label", "type", "vendor", "price", "comm", "conv", "cancel",
                                      "eps", "epc", "auto", "created")} for o in offers]
    prompt = f"""Escolha ate {limit} produtos da Digistore24 para o blog {blog.url}
(idioma {blog.language_code}, pais {blog.country}, nicho: saude e produtos naturais).

Criterios, em ordem:
1. Combina com um blog de saude/bem-estar e com o publico do pais.
2. Bons numeros: epc (ganho por clique no formulario) e conv (conversao) altos, cancel (cancelamento) baixo.
3. auto=true (aceita afiliado automaticamente) e um bonus.
4. Diversifique os nichos (nao 10 produtos do mesmo tema); evite produtos quase identicos.
5. Descarte o que parecer promessa medica perigosa, golpe, ou fora de saude.

Ofertas (pre-filtradas):
{compact}
"""
    result = llm.structured(prompt, SELECT_SCHEMA, model=blog.model, max_tokens=16000)
    by_pid = {o["pid"]: o for o in offers}
    chosen = []
    for p in result["produtos"]:
        o = by_pid.get(p["pid"])
        if not o:
            continue
        chosen.append({
            "id": p["id"], "name": p["name"], "network": "digistore24",
            "hoplink": promolink(o["pid"]), "tracking_param": "",
            "topics": p["topics"], "selling_points": p["selling_points"],
            "guarantee": "", "offer": "",
            "nicho": p["nicho"], "motivo": p["motivo"], "risco": p["risco"],
            "metrics": {k: o.get(k) for k in ("comm", "conv", "cancel", "eps", "epc", "auto", "price")},
            "pid": o["pid"], "selecionado_em": now(),
        })
    write_json(blog.data_dir / "produtos.json", chosen)
    log(blog.data_dir, f"Catalogo: {len(chosen)} produtos escolhidos para o blog")
    return chosen
