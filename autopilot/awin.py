"""Awin sem navegador: status dos pedidos de programa + feed de produtos dos aprovados.
Precisa dos Secrets AWIN_API_TOKEN e AWIN_PUBLISHER_ID (o usuario cria; nunca no chat)."""
import os, requests
from .config import DATA_DIR
from .storage import now, write_json

BASE = "https://api.awin.com"


def _h():
    return {"Authorization": "Bearer " + os.getenv("AWIN_API_TOKEN", "").strip()}


def _pub():
    return os.getenv("AWIN_PUBLISHER_ID", "").strip() or "2693662"


def status() -> dict:
    out = {}
    for rel in ("joined", "pending", "rejected", "suspended"):
        r = requests.get(f"{BASE}/publishers/{_pub()}/programmes", params={"relationship": rel}, headers=_h(), timeout=60)
        if not r.ok:
            return {"erro": f"{rel}: HTTP {r.status_code}"}
        out[rel] = [{"id": p["id"], "nome": p["name"], "regiao": p.get("primaryRegion", {}).get("countryCode"),
                     "url": p.get("displayUrl")} for p in r.json()]
    return out


def feed(adv_id: int, locale: str = "de_DE", maximo: int = 300) -> int:
    """Baixa o feed jsonl de um anunciante aprovado (imagem, link, preco) para data/ofertas/awin_feed_<id>.json"""
    url = f"{BASE}/publishers/{_pub()}/awinfeeds/download/{adv_id}-retail-{locale}.jsonl"
    r = requests.get(url, headers=_h(), timeout=120, stream=True)
    if not r.ok:
        return 0
    import json
    itens = []
    for linha in r.iter_lines():
        if not linha:
            continue
        d = json.loads(linha)
        itens.append({k: d.get(k) for k in ("product_name", "aw_deep_link", "aw_image_url", "search_price", "currency",
                                            "merchant_category", "description")})
        if len(itens) >= maximo:
            break
    write_json(DATA_DIR / "ofertas" / f"awin_feed_{adv_id}.json", {"atualizado": now(), "itens": itens})
    return len(itens)


def avisar(novos: list, blogs) -> str:
    from . import email_envio
    from .resumo_semanal import DEST
    cta = email_envio.conta(blogs["brasmed"])
    if not email_envio.configurado(cta):
        return "sem caixa para avisar"
    texto = "A Awin aprovou novos programas:\n\n" + "\n".join(f"- {p['nome']} ({p.get('regiao')})" for p in novos) + \
        "\n\nO feed de produtos deles ja foi baixado e fica disponivel no Blog Autopilot."
    smtp = email_envio.conectar(cta)
    smtp.send_message(email_envio.montar(cta, DEST, "Awin: programa aprovado", texto, nome="Blog Autopilot", responder_para=cta.usuario))
    smtp.quit()
    return "aviso enviado"


def run(blogs=None) -> str:
    if not os.getenv("AWIN_API_TOKEN"):
        return "AWIN_API_TOKEN ausente (crie em ui.awin.com/awin-api e salve como Secret)"
    st = status()
    if "erro" in st:
        return st["erro"]
    from .storage import read_json
    antes = {p["id"] for p in read_json(DATA_DIR / "ofertas" / "awin_status.json", {}).get("joined", [])}
    ja_havia = (DATA_DIR / "ofertas" / "awin_status.json").exists()
    write_json(DATA_DIR / "ofertas" / "awin_status.json", {"atualizado": now(), **st})
    novos = [p for p in st["joined"] if p["id"] not in antes] if ja_havia else []
    aviso = avisar(novos, blogs) if novos and blogs else ""
    n = {p["id"]: feed(p["id"]) for p in st["joined"] if p.get("regiao") in ("DE", "US", "GB", "MX", "ES")}
    return f"aprovados {len(st['joined'])}, pendentes {len(st['pending'])}, recusados {len(st['rejected'])}; feeds {n} {aviso}"
