"""Progresso das tarefas longas (ex.: 'escrevendo artigos 2/30'). Grava data/<blog>/progresso.json; o painel mostra em Inicio."""
from __future__ import annotations

from typing import Any

from .storage import now, read_json, write_json


def marcar(blog: Any, tarefa: str, titulo: str, feitos: int, total: int, atual: str = "", estado: str = "rodando", erros: int = 0, erro: str = "") -> None:
    """estado: rodando | concluido | parou. Mantem so as 6 tarefas mais recentes do site."""
    f = blog.data_dir / "progresso.json"
    d = read_json(f, {})
    d[tarefa] = {"titulo": titulo, "feitos": int(feitos), "total": int(total), "atual": atual, "estado": estado, "erros": int(erros), "erro": erro[:400], "atualizado": now()}
    if len(d) > 6:
        for k in sorted(d, key=lambda x: d[x].get("atualizado", ""))[: len(d) - 6]:
            d.pop(k, None)
    write_json(f, d)
