"""O painel quebra inteiro se um comando no nivel de cima usar uma constante antes de ela ser criada."""
import re
from pathlib import Path


def test_constantes_criadas_antes_de_usar():
    html = (Path(__file__).parent.parent / "painel" / "Painel-Blog-Autopilot.html").read_text(encoding="utf-8")
    js = "\n".join(re.findall(r"<script>(.*?)</script>", html, re.S))
    linhas = js.splitlines()
    decl = {}
    for i, l in enumerate(linhas):
        m = re.match(r"(?:const|let)\s+([A-Za-z_$][\w$]*)\s*=", l)  # so as do nivel de cima (sem recuo)
        if m:
            decl.setdefault(m.group(1), i)
    erros = []
    for i, l in enumerate(linhas):
        m = re.match(r"([A-Za-z_$][\w$]*)\s*(?:\.|\[)", l)  # uso no nivel de cima (comeco da linha)
        if m and m.group(1) in decl and i < decl[m.group(1)]:
            erros.append(f"linha {i + 1}: {m.group(1)} usado antes da linha {decl[m.group(1)] + 1}")
    assert not erros, erros
