"""Liga/desliga o SEO proprio do plugin num blog e confere o resultado ao vivo (titulo, descricao, canonical, schema, sitemap, llms.txt)."""
import re
import requests
from .wordpress import WordPress


def _pagina(url):
    r = requests.get(url, timeout=40, headers={"User-Agent": "Mozilla/5.0 (BAP-check)"})
    return r.status_code, r.text


def conferir(blog) -> list[str]:
    out = []
    base = blog.url.rstrip("/")
    posts = WordPress(blog).session.get(f"{base}/wp-json/wp/v2/posts", params={"per_page": 1, "_fields": "link"}, timeout=40).json()
    alvos = [("home", base + "/")] + ([("post", posts[0]["link"])] if posts else [])
    for nome, u in alvos:
        st, h = _pagina(u)
        t = re.search(r"<title>(.*?)</title>", h, re.S)
        out.append(f"{nome} HTTP {st} | title: {(t.group(1).strip() if t else 'NENHUM')[:70]}")
        nd = len(re.findall(r"name=.description.", h))
        can = "sim" if re.search(r"rel=.canonical.", h) else "NAO"
        og = "sim" if "og:title" in h else "NAO"
        out.append(f"  description x{nd} | canonical: {can} | og:title: {og}")
        ld = re.findall(r'"@type":"(\w+)"', h)
        rb = re.findall(r"name=.robots. content=.([^'\"]+)", h)[:2]
        out.append(f"  schema: {sorted(set(ld))} | robots meta: {rb}")
    for nome, u in (("sitemap.xml", base + "/sitemap.xml"), ("wp-sitemap.xml", base + "/wp-sitemap.xml"), ("llms.txt", base + "/llms.txt"), ("robots.txt", base + "/robots.txt")):
        try:
            r = requests.get(u, timeout=40, headers={"User-Agent": "Mozilla/5.0 (BAP-check)"})
            n = len(re.findall(r"<loc>", r.text)) if "xml" in nome else len(r.text.splitlines())
            out.append(f"{nome}: HTTP {r.status_code} ({n} {'urls' if 'xml' in nome else 'linhas'})")
        except Exception as e:  # noqa: BLE001
            out.append(f"{nome}: erro {str(e)[:60]}")
    return out


def aplicar(blog, acao: str) -> list[str]:
    acao = (acao or "status").strip().lower()
    wp = WordPress(blog)
    r = wp.session.post(f"{blog.url.rstrip('/')}/wp-json/autopilot/v1/seo-proprio", json={"acao": acao if acao in ("on", "off") else ""}, timeout=90)
    out = [f"seo-proprio {acao}: HTTP {r.status_code} {r.text[:200]}"]
    return out + conferir(blog)
