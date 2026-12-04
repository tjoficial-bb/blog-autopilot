"""Diagramacao dos artigos: componentes visuais com estilo embutido (funciona em qualquer tema).

O Claude escreve usando classes simples (bap-tip, bap-warning, bap-proscons...);
este modulo transforma em blocos bonitos, cria o sumario clicavel, deixa tabelas e
FAQ elegantes e quebra paragrafos longos demais.
"""
from __future__ import annotations

import html as h
import re
import unicodedata

ACCENT = "#e8590c"
INK = "#1c1917"
MUTED = "#57534e"

LBL = {
    "toc": {"de": "Inhaltsverzeichnis", "fr": "Sommaire", "en": "Table of contents", "es": "Índice", "pt": "Sumário"},
    "tip": {"de": "Tipp", "fr": "Astuce", "en": "Tip", "es": "Consejo", "pt": "Dica"},
    "warn": {"de": "Wichtig", "fr": "Important", "en": "Important", "es": "Importante", "pt": "Importante"},
    "pros": {"de": "Vorteile", "fr": "Points forts", "en": "Pros", "es": "Ventajas", "pt": "Pontos fortes"},
    "cons": {"de": "Nachteile", "fr": "Points faibles", "en": "Cons", "es": "Desventajas", "pt": "Pontos fracos"},
    "read": {"de": "Min. Lesezeit", "fr": "min de lecture", "en": "min read", "es": "min de lectura", "pt": "min de leitura"},
}

COMPONENT_GUIDE = """
DIAGRAMAÇÃO (o artigo precisa ser bonito e gostoso de ler, não um bloco de texto):
- Parágrafos curtos: 2-3 frases. Um H2 a cada ~250-300 palavras, H3 quando ajudar.
- Negrito só em 1-2 expressões-chave por seção.
- Use estes componentes HTML (exatamente com estas classes), espalhados pelo texto:
  <div class="bap-tip"><p>dica prática curta</p></div>                      (2-3 no artigo)
  <div class="bap-warning"><p>quando procurar médico / contraindicação</p></div>   (1-2)
  <div class="bap-keyfacts"><div><strong>NÚMERO</strong><span>legenda</span></div>…</div>  (3 fatos com número e fonte nas notas; 1 vez)
  <div class="bap-proscons"><div class="bap-pros"><ul><li>…</li></ul></div><div class="bap-cons"><ul><li>…</li></ul></div></div>  (na seção do produto ou comparação)
  <ol class="bap-steps"><li><strong>Passo</strong> explicação</li>…</ol>     (quando houver passo a passo)
  <blockquote class="bap-quote">frase de destaque curta</blockquote>          (no máximo 1)
- Tabelas: sempre com <thead>, cabeçalhos curtos.
"""


def _slug(text: str) -> str:
    t = unicodedata.normalize("NFKD", h.unescape(re.sub(r"<[^>]+>", "", text)))
    t = t.encode("ascii", "ignore").decode().lower()
    t = re.sub(r"[^a-z0-9]+", "-", t).strip("-")
    if len(t) > 60:  # corta no fim de uma palavra, nunca no meio
        t = t[:61].rsplit("-", 1)[0]
    return t or "abschnitt"


def _style_components(body: str, lang: str) -> str:
    tip, warn = LBL["tip"].get(lang, "Tip"), LBL["warn"].get(lang, "Important")
    pros, cons = LBL["pros"].get(lang, "Pros"), LBL["cons"].get(lang, "Cons")
    box = "border-radius:14px;padding:16px 20px;margin:26px 0;"
    body = body.replace('<div class="bap-tip">',
                        f'<div class="bap-tip" style="{box}background:#ecfdf5;border-left:5px solid #10b981;">'
                        f'<p style="margin:0 0 6px;font-weight:800;color:#047857;">💡 {tip}</p>')
    body = body.replace('<div class="bap-warning">',
                        f'<div class="bap-warning" style="{box}background:#fef2f2;border-left:5px solid #ef4444;">'
                        f'<p style="margin:0 0 6px;font-weight:800;color:#b91c1c;">⚠️ {warn}</p>')
    body = body.replace('<div class="bap-summary">',
                        f'<div class="bap-summary" style="{box}background:#f5f5f4;border:1px solid #e7e5e4;">')
    body = body.replace('<div class="bap-keyfacts">',
                        '<div class="bap-keyfacts" style="display:grid;grid-template-columns:repeat(auto-fit,minmax(170px,1fr));'
                        'gap:14px;margin:28px 0;">')
    body = re.sub(r"<div>\s*<strong>(.*?)</strong>\s*<span>(.*?)</span>\s*</div>",
                  r'<div style="background:#fff7ed;border-radius:14px;padding:16px;text-align:center;">'
                  rf'<strong style="display:block;font-size:30px;line-height:1.1;color:{ACCENT};">\1</strong>'
                  rf'<span style="display:block;margin-top:6px;font-size:14px;color:{MUTED};">\2</span></div>',
                  body, flags=re.S)
    body = body.replace('<div class="bap-proscons">',
                        '<div class="bap-proscons" style="display:grid;grid-template-columns:repeat(auto-fit,minmax(240px,1fr));'
                        'gap:16px;margin:26px 0;">')
    body = body.replace('<div class="bap-pros">',
                        f'<div class="bap-pros" style="{box}margin:0;background:#f0fdf4;border:1px solid #bbf7d0;">'
                        f'<p style="margin:0 0 6px;font-weight:800;color:#15803d;">✔ {pros}</p>')
    body = body.replace('<div class="bap-cons">',
                        f'<div class="bap-cons" style="{box}margin:0;background:#fff1f2;border:1px solid #fecdd3;">'
                        f'<p style="margin:0 0 6px;font-weight:800;color:#be123c;">✖ {cons}</p>')
    body = body.replace('<ol class="bap-steps">',
                        '<ol class="bap-steps" style="counter-reset:step;list-style:none;padding:0;margin:26px 0;">')
    body = re.sub(r'(<ol class="bap-steps"[^>]*>)(.*?)(</ol>)',
                  lambda m: m.group(1) + m.group(2).replace(
                      "<li>", '<li style="position:relative;padding:14px 16px 14px 62px;margin:0 0 10px;background:#fafaf9;'
                              'border-radius:12px;border:1px solid #e7e5e4;">'
                              f'<span style="position:absolute;left:16px;top:12px;width:32px;height:32px;border-radius:50%;'
                              f'background:{ACCENT};color:#fff;font-weight:800;text-align:center;line-height:32px;">#</span>')
                  + m.group(3), body, flags=re.S)
    # numerar os passos
    def _num(m: re.Match) -> str:
        n = iter(range(1, 100))
        return re.sub(r">#</span>", lambda _: f">{next(n)}</span>", m.group(0))
    body = re.sub(r'<ol class="bap-steps".*?</ol>', _num, body, flags=re.S)
    body = body.replace('<blockquote class="bap-quote">',
                        f'<blockquote class="bap-quote" style="margin:30px 0;padding:6px 0 6px 22px;border-left:5px solid {ACCENT};'
                        f'font-size:22px;line-height:1.45;font-style:italic;color:{INK};">')
    # tabelas
    body = re.sub(r"<table(?![^>]*style)", '<table style="width:100%;border-collapse:collapse;margin:0;font-size:15px;"', body)
    body = re.sub(r"(<table[^>]*>.*?</table>)",
                  r'<div class="bap-table" style="overflow-x:auto;margin:26px 0;border:1px solid #e7e5e4;border-radius:12px;">\1</div>',
                  body, flags=re.S)
    body = re.sub(r"<th(?![^>]*style)(\b[^>]*)?>",
                  lambda m: f'<th{m.group(1) or ""} style="background:{INK};color:#fff;text-align:left;padding:11px 14px;font-weight:700;">', body)
    body = re.sub(r"<td(?![^>]*style)(\b[^>]*)?>",
                  lambda m: f'<td{m.group(1) or ""} style="padding:10px 14px;border-top:1px solid #e7e5e4;vertical-align:top;">', body)
    return body


def _toc(body: str, lang: str) -> str:
    heads = list(re.finditer(r"<h2([^>]*)>(.*?)</h2>", body, flags=re.S))
    if len(heads) < 4:
        return body
    used: set[str] = set()
    items = []
    def add_id(m: re.Match) -> str:
        attrs, text = m.group(1), m.group(2)
        if "id=" in attrs:
            return m.group(0)
        sid = _slug(text)
        while sid in used:
            sid += "-2"
        used.add(sid)
        items.append((sid, re.sub(r"<[^>]+>", "", text)))
        return f'<h2 id="{sid}"{attrs}>{text}</h2>'
    body = re.sub(r"<h2([^>]*)>(.*?)</h2>", add_id, body, flags=re.S)
    li = "".join(f'<li style="margin:4px 0;"><a href="#{s}" style="color:{INK};text-decoration:none;">{t}</a></li>'
                 for s, t in items)
    toc = (f'<details class="bap-toc" open style="margin:24px 0;padding:14px 20px;border:1px solid #e7e5e4;'
           f'border-radius:14px;background:#fafaf9;"><summary style="cursor:pointer;font-weight:800;color:{INK};">'
           f'📑 {LBL["toc"].get(lang, "Contents")}</summary><ol style="margin:10px 0 0;padding-left:22px;">{li}</ol></details>')
    # sumario logo apos o primeiro bloco de resumo (ou antes do primeiro H2)
    first_h2 = body.find("<h2")
    return body[:first_h2] + toc + body[first_h2:] if first_h2 >= 0 else body


def _split_long_paragraphs(body: str, max_words: int = 90) -> str:
    def split(m: re.Match) -> str:
        inner = m.group(1)
        if len(re.sub(r"<[^>]+>", "", inner).split()) <= max_words or "<" in inner.replace("<strong>", "").replace(
                "</strong>", "").replace("<em>", "").replace("</em>", "").replace("<a ", "").replace("</a>", ""):
            return m.group(0)
        sents = re.split(r"(?<=[.!?])\s+", inner)
        half = max(1, len(sents) // 2)
        return f"<p>{' '.join(sents[:half])}</p><p>{' '.join(sents[half:])}</p>"
    return re.sub(r"<p>(.*?)</p>", split, body, flags=re.S)


def reading_minutes(text_words: int) -> int:
    return max(1, round(text_words / 220))


def decorate(body: str, lang: str) -> str:
    body = _split_long_paragraphs(body)
    body = _style_components(body, lang)
    body = _toc(body, lang)
    # respiro tipografico nos titulos
    body = re.sub(r"<h2(?![^>]*style)([^>]*)>", r'<h2\1 style="margin-top:44px;">', body)
    return body


def faq_html(faq: list[dict[str, str]], title: str) -> str:
    items = "".join(
        f'<details style="border-bottom:1px solid #e7e5e4;padding:14px 0;"><summary style="cursor:pointer;'
        f'font-weight:700;font-size:17px;color:{INK};">{h.escape(f["q"])}</summary>'
        f'<p style="margin:10px 0 0;color:{MUTED};">{h.escape(f["a"])}</p></details>'
        for f in faq)
    return f'<h2 id="{_slug(title)}" style="margin-top:44px;">{h.escape(title)}</h2><div class="bap-faq">{items}</div>'
