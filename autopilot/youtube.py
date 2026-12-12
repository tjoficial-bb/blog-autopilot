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


def rodar(blogs: dict[str, Blog], limite: int = 5) -> list[str]:
    if not configurado():
        return ["YouTube ainda nao autorizado (faltam os Secrets YT_CLIENT_ID, YT_CLIENT_SECRET e YT_REFRESH_TOKEN)"]
    est = read_json(ARQ, {})
    hoje = datetime.now().strftime("%Y-%m-%d")
    resta = limite - sum(1 for v in est.values() if str(v.get("quando", ""))[:10] == hoje)
    out: list[str] = []
    if resta <= 0:
        return ["limite do dia ja atingido"]
    tok = _token()
    for key, b in blogs.items():
        vids = read_json(b.data_dir / "videos.json", {})
        for pid, v in vids.items():
            k = f"{key}:{pid}"
            if k in est or resta <= 0:
                continue
            try:
                mp4 = requests.get(v["video"], timeout=120).content
                site = b.url.replace("https://", "").strip("/")
                desc = f"{v.get('titulo', '')}\n\nArtigo completo: {v['url']}\n\n{site}"
                vid = _enviar(tok, mp4, v.get("titulo") or site, desc, [site, key.split("_")[0]], b.language_code)
                est[k] = {"video_id": vid, "quando": datetime.now().isoformat(timespec="seconds"), "url": f"https://youtu.be/{vid}"}
                write_json(ARQ, est)
                out.append(f"{key}: https://youtu.be/{vid}")
                resta -= 1
            except Exception as e:  # noqa: BLE001
                out.append(f"{key}:{pid}: ERRO {str(e)[:120]}")
                if "recusada" in str(e) or "quota" in str(e).lower():
                    return out
    if any("youtu.be" in o for o in out):
        registrar(ROOT / "data", "youtube", f"{sum('youtu.be' in o for o in out)} videos publicados no YouTube", None, out[:8])
    return out or ["nada novo para publicar"]
