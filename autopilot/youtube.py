"""Publica no YouTube (um canal para todos os sites) os videos que o sistema ja criou, com o link do artigo na descricao.
Precisa de 3 Secrets no GitHub: YT_CLIENT_ID, YT_CLIENT_SECRET, YT_REFRESH_TOKEN (autorizacao feita pelo dono do canal).
Limite de 5 envios por dia (a cota gratuita da API do YouTube comporta cerca de 6)."""
from __future__ import annotations

import json
from datetime import datetime

import requests

from .config import ROOT, Blog, env
from .storage import read_json, registrar, write_json

ARQ = ROOT / "data" / "youtube.json"


def _seg(n: str) -> str:
    try:
        return env(n, required=False).strip()
    except Exception:  # noqa: BLE001
        return ""


def configurado() -> bool:
    return all(_seg(n) for n in ("YT_CLIENT_ID", "YT_CLIENT_SECRET", "YT_REFRESH_TOKEN"))


def _token() -> str:
    r = requests.post("https://oauth2.googleapis.com/token", data={
        "client_id": _seg("YT_CLIENT_ID"), "client_secret": _seg("YT_CLIENT_SECRET"),
        "refresh_token": _seg("YT_REFRESH_TOKEN"), "grant_type": "refresh_token"}, timeout=40)
    if not r.ok:
        raise RuntimeError(f"YouTube: autorizacao recusada ({r.status_code}): {r.text[:150]}")
    return r.json()["access_token"]


def _enviar(tok: str, mp4: bytes, titulo: str, desc: str, tags: list[str], lang: str) -> str:
    meta = {"snippet": {"title": titulo[:95], "description": desc[:4900], "tags": tags[:12], "categoryId": "26", "defaultLanguage": lang, "defaultAudioLanguage": lang},
            "status": {"privacyStatus": "public", "selfDeclaredMadeForKids": False}}
    h = {"Authorization": f"Bearer {tok}", "Content-Type": "application/json; charset=UTF-8", "X-Upload-Content-Type": "video/mp4"}
    r = requests.post("https://www.googleapis.com/upload/youtube/v3/videos?uploadType=resumable&part=snippet,status", headers=h, data=json.dumps(meta), timeout=60)
    if not r.ok:
        raise RuntimeError(f"YouTube {r.status_code}: {r.text[:200]}")
    up = requests.put(r.headers["Location"], data=mp4, headers={"Content-Type": "video/mp4"}, timeout=600)
    if not up.ok:
        raise RuntimeError(f"YouTube envio {up.status_code}: {up.text[:200]}")
    return up.json()["id"]


def _lista(tok: str, est: dict, key: str, b: Blog) -> str:
    """Playlist do site (cria na primeira vez). Precisa do acesso 'youtube' (o 'youtube.upload' sozinho nao deixa criar playlist)."""
    pl = est.setdefault("_playlists", {})
    if key in pl:
        return pl[key]
    site = b.url.replace("https://", "").strip("/")
    r = requests.post("https://www.googleapis.com/youtube/v3/playlists?part=snippet,status", timeout=40,
                      headers={"Authorization": f"Bearer {tok}", "Content-Type": "application/json"},
                      data=json.dumps({"snippet": {"title": site, "description": f"Videos do {site}", "defaultLanguage": b.language_code}, "status": {"privacyStatus": "public"}}))
    if r.status_code == 403:
        raise PermissionError("sem acesso para playlist: gere de novo o refresh token com o acesso youtube")
    if not r.ok:
        raise RuntimeError(f"playlist {r.status_code}: {r.text[:150]}")
    pl[key] = r.json()["id"]
    write_json(ARQ, est)
    return pl[key]


def _na_lista(tok: str, lista: str, video: str) -> None:
    r = requests.post("https://www.googleapis.com/youtube/v3/playlistItems?part=snippet", timeout=40,
                      headers={"Authorization": f"Bearer {tok}", "Content-Type": "application/json"},
                      data=json.dumps({"snippet": {"playlistId": lista, "resourceId": {"kind": "youtube#video", "videoId": video}}}))
    if r.status_code == 403:
        raise PermissionError("sem acesso para playlist")
    if r.status_code == 409:  # ja esta na playlist
        return
    if not r.ok:
        raise RuntimeError(f"playlist item {r.status_code}: {r.text[:150]}")


def _organizar(tok: str, est: dict, blogs: dict[str, Blog], out: list[str]) -> None:
    """Poe cada video na playlist do seu site (tambem os que subiram antes de existir a playlist)."""
    if est.get("_sem_escopo"):
        return
    for k, v in list(est.items()):
        if k.startswith("_") or not isinstance(v, dict) or v.get("playlist"):
            continue
        blog = blogs.get(k.split(":")[0])
        if not blog:
            continue
        try:
            _na_lista(tok, _lista(tok, est, k.split(":")[0], blog), v["video_id"])
            v["playlist"] = True
        except PermissionError:
            est["_sem_escopo"] = True
            out.append("playlists: falta o acesso 'youtube' no refresh token (gere de novo no Playground com o acesso https://www.googleapis.com/auth/youtube)")
            break
        except Exception as e:  # noqa: BLE001
            out.append(f"playlist {k}: {str(e)[:100]}")
    write_json(ARQ, est)


def rodar(blogs: dict[str, Blog], limite: int = 5) -> list[str]:
    if not configurado():
        return ["YouTube ainda nao autorizado (faltam os Secrets YT_CLIENT_ID, YT_CLIENT_SECRET e YT_REFRESH_TOKEN)"]
    est = read_json(ARQ, {})
    hoje = datetime.now().strftime("%Y-%m-%d")
    resta = limite - sum(1 for v in est.values() if isinstance(v, dict) and str(v.get("quando", ""))[:10] == hoje)
    out: list[str] = []
    tok = _token()
    _organizar(tok, est, blogs, out)
    if resta <= 0:
        return out + ["limite do dia ja atingido"]
    # um video de cada blog por vez (senao o brasmed, que tem mais videos, ocupa toda a cota do dia)
    filas = {key: [(pid, v) for pid, v in read_json(b.data_dir / "videos.json", {}).items() if f"{key}:{pid}" not in est] for key, b in blogs.items()}
    ordem = []
    while any(filas.values()):
        for key in filas:
            if filas[key]:
                ordem.append((key, *filas[key].pop(0)))
    for key, pid, v in ordem:
        b = blogs[key]
        k = f"{key}:{pid}"
        if resta <= 0:
            break
        try:
            mp4 = requests.get(v["video"], timeout=120).content
            site = b.url.replace("https://", "").strip("/")
            desc = f"{v.get('titulo', '')}\n\nArtigo completo: {v['url']}\n\n{site}"
            vid = _enviar(tok, mp4, v.get("titulo") or site, desc, [site, key.split("_")[0]], b.language_code)
            est[k] = {"video_id": vid, "quando": datetime.now().isoformat(timespec="seconds"), "url": f"https://youtu.be/{vid}"}
            write_json(ARQ, est)
            _organizar(tok, est, blogs, out)
            out.append(f"{key}: https://youtu.be/{vid}")
            resta -= 1
        except Exception as e:  # noqa: BLE001
            out.append(f"{key}:{pid}: ERRO {str(e)[:120]}")
            if "recusada" in str(e) or "quota" in str(e).lower():
                break
    try:
        out.append(estatisticas(tok, est))
    except Exception as e:  # noqa: BLE001
        out.append(f"estatisticas: erro {str(e)[:100]}")
    if any("youtu.be" in o for o in out):
        registrar(ROOT / "data", "youtube", f"{sum('youtu.be' in o for o in out)} videos publicados no YouTube", None, out[:8])
    return out or ["nada novo para publicar"]


def estatisticas(tok: str, est: dict) -> str:
    """Visualizacoes, curtidas e comentarios de cada video (YouTube Data API, 1 unidade de cota por 50 videos)."""
    ids = {v["video_id"]: k for k, v in est.items() if isinstance(v, dict) and v.get("video_id")}
    res = {}
    lista = list(ids)
    for i in range(0, len(lista), 50):
        r = requests.get("https://www.googleapis.com/youtube/v3/videos", params={"part": "statistics", "id": ",".join(lista[i:i + 50])},
                         headers={"Authorization": "Bearer " + tok}, timeout=60)
        if not r.ok:
            return f"estatisticas: HTTP {r.status_code} {r.text[:120]}"
        for it in r.json().get("items", []):
            st = it.get("statistics", {})
            res[ids[it["id"]]] = {"views": int(st.get("viewCount", 0)), "likes": int(st.get("likeCount", 0)), "comentarios": int(st.get("commentCount", 0))}
    write_json(ROOT / "data" / "youtube_stats.json", {"atualizado": datetime.now().isoformat(timespec="seconds"), "videos": res})
    return f"estatisticas: {len(res)} videos, {sum(v['views'] for v in res.values())} visualizacoes"


def _api(tok: str, metodo: str, url: str, corpo: dict | None = None) -> dict:
    r = requests.request(metodo, url, timeout=40, headers={"Authorization": f"Bearer {tok}", "Content-Type": "application/json"},
                         data=json.dumps(corpo) if corpo is not None else None)
    if not r.ok:
        raise RuntimeError(f"{metodo} {url.split('?')[0].split('/')[-1]} {r.status_code}: {r.text[:200]}")
    return r.json() if r.text else {}


def configurar_canal(blogs: dict[str, Blog]) -> list[str]:
    """Descricao, palavras-chave, pais e idioma do canal; descricao das playlists; prateleiras de playlists na pagina do canal.
    Nao mexe no nome nem na foto do canal (a API do YouTube nao deixa trocar a foto)."""
    if not configurado():
        return ["YouTube nao autorizado"]
    tok = _token()
    est = read_json(ARQ, {})
    out: list[str] = []
    _organizar(tok, est, blogs, out)
    sites = []
    for k, b in blogs.items():
        if k in est.get("_playlists", {}):
            sites.append((k, b.url.replace("https://", "").strip("/"), b))
    lista = "\n".join(f"• {s}: https://{s}" for _, s, _ in sites)
    desc = ("Videos curtos que resumem os artigos dos nossos sites de saude, bem-estar, animais e servicos. "
            "Cada video tem o link do artigo completo na descricao. / Kurze Videos zu Gesundheit und Wohlbefinden. / "
            "Short videos about health, wellness and pets.\n\nNossos sites:\n" + lista)
    chave = " ".join(f'"{s}"' if "." in s else s for _, s, _ in sites) + " saude bem-estar gesundheit health dogs"
    atual = _api(tok, "GET", "https://www.googleapis.com/youtube/v3/channels?part=brandingSettings&mine=true")
    it = (atual.get("items") or [{}])[0]
    if not it.get("id"):
        return out + ["canal nao encontrado"]
    br = it.get("brandingSettings", {})
    ch = br.get("channel", {})
    ch.update({"description": desc[:1000], "keywords": chave[:450], "defaultLanguage": "pt"})
    br["channel"] = ch
    try:
        _api(tok, "PUT", "https://www.googleapis.com/youtube/v3/channels?part=brandingSettings", {"id": it["id"], "brandingSettings": br})
        out.append("canal: descricao e palavras-chave atualizadas")
    except Exception as e:  # noqa: BLE001
        out.append(f"canal: {str(e)[:160]}")
    # playlists: titulo/descricao por site
    for k, s, b in sites:
        pid = est["_playlists"][k]
        try:
            _api(tok, "PUT", "https://www.googleapis.com/youtube/v3/playlists?part=snippet", {"id": pid, "snippet": {
                "title": s, "description": f"Videos do {s}. Artigo completo: https://{s}", "defaultLanguage": b.language_code}})
        except Exception as e:  # noqa: BLE001
            out.append(f"playlist {k}: {str(e)[:120]}")
    # prateleiras na pagina inicial do canal (uma por site, so na primeira vez)
    if not est.get("_secoes") and sites:
        try:
            _api(tok, "POST", "https://www.googleapis.com/youtube/v3/channelSections?part=snippet,contentDetails", {
                "snippet": {"type": "multiplePlaylists", "style": "horizontalRow", "title": "Nossos sites", "position": 0},
                "contentDetails": {"playlists": [est["_playlists"][k] for k, _, _ in sites][:20]}})
            est["_secoes"] = True
            write_json(ARQ, est)
            out.append("pagina do canal: prateleira com as playlists criada")
        except Exception as e:  # noqa: BLE001
            out.append(f"prateleira: {str(e)[:160]}")
    return out
