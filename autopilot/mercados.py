"""Comparacao de paises E de temas para novos sites de afiliado (saude e nichos vizinhos; sem financas/cripto/adulto).
Para cada pais: volume por tema, CPC e quantos sites grandes ocupam o topo do Google.
Saida: data/mercados/<PAIS>.json, data/mercados/resumo.json (pais) e data/mercados/temas.json (melhores combinacoes pais x tema)."""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from datetime import date

from . import dataforseo, llm
from .adulto import _grande
from .config import DATA_DIR
from .storage import read_json, write_json

dataforseo.LOCATIONS.update({"CA": 2124, "AU": 2036, "IT": 2380, "PL": 2616, "NL": 2528, "PT": 2620, "RO": 2642, "HU": 2348, "GR": 2300, "CO": 2170, "PE": 2604})
PAISES = {"DE": "de", "AT": "de", "CH": "de", "MX": "es", "US": "en", "GB": "en", "CA": "en", "AU": "en", "BR": "pt", "PT": "pt", "ES": "es", "FR": "fr", "IT": "it", "PL": "pl", "NL": "nl", "RO": "ro", "HU": "hu", "GR": "el", "CO": "es", "PE": "es"}

# tema -> 3 sementes em ingles (traduzidas uma vez por idioma e guardadas)
TEMAS = {
    "prostata": ["prostate health supplement", "enlarged prostate remedies", "frequent urination at night"],
    "glicemia": ["blood sugar support", "lower blood sugar naturally", "prediabetes diet"],
    "articulacoes": ["joint pain relief", "arthritis natural remedies", "knee pain exercises"],
    "zumbido-audicao": ["tinnitus relief", "hearing loss remedies", "ringing in ears"],
    "emagrecer": ["weight loss supplement", "how to lose belly fat", "lose weight after 50"],
    "sono": ["natural sleep aid", "how to fall asleep fast", "insomnia remedies"],
    "visao": ["eye health supplement", "improve eyesight naturally", "dry eyes treatment"],
    "queda-cabelo": ["hair loss treatment", "hair regrowth natural", "thinning hair men"],
    "pele-antiidade": ["anti aging skincare", "wrinkle cream that works", "dark spots removal"],
    "memoria": ["memory supplement", "brain fog remedies", "prevent dementia naturally"],
    "circulacao-varizes": ["varicose veins treatment", "poor circulation legs", "swollen feet remedies"],
    "digestao": ["gut health probiotic", "bloating remedies", "acid reflux natural remedies"],
    "dor-nas-costas": ["lower back pain relief", "sciatica exercises", "posture corrector"],
    "caes": ["dog training course", "stop dog barking", "puppy training tips"],
    "gatos": ["cat behavior problems", "cat health care", "stop cat scratching furniture"],
    "jardim-plantas": ["vegetable gardening for beginners", "houseplant care", "grow fruit trees at home"],
    "diy-casa": ["home repair diy", "woodworking plans", "build a shed plans"],
    "sobrevivencia": ["survival skills", "emergency food storage", "off grid living"],
    "idiomas-cursos": ["learn english online course", "learn guitar online", "learn to draw"],
    "relacionamento": ["save my marriage", "how to get ex back", "dating advice for men"],
    "bebes-pais": ["baby sleep training", "toddler tantrums", "potty training"],
    "treino-casa": ["home workout plan", "yoga for beginners", "build muscle after 40"],
    "culinaria-dieta": ["keto diet recipes", "mediterranean diet plan", "air fryer recipes"],
    "idosos": ["senior care at home", "balance exercises for seniors", "mobility aids for elderly"],
    "pragas-casa": ["get rid of ants", "bed bugs treatment", "mice in house"],
    "energia-casa": ["save electricity at home", "solar panels for home", "reduce energy bill"],
    # categorias do WebVork e das outras redes (saude/beleza). "sensivel": so medimos a demanda; o texto segue a regra de bem-estar, sem promessa de cura
    "hipertensao": ["how to lower blood pressure naturally", "high blood pressure symptoms", "blood pressure supplement"],
    "psoriase": ["psoriasis treatment", "psoriasis natural remedies", "scalp psoriasis"],
    "saude-mulher": ["menopause symptoms relief", "hot flashes remedies", "womens health supplement"],
    "saude-homem": ["low energy in men", "mens health supplement", "testosterone support naturally"],
    "parasitas": ["parasite cleanse", "intestinal parasites symptoms", "worms in humans"],
    "cistite-bexiga": ["bladder infection remedies", "cystitis symptoms", "overactive bladder"],
    "hemorroidas": ["hemorrhoids treatment", "hemorrhoid cream", "how to relieve hemorrhoids"],
    "fungo-unhas": ["toenail fungus treatment", "nail fungus remedies", "athletes foot treatment"],
    "imunidade": ["boost immune system naturally", "immune support supplement", "vitamins for immunity"],
    "colesterol": ["lower cholesterol naturally", "cholesterol supplement", "high cholesterol diet"],
    "acne": ["acne treatment", "how to get rid of acne", "acne scars removal"],
    "figado-rins": ["liver detox supplement", "fatty liver diet", "kidney health supplement"],
}
SENSIVEIS = {"hipertensao", "glicemia", "emagrecer", "colesterol", "saude-homem"}


def _sementes(lang: str) -> dict:
    arq = DATA_DIR / "mercados" / f"sementes-{lang}.json"
    ja = read_json(arq, {})
    if lang == "en":
        return TEMAS
    falta = {k: v for k, v in TEMAS.items() if k not in ja}
    if not falta:
        return ja
    schema = {"type": "object", "properties": {"temas": {"type": "array", "items": {"type": "object", "properties": {
        "id": {"type": "string"}, "sementes": {"type": "array", "items": {"type": "string"}}},
        "required": ["id", "sementes"], "additionalProperties": False}}}, "required": ["temas"], "additionalProperties": False}
    for ini in range(0, len(falta), 12):
        lote = dict(list(falta.items())[ini:ini + 12])
        r = llm.structured("Traduza as buscas abaixo para o idioma '" + lang + "' como um nativo digitaria no Google (nao literal; "
                           "use o termo mais buscado). Mantenha o id e 3 buscas por tema.\n" +
                           "\n".join(f"{k}: {'; '.join(v)}" for k, v in lote.items()), schema, max_tokens=6000, tag="mercados")
        for t in r["temas"]:
            if t["id"] in TEMAS:
                ja[t["id"]] = t["sementes"][:3]
        write_json(arq, ja)
    return ja


def _tema(pais: str, lang: str, tid: str, sem: list[str]) -> dict:
    from . import google_ads  # Planejador de Palavras-chave (gratis) primeiro; DataForSEO so se o planner nao responder
    via_planner = False
    try:
        if not google_ads.enabled():
            raise google_ads.GoogleAdsIndisponivel("desligado")
        ideias = google_ads.keyword_ideas(sem, pais, lang, limit=40)
        via_planner = True
    except Exception as e:  # noqa: BLE001
        print(f"[{pais}] planner indisponivel ({str(e)[:90]}); usando DataForSEO")
        ideias = dataforseo.keyword_ideas(sem, pais, lang, limit=40)
    top = [i for i in ideias if i["volume"] >= 50][:15]
    vol = sum(i["volume"] for i in top)
    cpcs = [i["cpc"] for i in top if i.get("cpc")]
    grandes, lidas = 0, 0
    for it in ([] if via_planner else top[:2]):  # topo do Google das 2 maiores buscas do tema
        try:
            rows = dataforseo._post("serp/google/organic/live/regular", [{
                "keyword": it["keyword"], "location_code": dataforseo.LOCATIONS[pais], "language_code": lang, "depth": 10}])
            org = [x for x in (rows[0].get("items") or []) if x.get("type") == "organic"][:10] if rows else []
            grandes += sum(_grande(dataforseo.dominio_real(x)) for x in org)
            lidas += len(org)
        except Exception:  # noqa: BLE001
            pass
    return {"tema": tid, "volume": vol, "cpc": round(sum(cpcs) / len(cpcs), 2) if cpcs else None,
            "grandes_pct": round(100 * grandes / lidas) if lidas else None,
            "melhores": [{"keyword": i["keyword"], "volume": i["volume"]} for i in top[:4]]}


def pesquisar(pais: str) -> dict:
    """Pesquisa os temas do pais e guarda a cada lote: se o limite de gasto do dia acabar, continua de onde parou no dia seguinte."""
    lang = PAISES[pais]
    sem = _sementes(lang)
    arq = DATA_DIR / "mercados" / f"{pais}.json"
    ant = read_json(arq, {})
    recente = ant.get("data") and (date.today() - date.fromisoformat(ant["data"])).days <= 14
    feitos = {t["tema"]: t for t in (ant.get("temas") or [])} if recente else {}
    faltam = [(k, v) for k, v in sem.items() if k not in feitos]
    parou = None
    for i in range(0, len(faltam), 4):
        try:
            with ThreadPoolExecutor(max_workers=4) as ex:
                for t in ex.map(lambda kv: _tema(pais, lang, kv[0], kv[1]), faltam[i:i + 4]):
                    feitos[t["tema"]] = t
        except dataforseo.LimiteDataForSEO as e:
            parou = str(e)
            break
        finally:
            _salvar(pais, lang, feitos, len(sem), arq)
    out = _salvar(pais, lang, feitos, len(sem), arq)
    if parou:
        out["parou"] = parou
        print(f"[{pais}] {parou}")
    return out


def _salvar(pais: str, lang: str, feitos: dict, total: int, arq) -> dict:
    temas = list(feitos.values())
    out = {"pais": pais, "idioma": lang, "data": date.today().isoformat(), "temas": temas, "buscas_mes": sum(t["volume"] for t in temas),
           "temas_feitos": len(temas), "temas_total": total, "completo": len(temas) >= total}
    gp = [t["grandes_pct"] for t in temas if t["grandes_pct"] is not None]
    out["grandes_pct_medio"] = round(sum(gp) / len(gp)) if gp else None
    write_json(arq, out)
    return out


def resumo() -> dict:
    linhas, combos = [], []
    for pais in PAISES:
        p = read_json(DATA_DIR / "mercados" / f"{pais}.json", {})
        if not p:
            continue
        linhas.append({"pais": pais, "idioma": p["idioma"], "buscas_mes": p["buscas_mes"], "grandes_pct_medio": p.get("grandes_pct_medio"), "data": p["data"]})
        for t in p["temas"]:  # oportunidade: muita busca, pouco site grande no topo
            if t["volume"] and t["grandes_pct"] is not None:
                combos.append({"pais": pais, **t, "nota": round(t["volume"] * (100 - t["grandes_pct"]) / 100)})
    combos.sort(key=lambda c: -c["nota"])
    out = {"paises": linhas, "melhores": combos[:40]}
    write_json(DATA_DIR / "mercados" / "resumo.json", out)
    return out
