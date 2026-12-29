"""Verifica se os sites estao no ar (home, sitemap, API) e se o certificado esta perto de vencer.
Nao usa senhas. Sai com erro (workflow vermelho -> e-mail do GitHub) se algo estiver errado."""
import socket, ssl, sys, time, datetime, urllib.request, urllib.error
from urllib.parse import urlparse
sys.path.insert(0, ".")
from autopilot.config import load_blogs

UA = {"User-Agent": "Mozilla/5.0 (compatible; SiteMonitor/1.0)"}

def get(url):
    t = time.time()
    try:
        r = urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=20)
        return r.status, time.time() - t
    except urllib.error.HTTPError as e:
        return e.code, time.time() - t
    except Exception as e:  # noqa: BLE001
        return f"erro {type(e).__name__}", time.time() - t

def cert_dias(host):
    try:
        ctx = ssl.create_default_context()
        with socket.create_connection((host, 443), timeout=15) as s, ctx.wrap_socket(s, server_hostname=host) as ss:
            exp = datetime.datetime.strptime(ss.getpeercert()["notAfter"], "%b %d %H:%M:%S %Y %Z")
        return (exp - datetime.datetime.utcnow()).days
    except Exception:  # noqa: BLE001
        return None

problemas = []
for key, b in load_blogs().items():
    base = b.url.rstrip("/")
    for nome, path in (("home", "/"), ("api", "/wp-json/"), ("sitemap", "/sitemap_index.xml")):
        st, seg = get(base + path)
        ok = isinstance(st, int) and st < 400
        if nome == "sitemap" and st == 404:  # alguns sites usam outro caminho
            st, seg = get(base + "/wp-sitemap.xml"); ok = isinstance(st, int) and st < 400
        lento = seg > 12
        print(f"[{key}] {nome}: {st} ({seg:.1f}s){' LENTO' if lento else ''}", flush=True)
        if not ok or (nome == "home" and lento):
            problemas.append(f"{key} {nome}: {st} {seg:.0f}s")
    d = cert_dias(urlparse(base).hostname)
    print(f"[{key}] certificado: {d} dias", flush=True)
    if d is not None and d < 14:
        problemas.append(f"{key} certificado vence em {d} dias")
if problemas:
    print("PROBLEMAS:\n" + "\n".join(problemas)); sys.exit(1)
print("tudo certo")
