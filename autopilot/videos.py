"""Video proprio de cada artigo: roteiro (Claude) + voz (edge-tts) + imagens/legendas (Pillow) + montagem (ffmpeg).
O MP4 sobe na biblioteca de midia do proprio site e entra no post com o schema VideoObject (miniatura com play no Google).
Marca <!-- bap-video --> no post: nunca duplica; kw "refazer" troca o video."""
from __future__ import annotations

import asyncio
import html as _h
import io
import re
import subprocess
import tempfile
from datetime import datetime, timezone
from pathlib import Path

import requests
from PIL import Image, ImageDraw, ImageFilter, ImageFont

from . import llm
from .config import ROOT, Blog
from .storage import read_json, registrar, write_json
from .wordpress import WordPress, strip_html

W, H = 1280, 720
FONT_B = str(ROOT / "assets/fonts/DejaVuSans-Bold.ttf")
FONT_R = str(ROOT / "assets/fonts/DejaVuSans.ttf")
VOZ = {"de": "de-DE-KatjaNeural", "fr": "fr-FR-DeniseNeural", "en": "en-US-JennyNeural", "es": "es-MX-DaliaNeural", "pt": "pt-BR-FranciscaNeural"}
LANG = {"de": "alemão", "fr": "francês", "en": "inglês", "es": "espanhol (México)", "pt": "português (Brasil)", "pl": "polonês"}
AVISO = {"de": "Allgemeine Information, ersetzt keine ärztliche Beratung.", "fr": "Information générale, ne remplace pas un avis médical.",
         "en": "General information, not a substitute for medical advice.", "es": "Información general, no sustituye la consulta médica.",
         "pt": "Informação geral, não substitui consulta médica.", "pl": "Informacja ogólna, nie zastępuje porady lekarskiej."}
LER = {"de": "Den ganzen Artikel lesen", "fr": "Lisez l'article complet", "en": "Read the full article", "es": "Lee el artículo completo", "pt": "Leia o artigo completo"}

SCHEMA = {"type": "object", "properties": {
    "titulo": {"type": "string"}, "descricao": {"type": "string"},
    "cenas": {"type": "array", "items": {"type": "object", "properties": {"tela": {"type": "string"}, "fala": {"type": "string"}},
                                          "required": ["tela", "fala"], "additionalProperties": False}}},
    "required": ["titulo", "descricao", "cenas"], "additionalProperties": False}


STOP = {
    "de": {"und", "der", "die", "das", "nicht", "ist", "ein", "mit", "für", "bei", "sie", "zu", "den", "auf"},
    "fr": {"et", "le", "la", "les", "des", "est", "pour", "une", "un", "pas", "que", "vous", "dans"},
    "en": {"the", "and", "is", "of", "to", "for", "with", "you", "can", "that", "are", "in"},
    "es": {"y", "el", "la", "los", "las", "de", "es", "para", "con", "una", "que", "no", "puede"},
    "pt": {"e", "o", "a", "os", "as", "de", "é", "para", "com", "uma", "que", "não", "pode", "em"},
}


def _no_idioma(texto: str, lang: str) -> bool:
    palavras = re.findall(r"[^\W\d_]+", texto.lower())
    if len(palavras) < 8:
        return True
    pontos = {k: sum(1 for w in palavras if w in v) for k, v in STOP.items()}
    return max(pontos, key=pontos.get) == lang


def _roteiro(blog: Blog, titulo: str, texto: str, saude: bool) -> dict:
    lang = LANG.get(blog.language_code, "inglês")
    for tentativa in (1, 2, 3):
        r = llm.structured(
            f"LANGUAGE RULE: write EVERY field of the answer (titulo, descricao, and each tela and fala) in {lang.upper()} only, "
            f"the same language as the article. Never Portuguese unless the article is Portuguese.\n\n"
            "Crie o roteiro de um video curto (45 a 70 segundos) a partir do artigo abaixo.\n"
            "Formato: 5 cenas. Cena 1: gancho que prende a atencao (uma pergunta ou dado do artigo). Cenas 2 a 4: um ponto util cada, concreto. "
            "Cena 5: fechamento convidando a ler o artigo completo.\n"
            "Para cada cena: 'tela' = titulo curto na tela (ate 45 caracteres) e 'fala' = narracao (1 a 2 frases, ate 28 palavras, natural, falada).\n"
            "Use SOMENTE informacoes que estao no artigo; nao invente numeros nem dosagens; nao prometa cura nem resultado garantido.\n"
            "Tambem devolva 'titulo' do video (ate 70 caracteres) e 'descricao' (ate 200 caracteres).\n\n"
            f"ARTIGO: {titulo}\n{texto[:7000]}",
            SCHEMA, model=blog.model, max_tokens=2500, tag="video-roteiro")
        todo = " ".join([r["titulo"], r["descricao"]] + [c["tela"] + " " + c["fala"] for c in r["cenas"]])
        if _no_idioma(todo, blog.language_code):
            return r
    raise RuntimeError(f"o roteiro nao saiu em {lang} depois de 3 tentativas")


async def _tts(texto: str, voz: str, saida: Path) -> None:
    import edge_tts
    await edge_tts.Communicate(texto, voz, rate="-4%").save(str(saida))


def _dur(p: Path) -> float:
    r = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(p)], capture_output=True, text=True)
    return float(r.stdout.strip() or 0)


def _quebrar(d: ImageDraw.ImageDraw, texto: str, fonte, largura: int) -> list[str]:
    linhas, atual = [], ""
    for p in texto.split():
        t = (atual + " " + p).strip()
        if d.textlength(t, font=fonte) <= largura:
            atual = t
        else:
            linhas.append(atual)
            atual = p
    if atual:
        linhas.append(atual)
    return linhas


def _quadro(fundo: Image.Image, tela: str, fala: str, n: int, total: int, marca: str) -> Image.Image:
    img = fundo.copy().filter(ImageFilter.GaussianBlur(3))
    esc = Image.new("RGBA", (W, H), (8, 20, 30, 150))
    img = Image.alpha_composite(img.convert("RGBA"), esc)
    d = ImageDraw.Draw(img)
    fb = ImageFont.truetype(FONT_B, 62)
    linhas = _quebrar(d, tela, fb, W - 220)[:3]
    y = 210
    for l in linhas:
        d.text((110, y), l, font=fb, fill=(255, 255, 255))
        y += 78
    d.rectangle([110, y + 6, 230, y + 12], fill=(255, 190, 40))
    fr = ImageFont.truetype(FONT_R, 30)
    y += 40
    for l in _quebrar(d, fala, fr, W - 220)[:5]:
        d.text((110, y), l, font=fr, fill=(225, 232, 238))
        y += 42
    d.text((110, H - 70), marca, font=ImageFont.truetype(FONT_B, 24), fill=(255, 190, 40))
    d.rectangle([0, H - 10, int(W * n / total), H], fill=(255, 190, 40))
    return img.convert("RGB")


def _fundo(url: str) -> Image.Image:
    try:
        im = Image.open(io.BytesIO(requests.get(url, timeout=40).content)).convert("RGB")
    except Exception:  # noqa: BLE001
        return Image.new("RGB", (W, H), (20, 60, 80))
    r = max(W / im.width, H / im.height)
    im = im.resize((int(im.width * r) + 1, int(im.height * r) + 1))
    return im.crop(((im.width - W) // 2, (im.height - H) // 2, (im.width - W) // 2 + W, (im.height - H) // 2 + H))


def _montar(cenas: list[dict], fundo: Image.Image, voz: str, marca: str, pasta: Path) -> tuple[Path, Path, float, bool]:
    total, partes, com_voz = len(cenas), [], True
    poster = pasta / "poster.jpg"
    for i, c in enumerate(cenas, 1):
        png = pasta / f"c{i}.png"
        q = _quadro(fundo, c["tela"], c["fala"], i, total, marca)
        q.save(png)
        if i == 1:
            q.save(poster, quality=88)
        mp3 = pasta / f"c{i}.mp3"
        dur = 0.0
        if com_voz:
            try:
                asyncio.run(_tts(c["fala"], voz, mp3))
                dur = _dur(mp3)
            except Exception as e:  # noqa: BLE001
                print(f"  voz falhou ({type(e).__name__}: {str(e)[:80]}): video sem narracao")
                com_voz = False
        if not com_voz or dur <= 0:
            com_voz = False
            dur = max(4.0, len(c["fala"].split()) * 0.42)
        dur += 0.7
        frames = int(dur * 25)
        out = pasta / f"c{i}.mp4"
        cmd = ["ffmpeg", "-y", "-loglevel", "error", "-i", str(png)]
        if com_voz:
            cmd += ["-i", str(mp3)]
        else:
            cmd += ["-f", "lavfi", "-i", "anullsrc=r=24000:cl=mono"]
        cmd += ["-vf", f"zoompan=z='min(zoom+0.0007,1.12)':d={frames}:s={W}x{H}:fps=25,format=yuv420p", "-t", f"{dur:.2f}",
                "-c:v", "libx264", "-preset", "veryfast", "-crf", "27", "-c:a", "aac", "-b:a", "96k", "-ar", "24000", "-ac", "1", "-shortest", str(out)]
        subprocess.run(cmd, check=True)
        partes.append(out)
    lista = pasta / "lista.txt"
    lista.write_text("".join(f"file '{p.name}'\n" for p in partes))
    final = pasta / "video.mp4"
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "concat", "-safe", "0", "-i", str(lista), "-c", "copy", "-movflags", "+faststart", str(final)], check=True)
    return final, poster, _dur(final), com_voz


def _iso(seg: float) -> str:
    return f"PT{int(seg // 60)}M{int(seg % 60)}S"


def _cta(blog: Blog, raw: str) -> str:
    """Botao logo abaixo do video: o mesmo link de afiliado que o artigo ja usa; em site de servico, o WhatsApp; senao, 'ler o artigo'."""
    lang = blog.language_code
    txt = {"de": "Jetzt ansehen", "fr": "Voir maintenant", "en": "Check it out", "es": "Ver ahora", "pt": "Chamar no WhatsApp"}
    lerx = {"de": "Weiterlesen", "fr": "Continuer la lecture", "en": "Keep reading", "es": "Seguir leyendo", "pt": "Continuar lendo"}
    estilo = ("display:inline-block;background:#e8590c;color:#fff;font-weight:800;font-size:17px;padding:14px 28px;border-radius:10px;"
              "text-decoration:none;box-shadow:0 5px 0 #c2410c;line-height:1.2")
    from .storage import read_json as _rj
    lead = _rj(blog.data_dir / "preferencias.json", {}).get("lead") or {}
    if lead.get("ativo") and lead.get("whatsapp"):
        import urllib.parse as _u
        href = f"https://wa.me/{lead['whatsapp']}?text=" + _u.quote(lead.get("mensagem") or "")
        return f'<p class="bap-video-cta" style="text-align:center;margin:10px 0 24px"><a href="{href}" target="_blank" rel="noopener" style="{estilo}">{txt["pt"]} &rarr;</a></p>\n'
    m = re.search(r'<a[^>]+class="bap-btn"[^>]*href="([^"]+)"[^>]*>(.*?)</a>', raw, re.S) or re.search(r'<a[^>]+href="([^"]+)"[^>]*class="bap-btn"[^>]*>(.*?)</a>', raw, re.S)
    if m:
        rotulo = _h.unescape(re.sub(r"<[^>]+>|&rarr;", "", m.group(2))).strip() or txt.get(lang, txt["en"])
        return (f'<p class="bap-video-cta" style="text-align:center;margin:10px 0 24px"><a href="{m.group(1)}" target="_blank" rel="nofollow sponsored noopener" '
                f'style="{estilo}">{_h.escape(rotulo)} &rarr;</a></p>\n')
    h2 = re.search(r"<h2[^>]*>", raw)
    return (f'<p class="bap-video-cta" style="text-align:center;margin:10px 0 24px"><a href="#" onclick="var h=document.querySelector(\'.entry-content h2\');if(h){{h.scrollIntoView({{behavior:\'smooth\'}})}}return false" '
            f'style="{estilo}">{lerx.get(lang, lerx["en"])} &darr;</a></p>\n') if h2 else ""


def _bloco(titulo: str, desc: str, url_video: str, url_poster: str, seg: float, pagina: str, cta: str = "") -> str:
    import json
    schema = {"@context": "https://schema.org", "@type": "VideoObject", "name": titulo, "description": desc, "thumbnailUrl": [url_poster],
              "uploadDate": datetime.now(timezone.utc).isoformat(timespec="seconds"), "duration": _iso(seg), "contentUrl": url_video,
              "embedUrl": pagina}
    return ('<!-- bap-video -->\n<figure class="bap-video" style="margin:22px 0"><video controls preload="none" playsinline '
            f'poster="{url_poster}" style="width:100%;border-radius:10px" src="{url_video}"></video>'
            f'<figcaption style="font-size:.85rem;color:#5f6f66">{_h.escape(titulo)}</figcaption></figure>\n' + cta +
            f'<script type="application/ld+json">{json.dumps(schema, ensure_ascii=False)}</script>\n<!-- /bap-video -->\n')


def _inserir(raw: str, bloco: str) -> str:
    raw = re.sub(r"<!-- bap-video -->.*?<!-- /bap-video -->\s*", "", raw, flags=re.S)
    m = re.search(r"<h2[\s>]", raw)
    return raw[:m.start()] + bloco + raw[m.start():] if m else bloco + raw


def criar(blog: Blog, post: dict, refazer: bool = False) -> str:
    wp = WordPress(blog)
    full = wp.get_post(post["id"])
    raw = full["content"]["raw"]
    if "<!-- bap-video -->" in raw and not refazer:
        return "ja tem video"
    titulo = _h.unescape(re.sub(r"<[^>]+>", "", full["title"]["rendered"] if "rendered" in full["title"] else full["title"]["raw"]))
    texto = strip_html(re.sub(r"<script.*?</script>|<!--.*?-->", " ", raw, flags=re.S))
    from .areas import area as _area
    saude = _area(blog) == "info" and blog.key != "thedogbehaviorexpert"
    llm.checar_orcamento()
    r = _roteiro(blog, titulo, texto, saude)
    cenas = [c for c in r["cenas"] if c["fala"].strip()][:6]
    if len(cenas) < 3:
        return "roteiro curto demais"
    if saude:
        cenas[-1]["fala"] = cenas[-1]["fala"].rstrip() + " " + AVISO.get(blog.language_code, AVISO["en"])
    cenas[-1]["tela"] = LER.get(blog.language_code, LER["en"])
    capa = ""
    if full.get("featured_media"):
        try:
            capa = wp.session.get(f"{wp.base}/media/{full['featured_media']}", timeout=40).json().get("source_url", "")
        except Exception:  # noqa: BLE001
            pass
    marca = blog.url.replace("https://", "").replace("http://", "").strip("/")
    with tempfile.TemporaryDirectory() as td:
        pasta = Path(td)
        mp4, poster, seg, voz = _montar(cenas, _fundo(capa) if capa else Image.new("RGB", (W, H), (20, 60, 80)), VOZ.get(blog.language_code, "en-US-JennyNeural"), marca, pasta)
        slug = full.get("slug") or str(post["id"])
        m_v = wp.upload_media(mp4.read_bytes(), f"{slug}-video.mp4", alt=r["titulo"], mime="video/mp4")
        m_p = wp.upload_media(poster.read_bytes(), f"{slug}-video-poster.jpg", alt=r["titulo"])
    url_v, url_p = m_v["source_url"], m_p["source_url"]
    wp.update_post(post["id"], {"content": _inserir(raw, _bloco(r["titulo"][:100], r["descricao"][:240], url_v, url_p, seg, full.get("link", ""), _cta(blog, re.sub(r"<!-- bap-video -->.*?<!-- /bap-video -->", "", raw, flags=re.S))))})
    reg = read_json(blog.data_dir / "videos.json", {})
    reg[str(post["id"])] = {"quando": datetime.now().isoformat(timespec="seconds"), "url": full.get("link"), "video": url_v, "segundos": round(seg), "voz": voz, "titulo": r["titulo"]}
    write_json(blog.data_dir / "videos.json", reg)
    return f"video de {round(seg)}s ({'com voz' if voz else 'sem voz'}): {url_v}"


def escolher(blog: Blog, n: int, so_sem_video: bool = False) -> list[dict]:
    """Os posts publicados com mais busca (volume da palavra principal); posts dos ultimos 7 dias entram primeiro."""
    from datetime import timedelta
    wp = WordPress(blog)
    kp = read_json(blog.data_dir / "seo.json", {}).get("kw_principal") or {}
    reg = read_json(blog.data_dir / "videos.json", {})
    posts = [p for p in wp.all_posts() if not (so_sem_video and str(p["id"]) in reg)]
    recente = (datetime.now() - timedelta(days=7)).strftime("%Y-%m-%d")
    guia = lambda p: "bap-lx" in str((p.get("content") or {}).get("rendered") or "") or "bap-amz" in str((p.get("content") or {}).get("rendered") or "")  # noqa: E731
    ordem = sorted(posts, key=lambda p: (not guia(p), str(p.get("date", ""))[:10] < recente, -((kp.get(p["link"]) or {}).get("vol") or 0)))  # guias de compra primeiro
    return [{"id": p["id"], "link": p["link"]} for p in ordem[:n]]


def automatico(blog: Blog, limite: int = 3) -> list[str]:
    """Rotina diaria: videos para os posts novos (e depois para os antigos), ate o limite do dia."""
    reg = read_json(blog.data_dir / "videos.json", {})
    hoje = datetime.now().strftime("%Y-%m-%d")
    resta = limite - sum(1 for v in reg.values() if str(v.get("quando", ""))[:10] == hoje)
    if resta <= 0:
        return []
    return [f"{p['link']}: {_run1(blog, p)}" for p in escolher(blog, resta, so_sem_video=True)]


def _run1(blog: Blog, p: dict, refazer: bool = False) -> str:
    try:
        return criar(blog, p, refazer)
    except Exception as e:  # noqa: BLE001
        return f"ERRO {type(e).__name__}: {str(e)[:140]}"


def rodar(blog: Blog, kw: str = "", ate: float | None = None) -> list[str]:
    import time
    refazer = "refazer" in kw
    kw = kw.replace("refazer", "").strip()
    if kw.startswith("http"):
        wp = WordPress(blog)
        alvo = [{"id": p["id"], "link": p["link"]} for p in wp.all_posts() if p["link"].rstrip("/") == kw.rstrip("/")]
    elif kw == "existentes":  # refaz os videos ja criados (idioma/CTA): todo post que tem o bloco de video
        refazer = True
        alvo = [{"id": p["id"], "link": p["link"]} for p in WordPress(blog).all_posts() if "bap-video" in ((p.get("content") or {}).get("rendered") or "") and "bap-video-cta" not in ((p.get("content") or {}).get("rendered") or "")]
    elif kw == "todos":
        alvo = escolher(blog, 9999, so_sem_video=True)
    else:
        alvo = escolher(blog, int(kw) if kw.isdigit() else 5)
    out = []
    for p in alvo:
        if ate and time.time() > ate:
            out.append("tempo da execucao acabou: rode de novo para continuar")
            break
        out.append(f"{p['link']}: {_run1(blog, p, refazer)}")
    if any("video de" in o for o in out):
        registrar(blog.data_dir, "videos", f"{sum('video de' in o for o in out)} videos criados e colocados nos posts", blog.url, out[:10])
    return out or ["nenhum post"]
