"""Paginas legais: Impressum (Alemanha, § 5 DDG) publicado e linkado no rodape."""
from __future__ import annotations

import html as h
from typing import Any

from .config import Blog
from .storage import registrar
from .wordpress import WordPress


def impressum_html(d: dict[str, Any]) -> str:
    e = lambda k: h.escape(str(d.get(k) or "").strip())
    empresa = f"<p>{e('empresa')}<br>" if d.get("empresa") else "<p>"
    if d.get("responsavel"):
        empresa = f"<p>{e('nome')}<br>Vertreten durch: {e('responsavel')}<br>"
        d = {**d, "nome": ""}
    contato = f"E-Mail: <a href=\"mailto:{e('email')}\">{e('email')}</a>"
    if d.get("telefone"):
        contato += f"<br>Telefon: {e('telefone')}"
    extra = ""
    if d.get("registro"):
        extra += f"<h2>Registereintrag / Steuer</h2><p>{e('registro')}</p>"
    return f"""<h2>Angaben gemäß § 5 DDG</h2>
{empresa}{e('nome') + '<br>' if d.get('nome') else ''}{e('endereco')}<br>{e('cep_cidade')}<br>{e('pais') or 'Brasilien'}</p>
<h2>Kontakt</h2>
<p>{contato}</p>{extra}
{f"<h2>Verantwortlich für den Inhalt nach § 18 Abs. 2 MStV</h2><p>{e('responsavel')}<br>{e('endereco')}<br>{e('cep_cidade')}<br>{e('pais') or 'Brasilien'}</p>" if d.get('responsavel') else ""}
<h2>Hinweis zu Affiliate-Links</h2>
<p>Diese Website enthält Affiliate-Links (Werbung). Wenn Sie über einen solchen Link ein Produkt kaufen,
erhalten wir eine Provision. Für Sie entstehen dadurch keine Mehrkosten.</p>
<h2>Gesundheitlicher Hinweis</h2>
<p>Die Inhalte dieser Website dienen ausschließlich der allgemeinen Information. Sie ersetzen keine
ärztliche Beratung, Diagnose oder Behandlung. Bei gesundheitlichen Beschwerden wenden Sie sich bitte an
eine Ärztin oder einen Arzt.</p>
<h2>Haftung für Links</h2>
<p>Unsere Website enthält Links zu externen Websites Dritter, auf deren Inhalte wir keinen Einfluss haben.
Für die Inhalte der verlinkten Seiten ist stets der jeweilige Anbieter oder Betreiber verantwortlich.</p>"""


def _page(wp: WordPress, slug: str) -> dict | None:
    r = wp.session.get(f"{wp.base}/pages", params={"slug": slug, "status": "publish,draft,private", "context": "edit"}, timeout=60)
    r.raise_for_status()
    return (r.json() or [None])[0]


def link_rodape(wp: WordPress, page: dict, titulo: str) -> str:
    """Poe o link no menu do rodape (temas classicos). Devolve o que aconteceu."""
    s, base = wp.session, wp.base
    r = s.get(f"{base}/menu-locations", timeout=60)
    if not r.ok:
        return "O tema nao deixa mexer nos menus pela API: adicione o link no rodape a mao"
    locs = r.json()
    foot = [k for k, v in locs.items() if "foot" in (k + " " + str(v.get("description", ""))).lower()]
    if not foot:
        return f"O tema nao tem menu de rodape ({', '.join(locs) or 'nenhum menu'}): adicione o link no rodape a mao"
    loc = foot[0]
    menu_id = locs[loc].get("menu") or 0
    if not menu_id:
        m = s.post(f"{base}/menus", json={"name": "Footer", "locations": [loc]}, timeout=60)
        m.raise_for_status()
        menu_id = m.json()["id"]
    itens = s.get(f"{base}/menu-items", params={"menus": menu_id, "per_page": 100}, timeout=60).json()
    if any(i.get("object_id") == page["id"] for i in itens):
        return f"Link ja estava no menu do rodape ({loc})"
    s.post(f"{base}/menu-items", json={"title": titulo, "type": "post_type", "object": "page",
                                       "object_id": page["id"], "menus": menu_id, "status": "publish"},
           timeout=60).raise_for_status()
    return f"Link '{titulo}' adicionado ao menu do rodape ({loc})"


def impressum(blog: Blog, dados: dict[str, Any], publicar: bool = True) -> list[str]:
    for k in ("nome", "endereco", "cep_cidade", "email"):
        if not str(dados.get(k) or "").strip():
            raise ValueError(f"Falta o campo obrigatorio '{k}' para o Impressum")
    wp = WordPress(blog)
    import re
    conteudo = re.sub(r"\s*\n\s*", " ", impressum_html(dados)).replace("> <", "><")
    data = {"title": "Impressum", "slug": "impressum", "content": conteudo,
            "status": "publish" if publicar else "draft", "comment_status": "closed", "ping_status": "closed"}
    atual = _page(wp, "impressum")
    r = wp.session.post(f"{wp.base}/pages/{atual['id']}" if atual else f"{wp.base}/pages", json=data, timeout=60)
    r.raise_for_status()
    page = r.json()
    feitos = [f"Pagina Impressum {'atualizada' if atual else 'criada'} ({page['status']}): {page.get('link')}"]
    try:
        feitos.append(link_rodape(wp, page, "Impressum"))
    except Exception as e:  # noqa: BLE001
        feitos.append(f"Link no rodape: nao consegui ({str(e)[:120]}); adicione a mao")
    registrar(blog.data_dir, "pagina legal", "Impressum", page.get("link"), feitos)
    return feitos


UEBER_UNS = """<p><strong>{site}</strong> ist ein unabhängiges Gesundheits- und Ratgeberportal von {empresa}. Wir erklären
Gesundheitsthemen wie Tinnitus, Schlaf, Ernährung, Prostata, Angst und Stress verständlich, ehrlich und ohne Heilversprechen.</p>
<h2>Was wir machen</h2>
<p>Wir fassen den aktuellen Wissensstand zu einem Thema zusammen, erklären Ursachen, Symptome und Behandlungsoptionen und
zeigen, wann ein Arztbesuch wichtig ist. Jede Aussage zu Wirkung oder Risiken stützt sich auf überprüfbare Quellen, die im
Artikel verlinkt sind.</p>
<h2>Was wir nicht machen</h2>
<ul><li>Wir stellen keine Diagnosen und ersetzen keine ärztliche Beratung.</li>
<li>Wir geben keine Heilversprechen und raten nie dazu, eine ärztlich verordnete Behandlung abzubrechen.</li>
<li>Wir veröffentlichen keine erfundenen Erfahrungsberichte oder Testergebnisse.</li></ul>
<h2>Wie wir uns finanzieren</h2>
<p>Einige Artikel enthalten Affiliate-Links (als Werbung gekennzeichnet). Wenn Sie über einen solchen Link kaufen, erhalten wir
eine Provision – für Sie ändert sich der Preis nicht. Die Provision hat keinen Einfluss darauf, wie wir ein Thema darstellen.
Mehr dazu in unseren <a href="{base}/redaktionsrichtlinien/">Redaktionsrichtlinien</a>.</p>
<h2>Kontakt</h2>
<p>Fragen, Hinweise oder Korrekturen: <a href="mailto:{email}">{email}</a>. Alle Angaben zum Anbieter finden Sie im
<a href="{base}/impressum/">Impressum</a>.</p>"""

RICHTLINIEN = """<p>Gesundheitsinformationen müssen stimmen. Diese Regeln gelten für jeden Artikel auf {site}.</p>
<h2>1. Quellen</h2>
<p>Wir stützen uns vorrangig auf medizinische Leitlinien (z. B. AWMF), Fachgesellschaften, Behörden und öffentliche
Gesundheitsportale (z. B. RKI, gesund.bund.de, IQWiG/gesundheitsinformation.de) sowie auf Studien in Fachzeitschriften
(PubMed). Die wichtigsten Quellen sind im Artikel verlinkt.</p>
<h2>2. Ehrliche Studienlage</h2>
<p>Wir unterscheiden klar zwischen gut belegten Effekten, ersten Hinweisen und fehlenden Belegen. Bei Nahrungsergänzungsmitteln
und Hausmitteln nennen wir auch Grenzen, Nebenwirkungen und Wechselwirkungen.</p>
<h2>3. Keine Heilversprechen</h2>
<p>Wir versprechen keine Heilung und nennen bei jedem Thema Warnzeichen, bei denen ärztliche Hilfe nötig ist.</p>
<h2>4. Aktualisierung</h2>
<p>Artikel werden regelmäßig überprüft und aktualisiert. Das Datum der letzten Aktualisierung steht am Anfang jedes Artikels.</p>
<h2>5. Werbung und Affiliate-Links</h2>
<p>Produktempfehlungen sind als Werbung gekennzeichnet. Wir empfehlen nur Produkte, deren Angaben wir anhand der verfügbaren
Informationen nachvollziehen können, und weisen auf fehlende Studien hin.</p>
<h2>6. Korrekturen</h2>
<p>Haben Sie einen Fehler gefunden? Schreiben Sie uns an <a href="mailto:{email}">{email}</a> – wir prüfen jeden Hinweis und
korrigieren den Artikel bei Bedarf.</p>"""


def paginas_confianca(blog: Blog, empresa: str, email: str) -> list[str]:
    """Paginas que mostram ao Google quem esta por tras do site (E-E-A-T), sem nome de pessoa."""
    import re
    wp = WordPress(blog)
    site = blog.url.split("//")[-1].strip("/")
    feitos = []
    for titulo, slug, modelo in (("Über uns", "ueber-uns", UEBER_UNS), ("Redaktionsrichtlinien", "redaktionsrichtlinien", RICHTLINIEN)):
        conteudo = re.sub(r"\s*\n\s*", " ", modelo.format(site=site, empresa=h.escape(empresa), email=h.escape(email), base=blog.url))
        data = {"title": titulo, "slug": slug, "content": conteudo, "status": "publish", "comment_status": "closed", "ping_status": "closed"}
        atual = _page(wp, slug)
        r = wp.session.post(f"{wp.base}/pages/{atual['id']}" if atual else f"{wp.base}/pages", json=data, timeout=60)
        r.raise_for_status()
        page = r.json()
        feitos.append(f"Pagina '{titulo}' {'atualizada' if atual else 'criada'}: {page.get('link')}")
        try:
            feitos.append(link_rodape(wp, page, titulo))
        except Exception as e:  # noqa: BLE001
            feitos.append(f"Link no rodape de '{titulo}': {str(e)[:100]}")
    registrar(blog.data_dir, "pagina legal", "Über uns e Redaktionsrichtlinien", blog.url, feitos)
    return feitos
