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


HOME_GOOGLE = """<h1>Blog Autopilot</h1>
<p><strong>Blog Autopilot</strong> is a private, internal software tool operated by {empresa} to plan, write and publish content on the websites that the operator owns, including <a href="{base}">{site}</a>. It is not a public service: there is no sign-in and no user accounts, and it does not ask visitors for any permission to their Google account.</p>
<h2>Purpose of the application</h2>
<p>The only purpose of Blog Autopilot is keyword research for the operator's own websites. To find which topics people search for, the tool uses the <strong>Google Ads API (Keyword Planner)</strong> to retrieve keyword ideas, estimated monthly search volume, estimated cost per click and competition level. The operator authorised the tool to read this data from the operator's own Google Ads manager account through a service account.</p>
<h2>What it does not do</h2>
<ul>
<li>It does not access, collect or store personal data of Google users, or of visitors of our websites, through Google APIs.</li>
<li>It does not create or change campaigns or ads, and it does not read billing information.</li>
<li>It does not generate or distribute intimate or non-consensual imagery of any kind, and it complies with the Google APIs Terms of Service and the Google API Services User Data Policy.</li>
</ul>
<h2>Legal and contact</h2>
<p>Read our <a href="{base}privacy-policy/">Privacy Policy</a> and <a href="{base}terms-of-service/">Terms of Service</a>. Operator: {empresa}. Contact: <a href="mailto:{email}">{email}</a>.</p>"""

PRIVACIDADE_GOOGLE = """<h2>Privacy Policy</h2>
<p><em>Last updated: December 10, 2026</em></p>
<p>This Privacy Policy describes how <strong>Blog Autopilot</strong>, an internal publishing and keyword-research tool operated by {empresa}
(<a href="{base}">{site}</a>), handles information. Contact: <a href="mailto:{email}">{email}</a>.</p>
<h2>What Blog Autopilot does</h2>
<p>Blog Autopilot helps the operator research keywords and manage the content of the websites it owns. For keyword research it uses the
Google Ads API (Keyword Planner) through a service account that the operator authorised on the operator's own Google Ads manager account.</p>
<h2>Google user data</h2>
<ul>
<li><strong>Access:</strong> the tool reads keyword ideas, search-volume estimates, cost-per-click estimates and ad-competition levels returned by the Google Ads API. It does not read, create or change campaigns, ads, billing data or personal data of any third party.</li>
<li><strong>Use:</strong> this information is used only to decide which topics to write about on the operator's websites.</li>
<li><strong>Storage:</strong> keyword results are cached on the operator's private systems for up to one month to avoid repeated requests. No Google user data of other people is collected.</li>
<li><strong>Sharing:</strong> we do not sell, rent or share this data with third parties, and we do not use it for advertising or to train generalised machine-learning models. Use of information received from Google APIs adheres to the Google API Services User Data Policy, including the Limited Use requirements.</li>
</ul>
<h2>Information we collect</h2>
<p>Blog Autopilot does not collect personal information from end users and does not use Google sign-in (OAuth) for any person. It only receives aggregated keyword statistics from the Google Ads API. Data is retained for at most one month in a private cache and can be deleted at any time on request.</p>
<h2>Visitors of our websites</h2>
<p>Our websites may use analytics and contact forms. If you contact us, we use your message and email address only to reply to you. You may ask us to access or delete your data at any time by writing to <a href="mailto:{email}">{email}</a>.</p>
<h2>Security and changes</h2>
<p>Access keys are stored as encrypted secrets and are not published. We may update this policy; the date above shows the latest revision.</p>"""

TERMOS_GOOGLE = """<h2>Terms of Service</h2>
<p><em>Last updated: December 10, 2026</em></p>
<p>These Terms apply to the use of <a href="{base}">{site}</a> and of <strong>Blog Autopilot</strong>, an internal tool operated by {empresa}.
By using the website you agree to them.</p>
<h2>1. The tool</h2>
<p>Blog Autopilot is operated for the owner's own websites. It is not offered to the public, and no account or sign-in is available to visitors.</p>
<h2>2. Website content</h2>
<p>Content is provided for general information only and is not professional advice. Some pages contain affiliate links; we may earn a commission at no extra cost to you.</p>
<h2>3. Third-party services</h2>
<p>The tool relies on third-party services, including the Google Ads API. Their own terms and policies apply to those services.</p>
<h2>4. Liability</h2>
<p>The website and the tool are provided "as is", without warranties of any kind. To the extent permitted by law, we are not liable for losses resulting from their use.</p>
<h2>5. Contact and changes</h2>
<p>Questions: <a href="mailto:{email}">{email}</a>. We may update these Terms at any time; the date above shows the latest revision.</p>"""


def paginas_google(blog: Blog, empresa: str, email: str) -> list[str]:
    """Privacidade e termos genericos (ingles) para a verificacao de marca do Google Cloud; linka no rodape."""
    import re
    wp = WordPress(blog)
    site = blog.url.split("//")[-1].strip("/")
    feitos = []
    for titulo, slug, modelo in (("Blog Autopilot", "blog-autopilot", HOME_GOOGLE), ("Privacy Policy", "privacy-policy", PRIVACIDADE_GOOGLE), ("Terms of Service", "terms-of-service", TERMOS_GOOGLE)):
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
    registrar(blog.data_dir, "pagina legal", "Privacy Policy e Terms of Service", blog.url, feitos)
    return feitos


def achar_rodape(blog: Blog, slug_ref: str = "terms-of-use-and-disclaimer") -> list[str]:
    """Descobre onde o rodape do tema guarda os links (widgets ou partes de template que citam slug_ref)."""
    wp = WordPress(blog)
    out = []
    for rota in ("widgets", "template-parts", "templates"):
        r = wp.session.get(f"{wp.base}/{rota}", params={"per_page": 100, "context": "edit"}, timeout=60)
        if not r.ok:
            out.append(f"{rota}: HTTP {r.status_code}")
            continue
        for it in r.json():
            txt = str(it.get("content") or it.get("rendered") or it.get("instance") or "")
            if slug_ref in txt:
                out.append(f"{rota}: id={it.get('id')} sidebar={it.get('sidebar')} slug={it.get('slug')} tamanho={len(txt)}")
    return out or ["nada encontrado nas rotas widgets/template-parts/templates"]


def rodape_google(blog: Blog, links: list[tuple[str, str]]) -> str:
    """Grava os links de privacidade/termos no rodape de todas as paginas (via plugin helper >= 1.70)."""
    wp = WordPress(blog)
    r = wp.session.post(f"{blog.url.rstrip('/')}/?rest_route=/autopilot/v1/config",
                        json={"rodape_legal": [{"t": t, "u": u} for t, u in links]}, timeout=60)
    r.raise_for_status()
    return f"Rodape legal gravado: {r.json().get('rodape_legal')}"


MENTIONS = {
    "fr": """<h2>Éditeur du site</h2>
<p>{empresa}<br>{endereco}<br>{cep_cidade}<br>{pais}</p>
<p>E-mail : <a href="mailto:{email}">{email}</a><br>Directeur de la publication : {empresa}</p>
<h2>Hébergement</h2>
<p>Le site est hébergé par un prestataire d'hébergement WordPress ; ses coordonnées sont disponibles sur demande à l'adresse e-mail ci-dessus.</p>
<h2>Liens d'affiliation</h2>
<p>Ce site contient des liens d'affiliation. Lorsque vous achetez via l'un de ces liens, nous pouvons percevoir une commission, sans frais supplémentaires pour vous.</p>
<h2>Avertissement santé</h2>
<p>Les contenus sont fournis à titre informatif et ne remplacent pas l'avis d'un professionnel de santé. En cas de doute, consultez un médecin ou un pharmacien.</p>
<h2>Propriété intellectuelle</h2>
<p>Les textes et images de ce site sont protégés. Toute reproduction sans autorisation écrite est interdite.</p>
<h2>Données personnelles</h2>
<p>Voir notre politique de confidentialité et notre politique de cookies. Vous pouvez exercer vos droits RGPD en écrivant à l'adresse e-mail ci-dessus ; vous pouvez aussi saisir la CNIL.</p>""",
}


def empresa() -> dict[str, Any]:
    import json
    from pathlib import Path
    f = Path(__file__).resolve().parents[1] / "config" / "empresa.json"
    return json.loads(f.read_text(encoding="utf-8")) if f.exists() else {}


def mentions(blog: Blog) -> list[str]:
    """Mentions legales (Franca) com os dados de config/empresa.json: cria ou atualiza a pagina e poe no rodape."""
    import html as _h
    import re
    d = empresa()
    for k in ("empresa", "endereco", "cep_cidade", "email"):
        if not d.get(k):
            raise ValueError(f"config/empresa.json sem '{k}'")
    wp = WordPress(blog)
    txt = MENTIONS["fr"].format(**{k: _h.escape(str(v)) for k, v in d.items()})
    data = {"title": "Mentions légales", "slug": "mentions-legales", "content": txt, "status": "publish", "comment_status": "closed", "ping_status": "closed"}
    atual = _page(wp, "mentions-legales")
    r = wp.session.post(f"{wp.base}/pages/{atual['id']}" if atual else f"{wp.base}/pages", json=data, timeout=60)
    r.raise_for_status()
    page = r.json()
    return [f"Mentions légales {'atualizada' if atual else 'criada'}: {page.get('link')}"]
