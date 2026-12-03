"""GET com limite de tempo TOTAL (o timeout do requests vale por pedaco: um site lento pode prender a execucao por horas)."""
from __future__ import annotations

import time

import requests


class Resposta:
    def __init__(self, status_code: int, url: str, content: bytes, encoding: str | None):
        self.status_code, self.url, self.content = status_code, url, content
        self.text = content.decode(encoding or "utf-8", "ignore")
        self.ok = status_code < 400


def get(url: str, headers: dict | None = None, total: float = 20, max_bytes: int = 800_000, **kw) -> Resposta:
    t0 = time.time()
    with requests.get(url, headers=headers, timeout=(8, 10), stream=True, allow_redirects=True, **kw) as r:
        buf = bytearray()
        for chunk in r.iter_content(16384):
            buf.extend(chunk)
            if len(buf) >= max_bytes or time.time() - t0 > total:
                break
        if time.time() - t0 > total and not buf:
            raise requests.Timeout(f"mais de {total}s")
        return Resposta(r.status_code, r.url, bytes(buf), r.encoding)
