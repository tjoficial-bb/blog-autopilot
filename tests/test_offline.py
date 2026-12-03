"""Teste de ponta a ponta SEM internet: Claude, NeuronWriter e WordPress simulados.
Rode com:  python -m pytest tests -q   (ou  python tests/test_offline.py)"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from autopilot import compliance, cta, pipeline, writer  # noqa: E402
from autopilot.config import Blog, Product  # noqa: E402

BLOG = Blog("teste", {
    "url": "https://exemplo.de", "language_code": "de", "country": "DE",
    "neuron_language": "German", "neuron_engine": "google.de", "neuron_project": "p1",
    "use_neuronwriter": True, "model": "x", "word_count_min": 1200, "word_count_max": 2600,
    "min_neuron_score": 70, "max_revisions": 2, "author_name": "Redaktion Test", "publish_status": "draft",
    "posts_per_run": 1, "research": False, "author_persona": "Redaktion", "tone": "Du",
    "affiliate_disclosure": "Werbung: Affiliate-Links.", "medical_disclaimer": "Kein Ersatz für ärztlichen Rat.",
    "wp_user": "u", "wp_password_env": "X",
    "products": [{"id": "moringa", "name": "MoriVita", "hoplink": "https://abc.hop.clickbank.net/",
                  "tracking_param": "tid", "topics": ["moringa"], "selling_points": ["Bio"],
                  "guarantee": "60 Tage Geld-zurück-Garantie", "offer": "3 Dosen = 20 % Rabatt"}],
})

ARTICLE = {
    "h1": "Moringa Wirkung", "seo_title": "Moringa Wirkung: Was ist dran?", "slug": "moringa-wirkung",
    "meta_description": "x" * 140, "excerpt": "e",
    "html": "<p>Intro.</p><div class='bap-summary'><ul><li>a</li></ul></div><!--CTA:top-->"
            "<h2>Was ist Moringa?</h2><p>Moringa heilt alles.</p><!--CTA:mid--><h2>Produkt</h2><p>p</p>"
            "<!--CTA:box--><!--IMG:1--><h2>Fazit</h2><!--IMG:2--><p>f</p><!--CTA:final-->",
    "faq": [{"q": "Ist Moringa sicher?", "a": "Meist ja."}], "tags": ["Moringa"],
    "cta_copy": {"top": {"headline": "H", "text": "T", "button": "Jetzt ansehen"},
                 "mid": {"text": "M", "button": "B"},
                 "box": {"headline": "Box", "bullets": ["1", "2"], "button": "Zum Angebot"},
                 "final": {"headline": "F", "text": "T", "urgency": "Nur solange Vorrat", "button": "Jetzt"},
                 "sticky": {"text": "S", "button": "Go"}},
    "images": [{"photo_query_en": "moringa", "alt": "Moringa Pulver", "caption": "Pulver", "tip": "Tipp eins"},
               {"photo_query_en": "capsules", "alt": "Kapseln", "caption": "Kapseln", "tip": "Tipp zwei"},
               {"photo_query_en": "smoothie", "alt": "Smoothie", "caption": "Smoothie", "tip": "Tipp drei"}],
    "cover_query_en": "moringa", "sources": [{"title": "Verbraucherzentrale", "url": "https://vz.de/x"}],
}


def test_tracking_link():
    p = BLOG.products[0]
    assert p.link("brasmed-moringa-wirkung") == "https://abc.hop.clickbank.net/?tid=brasmedmoringawirkung"
    assert Product("a", "b", "https://x.com/?a=1").link("t1") == "https://x.com/?a=1&tid=t1"


def test_banned_claims():
    hits = compliance.banned_claims(ARTICLE["html"], "de")
    assert hits and "heilt" in hits[0]
    assert not compliance.banned_claims("<p>Moringa kann Teil einer ausgewogenen Ernährung sein.</p>", "de")


def test_cta_injection_and_assembly():
    out = pipeline.assemble(BLOG, ARTICLE, BLOG.products[0], "tesmoringa")
    assert "<!--CTA:" not in out
    assert out.count("tid=tesmoringa") == 5  # top, mid, box, final, sticky
    assert 'rel="nofollow sponsored noopener"' in out
    assert "60 Tage" in out and "20 % Rabatt" in out
    assert "FAQPage" in out and '<p class="bap-disclosure"' in out
    assert out.startswith('<p class="bap-byline"') and '"@type": "Article"' in out and "Quellen" in out
    assert "<!--IMG" not in out


def test_cta_fallback_without_markers():
    html_body = "<p>a</p><p>b</p><h2>1</h2><h2>2</h2><h2>3</h2><p>c</p>"
    out = cta.inject(html_body, ARTICLE["cta_copy"], BLOG.products[0], "t", "de")
    assert out.index("bap-top") < out.index("<h2>1")
    assert "bap-mid" in out and "bap-final" in out


def test_overlap():
    t = "eins zwei drei vier fünf sechs sieben acht neun zehn elf zwölf"
    assert compliance.internal_overlap(f"<p>{t}</p>", [t]) == 1.0
    assert compliance.internal_overlap("<p>ganz anderer text hier ohne bezug zu irgendwas mehr</p>", [t]) == 0.0


def test_full_pipeline(monkeypatch, tmp_path):
    import autopilot.config as config

    monkeypatch.setattr(config, "DATA_DIR", tmp_path)
    monkeypatch.setattr(pipeline, "load_profile", lambda b: {"posts": [{"url": "https://exemplo.de/a", "title": "A"}]})

    scores = iter([55.0, 74.0])

    class FakeNeuron:
        def find_query(self, *a): return None
        def new_query(self, *a): return {"query": "q1"}
        def wait_ready(self, q): return {"status": "ready", "metrics": {"word_count": {"target": 1800}},
                                          "terms": {"content_basic": [{"t": "moringa pulver"}]}}
        def evaluate(self, *a): return next(scores)
        def import_content(self, *a): return 74.0

    posted = {}
    uploads = []
    BLOG.raw["word_count_min"] = 10

    class FakeWP:
        def __init__(self, blog, auth=True): pass
        def all_posts(self): return []
        def upload_media(self, data, name, alt="", caption=""):
            uploads.append(name)
            return {"id": len(uploads), "source_url": f"https://exemplo.de/wp-content/{name}"}
        def create_post(self, **kw):
            posted.update(kw)
            return {"id": 99, "link": "https://exemplo.de/?p=99", "status": "draft"}

    calls = {"revise": 0}

    def fake_revise(blog, art, missing, banned, score, **kw):
        calls["revise"] += 1
        assert "moringa pulver" in missing and banned
        return {"html": art["html"].replace("heilt alles", "ist ein Blattpulver") + "<p>Moringa Pulver</p>",
                "seo_title": art["seo_title"], "meta_description": art["meta_description"], "changes": "ok"}

    monkeypatch.setattr(pipeline, "Neuron", FakeNeuron)
    monkeypatch.setattr(pipeline, "WordPress", FakeWP)
    monkeypatch.setattr(writer, "write_article", lambda *a, **k: {**ARTICLE})
    monkeypatch.setattr(writer, "revise", fake_revise)

    rep = pipeline.run_one(BLOG, keyword="Moringa Wirkung")
    assert calls["revise"] == 1
    assert rep["neuron_score"] == 74.0 and rep["wp_id"] == 99 and not rep["banned_claims_left"]
    assert posted["status"] == "draft" and posted["focus_keyword"] == "Moringa Wirkung"
    assert (tmp_path / "teste" / "articles" / "moringa-wirkung.html").exists()
    assert uploads == ["moringa-wirkung-cover.jpg", "moringa-wirkung-1.jpg", "moringa-wirkung-2.jpg", "moringa-wirkung-3.jpg"]
    assert posted["featured_media"] == 1 and "moringa-wirkung-1.jpg" in posted["content"]
    BLOG.raw["word_count_min"] = 1200


def test_short_article_gets_expanded(monkeypatch, tmp_path):
    import autopilot.config as config
    monkeypatch.setattr(config, "DATA_DIR", tmp_path)
    monkeypatch.setattr(pipeline, "load_profile", lambda b: {"posts": []})
    blog = Blog("t2", {**BLOG.raw, "use_neuronwriter": False, "word_count_min": 2000})
    seen = []

    def fake_revise(b, art, missing, banned, score, min_words=0, words=0):
        seen.append((min_words, words))
        return {"html": art["html"].replace("heilt alles", "ist Pulver") + "<p>" + "wort " * 2100 + "</p>",
                "seo_title": "s", "meta_description": "m", "changes": "expandido"}

    monkeypatch.setattr(writer, "write_article", lambda *a, **k: {**ARTICLE})
    monkeypatch.setattr(writer, "revise", fake_revise)
    rep = pipeline.run_one(blog, keyword="Moringa", dry_run=True)
    assert len(seen) == 1 and seen[0][0] == 2000 and seen[0][1] < 2000
    assert rep["words"] >= 2000


if __name__ == "__main__":
    import pytest
    sys.exit(pytest.main([__file__, "-q"]))


def test_pedidos(monkeypatch, tmp_path):
    import run as runmod
    import autopilot.pipeline as pl
    pasta = tmp_path / "pedidos"
    pasta.mkdir()
    (pasta / "p1.yaml").write_text("artigos:\n  - blog: teste\n    keyword: x review\n    produto: moringa\n")
    calls = []
    monkeypatch.setattr(pl, "run_one", lambda b, keyword, product_id=None, **k: calls.append((b.key, keyword, product_id))
                        or {"url": "u", "words": 2100, "neuron_score": 75})
    monkeypatch.setattr(runmod, "__file__", str(tmp_path / "run.py"))
    try:
        runmod.cmd_pedidos({"teste": BLOG})
    except SystemExit as e:
        assert e.code == 0
    assert calls == [("teste", "x review", "moringa")]
    assert not (pasta / "p1.yaml").exists() and "url: u" in (pasta / "feitos" / "p1.yaml").read_text()


def test_refresh_existing_post(monkeypatch, tmp_path):
    import autopilot.config as config
    from autopilot import refresh
    monkeypatch.setattr(config, "DATA_DIR", tmp_path)
    monkeypatch.setattr(pipeline, "load_profile", lambda b: {"posts": [{"url": "https://exemplo.de/alt/", "title": "Alt"}]})
    blog = Blog("t3", {**BLOG.raw, "use_neuronwriter": False, "word_count_min": 10})
    posted, seen = {}, {}

    class FakeWP:
        def __init__(self, b, auth=True): pass
        def all_posts(self):
            return [{"id": 7, "link": "https://exemplo.de/alt/", "slug": "alt", "title": {"rendered": "Alt"},
                     "content": {"rendered": "<p>kurz</p>"}},
                    {"id": 8, "link": "https://exemplo.de/lang/", "slug": "lang", "title": {"rendered": "Lang"},
                     "content": {"rendered": "<p>" + "wort " * 3000 + "</p>"}}]
        def get_post(self, i): return {"content": {"raw": "<p>kurz raw</p>"}}
        def upload_media(self, *a, **k): return {"id": 5, "source_url": "u.jpg"}
        def create_post(self, **kw):
            posted.update(kw)
            return {"id": 99, "status": "draft"}

    def fake_write(b, item, brief, product, links, notes, existing=None):
        seen["existing"], seen["links"] = existing, links
        return {**ARTICLE, "html": ARTICLE["html"].replace("heilt alles", "ist Pulver"), "slug": "neuer-slug"}

    monkeypatch.setattr(refresh, "WordPress", FakeWP)
    monkeypatch.setattr(pipeline, "WordPress", FakeWP)
    monkeypatch.setattr(refresh, "gsc_queries", lambda b: [])
    import autopilot.own_brief as ob
    monkeypatch.setattr(ob, "build", lambda b, k: {"source": "claude", "content_terms": [{"t": "kurz", "uses": "1"}], "entities": [], "h2_terms": []})
    monkeypatch.setattr(refresh.llm, "structured", lambda *a, **k: {"keyword": "alt thema", "product_id": "moringa"})
    monkeypatch.setattr(writer, "write_article", fake_write)
    monkeypatch.setattr(writer, "revise", lambda b, art, *a, **k: {"html": art["html"] + "<p>kurz</p>",
                        "seo_title": art["seo_title"], "meta_description": art["meta_description"], "changes": "x"})
    rep = refresh.refresh_one(blog)
    assert seen["existing"]["id"] == 7 and seen["existing"]["html"] == "<p>kurz raw</p>"  # o mais curto primeiro
    assert all(l["url"] != "https://exemplo.de/alt/" for l in seen["links"])
    assert posted["slug"] == "alt" and posted["replaces"] == 7 and posted["title"].startswith("🔄")
    assert rep["refreshed_post"] == 7
    assert [c["id"] for c in refresh.candidates(blog)] == [8]  # nao repete o mesmo post


def test_dataforseo_opportunities(monkeypatch):
    from autopilot import dataforseo

    def fake_post(path, payload):
        if "keywords_for_keywords" in path:
            return [{"keyword": "diabetes", "search_volume": 90000}, {"keyword": "medicamento para diabetes",
                     "search_volume": 2400}, {"keyword": "x raro", "search_volume": 10}]
        return [{"items": [{"keyword": "diabetes", "keyword_difficulty": 85},
                           {"keyword": "medicamento para diabetes", "keyword_difficulty": 12}]}]

    monkeypatch.setattr(dataforseo, "_post", fake_post)
    res = dataforseo.opportunities(["diabetes"], "MX", "es")
    assert [r["keyword"] for r in res] == ["medicamento para diabetes", "diabetes"]
    assert res[0]["difficulty"] == 12


def test_digistore_links():
    from autopilot import digistore
    assert digistore.promolink(220831) == "https://www.checkout-ds24.com/redir/220831/mourabh"
    p = Product("x", "X", digistore.promolink(220831), network="digistore24")
    assert p.link("bras-prostata-was") == "https://www.checkout-ds24.com/redir/220831/mourabh/brasprostatawas"
    n = digistore.normalize({"product_id": "5", "name": "Prost", "language": "de", "affiliate_commission": 50})
    assert n["link"].endswith("/5/mourabh") and n["commission"] == 50


def test_own_brief_coverage_and_budget(monkeypatch, tmp_path):
    import autopilot.own_brief as ob
    monkeypatch.setattr(ob, "USAGE_FILE", tmp_path / "u.json")
    assert ob.neuron_credits_left(75) == 75
    ob.register_neuron_use(); ob.register_neuron_use()
    assert ob.neuron_credits_left(75) == 73
    b = {"content_terms": [{"t": "prostata", "uses": "3"}, {"t": "kürbiskerne", "uses": "2"}], "entities": ["Phytosterole"], "h2_terms": []}
    assert ob.coverage_score(b, "Kürbiskerne und Prostata") == 66.7


def test_patch_revision(monkeypatch):
    from autopilot import llm as L
    art = {"html": "<p>Moringa heilt alles.</p><h2>Wirkung</h2><p>a</p><h2>Fazit</h2><p>b</p>",
           "seo_title": "t", "meta_description": "m"}
    monkeypatch.setattr(L, "structured", lambda *a, **k: {
        "inserts": [{"after_heading": "Wirkung", "html": "<p>NEU</p>"}, {"after_heading": "nicht da", "html": "<p>X</p>"}],
        "replacements": [{"old": "heilt alles", "new": "ist ein Blattpulver"}],
        "seo_title": "t2", "meta_description": "m2", "changes": "ok"})
    out = writer.revise(BLOG, art, ["x"], ["heilt"], 50)
    assert "heilt" not in out["html"] and out["html"].index("NEU") < out["html"].index("<h2>Fazit")
    assert out["html"].index("<p>X</p>") < out["html"].index("<h2>Fazit") and out["seo_title"] == "t2"
