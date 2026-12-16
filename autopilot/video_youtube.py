"""Padrao de destaque no Google: video do YouTube dentro de cada artigo (ao lado do video proprio, quando houver).
Busca no YouTube o video mais relevante e embutivel no idioma/pais do site, confere com o LLM se combina com o artigo
(sem conteudo de cura milagrosa, venda de remedio ou polemica) e poe um bloco leve (miniatura com play, carrega o player so no clique)
com o schema VideoObject depois da introducao. Marca <!-- bap-yt -->: nunca duplica. Acao `video-yt [blog] [limite]`."""
from __future__ import annotations

import html as _h
import json
import re
from datetime import datetime, timezone

import requests

from . import llm, youtube
from .config import Blog
from .storage import read_json, write_json
from .wordpress import WordPress

SCHEMA = {"type": "object", "properties": {"escolha": {"type": "integer", "description": "indice do melhor video, ou -1 se nenhum serve"}},
          "required": ["escolha"]}
LEGENDA = {"en": "Video: ", "de": "Video: ", "fr": "Vidéo : ", "es": "Vídeo: ", "pl": "Wideo: ", "pt": "Vídeo: "}


def _buscar(tok: str, q: str, lang: str, pais: str) -> list[dict]:
    r = requests.get("https://www.googleapis.com/youtube/v3/search", headers={"Authorization": f"Bearer {tok}"}, timeout=40,
                     params={"part": "snippet", "q": q, "type": "video", "videoEmbeddable": "true", "videoSyndicated": "true", "safeSearch": "strict",
                             "relevanceLanguage": lang, "regionCode": pais, "maxResults": 6})
    if r.status_code == 403:
        raise RuntimeError("token do YouTube sem permissao de busca (gere de novo com o acesso youtube.readonly) ou cota do dia esgotada")
    r.raise_for_status()
    return [{"id": i["id"]["videoId"], "titulo": i["snippet"]["title"], "canal": i["snippet"]["channelTitle"], "desc": i["snippet"]["description"][:160],
             "data": i["snippet"]["publishedAt"]} for i in r.json().get("items", [])]


def _bloco(v: dict, lang: str) -> str:
    thumb = f"https://i.ytimg.com/vi/{v['id']}/hqdefault.jpg"
    schema = {"@context": "https://schema.org", "@type": "VideoObject", "name": v["titulo"][:110], "description": (v["desc"] or v["titulo"])[:240],
              "thumbnailUrl": [thumb], "uploadDate": v["data"], "embedUrl": f"https://www.youtube.com/embed/{v['id']}"}
    onclick = (f"this.outerHTML='<iframe width=&quot;100%&quot; height=&quot;405&quot; style=&quot;aspect-ratio:16/9;border:0;border-radius:10px&quot; "
               f"src=&quot;https://www.youtube-nocookie.com/embed/{v['id']}?autoplay=1&quot; allow=&quot;autoplay; encrypted-media&quot; allowfullscreen&gt;&lt;/iframe&gt;'")
    return (f'<!-- bap-yt -->\n<figure class="bap-yt" style="margin:22px 0"><div role="button" tabindex="0" aria-label="{_h.escape(v["titulo"])}" '
            f'style="position:relative;aspect-ratio:16/9;background:#000 url({thumb}) center/cover;border-radius:10px;cursor:pointer" onclick="{onclick}">'
            '<span style="position:absolute;inset:0;margin:auto;width:68px;height:48px;background:#e62117;border-radius:12px"></span>'
            '<span style="position:absolute;inset:0;margin:auto;width:0;height:0;border-left:18px solid #fff;border-top:11px solid transparent;'
            'border-bottom:11px solid transparent;left:6px"></span></div>'
            f'<figcaption style="font-size:.85rem;color:#5f6f66">{LEGENDA.get(lang, "Video: ")}{_h.escape(v["titulo"])} ({_h.escape(v["canal"])})</figcaption></figure>\n'
            f'<script type="application/ld+json">{json.dumps(schema, ensure_ascii=False)}</script>\n<!-- /bap-yt -->\n')


def _inserir(raw: str, bloco: str) -> str:
    m = re.search(r"<h2[\s>]", raw)
    pos = m.start() if m else 0
    s = re.search(r"<!-- /?bap-video -->", raw)
    return raw[:pos] + bloco + raw[pos:] if not s else raw[:pos] + bloco + raw[pos:]


def um(blog: Blog, wp: WordPress, tok: str, post: dict) -> str:
    full = wp.get_post(post["id"])
    raw = full["content"]["raw"]
    if "<!-- bap-yt -->" in raw:
        return "ja tem"
    titulo = _h.unescape(re.sub(r"<[^>]+>", "", (full["title"].get("raw") or full["title"].get("rendered") or "")))
    cands = _buscar(tok, titulo, blog.language_code, blog.country)
    if not cands:
        return "sem video"
    lista = "\n".join(f"{i}. {c['titulo']} | {c['canal']} | {c['desc']}" for i, c in enumerate(cands))
    r = llm.structured(f"Artigo de saude/bem-estar: '{titulo}' (idioma {blog.language_code}). Escolha o video do YouTube que melhor complementa o artigo: "
                       "mesmo idioma, informativo, de canal serio. Responda -1 se algum so vende produto milagroso, promete cura, e clickbait ou fala de outro assunto.\n" + lista,
                       SCHEMA, tag="video-yt")
    if not (0 <= r["escolha"] < len(cands)):
        return "nenhum video adequado"
    v = cands[r["escolha"]]
    wp.update_post(post["id"], {"content": _inserir(raw, _bloco(v, blog.language_code))})
    return f"{v['id']} {v['titulo'][:60]}"


def rodar(blog: Blog, limite: int = 30) -> list[str]:
    if not youtube.configurado():
        return ["YouTube nao autorizado (faltam os Secrets YT_*)"]
    tok = youtube._token()
    wp = WordPress(blog)
    reg = read_json(blog.data_dir / "video_yt.json", {})
    out = []
    for p in wp.all_posts():
        if len(out) >= limite:
            break
        if str(p["id"]) in reg:
            continue
        try:
            res = um(blog, wp, tok, {"id": p["id"]})
        except RuntimeError as e:
            out.append(f"parou: {e}")
            break
        except Exception as e:  # noqa: BLE001
            res = f"ERRO {type(e).__name__}: {str(e)[:100]}"
        if not res.startswith("ERRO"):
            reg[str(p["id"])] = {"quando": datetime.now(timezone.utc).isoformat(timespec="seconds"), "resultado": res}
        out.append(f"{p.get('link')}: {res}")
    write_json(blog.data_dir / "video_yt.json", reg)
    return out
