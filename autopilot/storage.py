"""Arquivos JSON simples por blog: perfil, fila de palavras-chave, historico."""
from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path
from typing import Any


def read_json(path: Path, default: Any) -> Any:
    if path.exists():
        return json.loads(path.read_text(encoding="utf-8"))
    return default


def write_json(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


def now() -> str:
    return datetime.now().isoformat(timespec="seconds")


def log(blog_dir: Path, message: str) -> None:
    line = f"[{now()}] {message}"
    print(line)
    with (blog_dir / "log.txt").open("a", encoding="utf-8") as f:
        f.write(line + "\n")


def registrar(data_dir: Path, tipo: str, titulo: str, url: str | None = None, detalhes: list[str] | None = None) -> None:
    """Diario do que foi feito (aparece com check no painel)."""
    f = data_dir / "feito.json"
    itens = read_json(f, [])
    itens.append({"quando": now(), "tipo": tipo, "titulo": titulo, "url": url, "detalhes": detalhes or []})
    write_json(f, itens[-600:])
