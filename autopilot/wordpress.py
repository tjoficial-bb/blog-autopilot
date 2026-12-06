"""Cliente da API REST do WordPress (com Senha de Aplicativo)."""
from __future__ import annotations

import html
import re
from typing import Any

import requests

from .config import Blog

UA = {"User-Agent": "BlogAutopilot/1.0"}


class WordPress:
    def __init__(self, blog: Blog, auth: bool = True):
        self.base = f"{blog.url}/wp-json/wp/v2"
        self.session = requests.Session()
        self.session.headers.update(UA)
        if auth:
            import base64
            self.session.auth = (blog.wp_user, blog.wp_password)
            token = base64.b64encode(f"{blog.wp_user}:{blog.wp_password}".encode()).decode()
            # muitas hospedagens apagam o cabecalho Authorization; o plugin helper le este
            self.session.headers["X-Autopilot-Auth"] = f"Basic {token}"

    # ---------- leitura (nao precisa de senha) ----------
    def all_posts(self, max_pages: int = 20) -> list[dict[str, Any]]:
        posts: list[dict[str, Any]] = []
        for page in range(1, max_pages + 1):
            r = self.session.get(
                f"{self.base}/posts",
                params={"per_page": 100, "page": page, "status": "publish",
                        "_fields": "id,link,slug,title,excerpt,content,categories,date"},
                timeout=60,
            )
            if r.status_code == 400:  # passou da ultima pagina
                break
            r.raise_for_status()
            batch = r.json()
            if not batch:
                break
            posts.extend(batch)
            if len(batch) < 100:
                break
        return posts

    def get_post(self, post_id: int) -> dict[str, Any]:
        r = self.session.get(f"{self.base}/posts/{post_id}", params={"context": "edit"}, timeout=60)
        r.raise_for_status()
        return r.json()

    def categories(self) -> list[dict[str, Any]]:
        r = self.session.get(f"{self.base}/categories", params={"per_page": 100}, timeout=30)
        r.raise_for_status()
        return r.json()

    def drafts(self) -> list[dict[str, Any]]:
        r = self.session.get(f"{self.base}/posts", params={"status": "draft", "per_page": 100, "context": "edit",
                             "_fields": "id,title,link,modified,meta,featured_media"}, timeout=60)
        r.raise_for_status()
        return r.json()

    def update_post(self, post_id: int, data: dict[str, Any]) -> dict[str, Any]:
        r = self.session.post(f"{self.base}/posts/{post_id}", json=data, timeout=120)
        if r.status_code == 400 and "meta" in r.text and "meta" in data:
            data = {k: v for k, v in data.items() if k != "meta"}
            r = self.session.post(f"{self.base}/posts/{post_id}", json=data, timeout=120)
        r.raise_for_status()
        return r.json()

    def trash(self, post_id: int) -> None:
        self.session.delete(f"{self.base}/posts/{post_id}", timeout=60).raise_for_status()

    # ---------- escrita ----------
    def ensure_term(self, taxonomy: str, name: str) -> int:
        """Devolve o ID da categoria/tag; cria se nao existir."""
        r = self.session.get(f"{self.base}/{taxonomy}", params={"search": name, "per_page": 100}, timeout=30)
        r.raise_for_status()
        for t in r.json():
            if html.unescape(t["name"]).lower() == name.lower():
                return t["id"]
        r = self.session.post(f"{self.base}/{taxonomy}", json={"name": name}, timeout=30)
        if r.status_code == 400 and "term_exists" in r.text:
            return r.json()["data"]["term_id"]
        r.raise_for_status()
        return r.json()["id"]

    def upload_media(self, data: bytes, filename: str, alt: str = "", caption: str = "",
                     mime: str = "image/jpeg") -> dict[str, Any]:
        r = self.session.post(
            f"{self.base}/media", data=data, timeout=120,
            headers={"Content-Type": mime, "Content-Disposition": f'attachment; filename="{filename}"'},
        )
        r.raise_for_status()
        media = r.json()
        if alt or caption:
            self.session.post(f"{self.base}/media/{media['id']}",
                              json={"alt_text": alt, "caption": caption, "title": alt[:90]}, timeout=60)
        return media

    def create_post(
        self,
        *,
        title: str,
        content: str,
        slug: str,
        excerpt: str,
        status: str = "draft",
        category: str | None = None,
        tags: list[str] | None = None,
        seo_title: str = "",
        meta_description: str = "",
        focus_keyword: str = "",
        date: str | None = None,
        featured_media: int | None = None,
        replaces: int | None = None,
    ) -> dict[str, Any]:
        data: dict[str, Any] = {
            "title": title,
            "content": content,
            "slug": slug,
            "excerpt": excerpt,
            "status": status,
            "comment_status": "closed",
            "ping_status": "closed",
        }
        if featured_media:
            data["featured_media"] = featured_media
        if date:
            data["date"] = date
        if category:
            data["categories"] = [self.ensure_term("categories", category)]
        if tags:
            data["tags"] = [self.ensure_term("tags", t) for t in tags[:8]]
        # Campos SEO (Rank Math e Yoast). So sao gravados se o plugin
        # wordpress/blog-autopilot-helper.php estiver instalado.
        data["meta"] = {
            "_bap_replaces": replaces or 0,
            "rank_math_title": seo_title,
            "rank_math_description": meta_description,
            "rank_math_focus_keyword": focus_keyword,
            "_yoast_wpseo_title": seo_title,
            "_yoast_wpseo_metadesc": meta_description,
            "_yoast_wpseo_focuskw": focus_keyword,
        }
        r = self.session.post(f"{self.base}/posts", json=data, timeout=120)
        if r.status_code == 400 and "meta" in r.text:
            # helper nao instalado: publica sem os campos SEO
            data.pop("meta")
            r = self.session.post(f"{self.base}/posts", json=data, timeout=120)
        if r.status_code >= 500 and data.get("featured_media"):
            # alguns temas/plugins (ex.: Hostinger AI Theme) dao erro fatal ao criar o post ja com capa:
            # cria sem capa e anexa a capa em seguida
            capa = data.pop("featured_media")
            r = self.session.post(f"{self.base}/posts", json=data, timeout=120)
            r.raise_for_status()
            post = r.json()
            try:
                r2 = self.session.post(f"{self.base}/posts/{post['id']}", json={"featured_media": capa}, timeout=120)
                if r2.status_code < 300:
                    post = r2.json()
                else:
                    print(f"[wp] capa nao anexada (HTTP {r2.status_code}); post segue sem capa", flush=True)
            except Exception as e:  # noqa: BLE001
                print(f"[wp] capa nao anexada: {e}", flush=True)
            return post
        r.raise_for_status()
        return r.json()


def strip_html(text: str) -> str:
    text = re.sub(r"<(script|style)[^>]*>.*?</\1>", " ", text, flags=re.S | re.I)
    text = re.sub(r"<[^>]+>", " ", text)
    return re.sub(r"\s+", " ", html.unescape(text)).strip()
