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


def _feedkey():
    return os.getenv("AWIN_FEED_KEY", "").strip()


def feedlist() -> list:
    """Lista de feeds do publisher (CSV). Guarda so metadados (sem a URL, que carrega a chave)."""
    import csv, io
    k = _feedkey()
    if not k:
        print("[awin] AWIN_FEED_KEY ausente no ambiente")
        return []
    # aceita a URL inteira da "Lista de Feed" ou so a chave
    url = k if k.startswith("http") else f"https://ui.awin.com/productdata-darwin-download/publisher/{_pub()}/{k}/1/feedList"
    r = requests.get(url, timeout=120)
    print(f"[awin] feedList HTTP {r.status_code}, {len(r.text)} bytes")
    if not r.ok:
        return []
    linhas = list(csv.DictReader(io.StringIO(r.text)))
    meta = [{c: l.get(c) for c in l if "url" not in c.lower()} for l in linhas]
    write_json(DATA_DIR / "ofertas" / "awin_feedlist.json", {"atualizado": now(), "feeds": meta})
    return linhas


def _col(l, *nomes):
    for c in l:
        if c.lower().replace(" ", "_").replace("-", "_") in nomes:
            return l[c]
    return ""


def feed(adv_id: int, locale: str = "de_DE", maximo: int = 300, termos: dict = None) -> int:
    """Baixa o feed (CSV) do anunciante aprovado: nome, foto, link, descricao, categoria, preco.
    termos={slug: [palavras]} guarda ate 12 itens com foto por termo (para os artigos de produto)."""
    import csv, io, gzip, json
    linhas = [l for l in feedlist() if str(_col(l, "advertiser_id", "merchant_id")) == str(adv_id)]
    if not linhas:
        return 0
    itens, por_termo, lidos = [], {k: [] for k in (termos or {})}, 0
    RUIDO = ("ersatz", "zubehör", "zubehor", "filter für", "bezug", "ersatzteil", "adapter", "netzteil", "batterie", "kabel ", "hülle", "schutzfolie")
    for linha in linhas:
        url = _col(linha, "url", "feed_url", "download_url")
        if not url:
            continue
        r = requests.get(url, timeout=900, stream=True)
        if not r.ok:
            continue
        raw = r.raw
        raw.decode_content = True
        txt = io.TextIOWrapper(gzip.GzipFile(fileobj=raw) if url.endswith("gzip") or "compression/gzip" in url else raw, encoding="utf-8", errors="replace", newline="")
        def _linhas(rd):
            try:  # conexao que cai no meio do feed grande nao derruba tudo: usa o que ja foi lido
                yield from rd
            except (ValueError, OSError, EOFError, Exception) as _e:  # noqa: BLE001
                print(f"[awin] feed {adv_id} interrompido: {type(_e).__name__}", flush=True)
        for d in _linhas(csv.DictReader(txt)):
            lidos += 1
            img = d.get("aw_image_url") or d.get("merchant_image_url")
            nome = (d.get("product_name") or "").lower()
            cat = (d.get("merchant_category") or d.get("category_name") or "").lower()
            if termos:
                if not img or any(x in nome for x in RUIDO):
                    continue
                for slug, palavras in termos.items():
                    if len(por_termo[slug]) < 40 and any(w in nome or w in cat for w in palavras):
                        por_termo[slug].append({k: d.get(k) for k in ("product_name", "aw_deep_link", "aw_image_url", "merchant_image_url", "search_price", "currency", "merchant_category", "category_name", "description", "brand_name", "aw_product_id")})
            elif len(itens) < maximo:
                itens.append({k: d.get(k) for k in ("product_name", "aw_deep_link", "aw_image_url", "search_price", "currency", "merchant_category", "description")})
            if lidos >= 3000000:
                break
    if termos:
        write_json(DATA_DIR / "ofertas" / f"awin_feed_{adv_id}.json", {"atualizado": now(), "lidos": lidos, "por_termo": por_termo})
        return sum(len(v) for v in por_termo.values())
    write_json(DATA_DIR / "ofertas" / f"awin_feed_{adv_id}.json", {"atualizado": now(), "lidos": lidos, "itens": itens})
    return len(itens)


def _termos_otto() -> dict:
    import json
    d = json.load(open(DATA_DIR / "brasmed" / "produtos.json", encoding="utf-8"))
    return {p["id"]: (p.get("feed_termos") or [p["id"][5:].replace("ae", "ä").replace("ue", "ü").replace("oe", "ö"), p["id"][5:]]) for p in d if str(p.get("id", "")).startswith("otto-")}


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
    n = {p["id"]: feed(p["id"], termos=(_termos_otto() if p["id"] == 14336 else None)) for p in st["joined"] if p.get("regiao") in ("DE", "US", "GB", "MX", "ES")}
    try:
        from . import nutriprofits
        npf = f"; nutriprofits feed {nutriprofits.baixar()} itens"
    except Exception as e:  # noqa: BLE001
        npf = f"; nutriprofits feed falhou ({e})"
    return f"aprovados {len(st['joined'])}, pendentes {len(st['pending'])}, recusados {len(st['rejected'])}; feeds {n} {aviso}{npf}"


def procurar(regioes=("US",), palavras=("pet", "dog", "puppy", "canine", "animal", "paw")) -> list[str]:
    """Programas que o publisher ainda nao ingressou, filtrados por regiao e palavras (nome, descricao, setor)."""
    out = []
    ach = []
    for rel in ("notjoined",):
        r = requests.get(f"{BASE}/publishers/{_pub()}/programmes", params={"relationship": rel}, headers=_h(), timeout=120)
        if not r.ok:
            return [f"erro HTTP {r.status_code}"]
        todos = r.json()
        out.append(f"{len(todos)} programas {rel}")
        for p in todos:
            reg = (p.get("primaryRegion") or {}).get("countryCode")
            txt = " ".join(str(p.get(k) or "") for k in ("name", "description", "displayUrl", "primarySector", "sector")).lower()
            if reg in regioes and any(w in txt for w in palavras):
                ach.append({"id": p.get("id"), "nome": p.get("name"), "regiao": reg, "url": p.get("displayUrl"),
                            "setor": p.get("primarySector") or p.get("sector"), "descricao": (p.get("description") or "")[:200]})
    write_json(DATA_DIR / "ofertas" / "awin_pets_us.json", {"atualizado": now(), "programas": ach})
    out += [f"{a['id']} | {a['nome']} | {a['url']} | {a['setor']}" for a in ach]
    return out


def vendas(blogs: dict, dias: int = 30) -> list[str]:
    """Vendas da Awin (API de transacoes) ligadas ao clique pelo clickref (codigo do clique gravado pelo plugin 1.98).
    Cada venda e enviada ao site onde o clique aconteceu; o id da transacao evita duplicar."""
    import requests
    from datetime import datetime, timedelta, timezone
    from .storage import read_json
    if not os.getenv("AWIN_API_TOKEN"):
        return ["AWIN_API_TOKEN ausente"]
    fim = datetime.now(timezone.utc)
    ini = fim - timedelta(days=min(dias, 30))
    try:
        r = requests.get(f"{BASE}/publishers/{_pub()}/transactions/", headers=_h(), timeout=60, params={
            "startDate": ini.strftime("%Y-%m-%dT%H:%M:%S"), "endDate": fim.strftime("%Y-%m-%dT%H:%M:%S"), "timezone": "UTC"})
    except Exception as e:  # noqa: BLE001
        return [f"transacoes falhou ({str(e)[:80]})"]
    if r.status_code != 200:
        return [f"transacoes HTTP {r.status_code}: {r.text[:120]}"]
    tr = r.json() if isinstance(r.json(), list) else []
    por_clique: dict[str, str] = {}
    for k, b in blogs.items():
        for l in (read_json(b.data_dir / "afiliado_stat.json", {}) or {}).get("log", []):
            if l.get("i"):
                por_clique[l["i"]] = k
    ok = sem = 0
    for t in tr:
        ref = ""
        cr = t.get("clickRefs") or {}
        ref = str(cr.get("clickRef") or t.get("clickRef") or "").strip()
        k = por_clique.get(ref)
        if not ref or not k:
            sem += 1
            continue
        st = {"approved": "confirmed", "pending": "lead", "declined": "rejected", "deleted": "rejected"}.get(str(t.get("commissionStatus", "")).lower(), "lead")
        pay = (t.get("commissionAmount") or {}).get("amount", 0)
        b = blogs[k]
        try:
            rr = requests.get(f"{b.url}/wp-json/autopilot/v1/conversao", timeout=30, params={
                "rede": "awin", "oferta": str(t.get("advertiserId", "geral")), "status": st, "payout": pay, "id": str(t.get("id", "")), "cid": ref})
            ok += rr.status_code == 200
        except Exception:  # noqa: BLE001
            pass
    return [f"{len(tr)} transacoes nos ultimos {dias} dias; {ok} ligadas a um clique e enviadas; {sem} sem codigo de clique (compras antes do rastreio ou sem clickref)"]
