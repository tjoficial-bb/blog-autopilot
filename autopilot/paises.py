"""Compara paises para novos dominios de afiliado de saude: volume mensal de buscas no Google (Keyword Planner) para os mesmos 10 temas,
na lingua de cada pais. Sem DataForSEO. Salva data/mercados/paises_afiliado.json."""
from __future__ import annotations

from . import google_ads
from .config import DATA_DIR
from .storage import now, write_json

google_ads.LOCATIONS.update({"IT": 2380, "AT": 2040, "CH": 2756, "PT": 2620, "PL": 2616, "NL": 2528})
google_ads.IDIOMAS.update({"it": 1004, "pl": 1030, "nl": 1010})
PAYOUT_WEBVORK = {"DE": 45, "AT": 43, "CH": 42, "IT": 40, "ES": 38, "FR": 34, "PT": 34, "PL": 20, "NL": 10}
TEMAS = {
    "de": ["prostata vergrößert", "gelenkschmerzen", "bluthochdruck senken", "blutzucker senken", "tinnitus", "krampfadern", "abnehmen", "darmparasiten", "sehkraft verbessern", "blasenentzündung"],
    "es": ["próstata inflamada", "dolor de articulaciones", "bajar la tensión", "bajar el azúcar en sangre", "tinnitus", "varices", "adelgazar", "parásitos intestinales", "mejorar la vista", "infección de orina"],
    "it": ["prostata ingrossata", "dolori articolari", "abbassare la pressione", "abbassare la glicemia", "acufene", "vene varicose", "dimagrire", "parassiti intestinali", "migliorare la vista", "cistite"],
    "fr": ["prostate", "douleurs articulaires", "baisser la tension", "baisser la glycémie", "acouphènes", "varices", "perdre du poids", "parasites intestinaux", "améliorer la vue", "cystite"],
    "pt": ["próstata aumentada", "dores nas articulações", "baixar a tensão", "baixar a glicemia", "acufenos", "varizes", "emagrecer", "parasitas intestinais", "melhorar a visão", "cistite"],
    "pl": ["powiększona prostata", "bóle stawów", "obniżyć ciśnienie", "obniżyć cukier", "szumy uszne", "żylaki", "odchudzanie", "pasożyty jelitowe", "poprawa wzroku", "zapalenie pęcherza"],
    "nl": ["vergrote prostaat", "gewrichtspijn", "bloeddruk verlagen", "bloedsuiker verlagen", "tinnitus", "spataderen", "afvallen", "darmparasieten", "beter zien", "blaasontsteking"],
}
ALVOS = [("DE", "de"), ("AT", "de"), ("CH", "de"), ("ES", "es"), ("MX", "es"), ("IT", "it"), ("FR", "fr"), ("PT", "pt"), ("PL", "pl"), ("NL", "nl")]


def comparar() -> list[str]:
    if not google_ads.enabled():
        return ["Google Ads (Keyword Planner) nao esta ativo neste ambiente"]
    out, linhas = {}, []
    for pais, lg in ALVOS:
        try:
            m = google_ads.metricas(TEMAS[lg], "geoTargetConstants/%d" % google_ads.LOCATIONS[pais], lg, pais)
        except Exception as e:  # noqa: BLE001
            linhas.append(f"{pais}: falhou ({str(e)[:100]})")
            continue
        det = {t: m.get(t.lower(), {}) for t in TEMAS[lg]}
        vol = sum(int(v.get("volume") or 0) for v in det.values())
        cpcs = [v.get("cpc") or 0 for v in det.values() if v.get("volume")]
        idx = [v.get("indice") for v in det.values() if isinstance(v.get("indice"), (int, float))]
        out[pais] = {"idioma": lg, "volume_10_temas": vol, "cpc_medio": round(sum(cpcs) / len(cpcs), 2) if cpcs else None,
                     "concorrencia_anuncios_media": round(sum(idx) / len(idx)) if idx else None,
                     "payout_webvork_eur": PAYOUT_WEBVORK.get(pais), "por_tema": {t: int(v.get("volume") or 0) for t, v in det.items()}}
    write_json(DATA_DIR / "mercados" / "paises_afiliado.json", {"atualizado": now(), "paises": out})
    for p, d in sorted(out.items(), key=lambda x: -x[1]["volume_10_temas"]):
        linhas.append(f"{p} ({d['idioma']}): {d['volume_10_temas']:>7} buscas/mes nos 10 temas | CPC medio {d['cpc_medio']} | anuncios {d['concorrencia_anuncios_media']} | WebVork EUR {d['payout_webvork_eur']}")
    return linhas
