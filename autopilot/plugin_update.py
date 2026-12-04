"""Mantem o plugin Blog Autopilot Helper atualizado nos sites, sem baixar/subir arquivo.
Funciona a partir da versao 1.7 instalada (que tem a rota de auto-atualizacao)."""
from __future__ import annotations

import hashlib
import re
import time

from .config import ROOT, Blog
from .storage import registrar
from .wordpress import WordPress

ARQ = ROOT / "wordpress" / "blog-autopilot-helper.php"


def versao_local() -> str:
    return re.search(r"Version:\s*([\d.]+)", ARQ.read_text(encoding="utf-8")).group(1)


def _v(x: str | None) -> tuple:
    return tuple(int(p) for p in re.findall(r"\d+", x or "0"))


def versao_site(wp: WordPress, blog: Blog) -> str | None:
    try:
        r = wp.session.get(f"{blog.url}/wp-json/autopilot/v1/ping", params={"t": int(time.time())}, timeout=30)
        return r.json().get("version") if r.ok else None
    except Exception:  # noqa: BLE001
        return None


def testar_local() -> str | None:
    """Antes de mandar para os sites: confere sintaxe e roda o plugin num WordPress simulado
    (pega erros como o laco infinito da versao 1.11, que derrubou os sites)."""
    import shutil
    import subprocess
    if not shutil.which("php"):
        return "php nao disponivel para testar o plugin: atualizacao adiada"
    r = subprocess.run(["php", "-l", str(ARQ)], capture_output=True, text=True)
    if r.returncode:
        return "erro de sintaxe no plugin: " + r.stdout[-200:]
    sim = ROOT / "tests" / "wp_sim.php"
    r = subprocess.run(["php", "-d", "memory_limit=64M", str(sim), str(ARQ)], capture_output=True, text=True, timeout=60)
    if r.returncode:
        return "plugin falhou no teste simulado: " + (r.stdout + r.stderr)[-300:]
    return None


def site_no_ar(blog: Blog) -> bool:
    import requests
    try:
        return requests.get(blog.url + "/", timeout=30, headers={"User-Agent": "Mozilla/5.0"}).status_code < 500
    except Exception:  # noqa: BLE001
        return False


def atualizar(blog: Blog) -> str:
    wp = WordPress(blog)
    nova, atual = versao_local(), versao_site(wp, blog)
    if atual and _v(atual) >= _v(nova):
        return f"plugin ja na versao {atual}"
    if not atual or _v(atual) < (1, 7):
        return f"plugin {atual or 'antigo'}: instale a 1.7 uma vez (depois atualiza sozinho)"
    import re as _re
    _cod = ARQ.read_text(encoding="utf-8")
    _cte = _re.search(r"define\('BAP_VERSION', '([\d.]+)'\)", _cod)
    if _cte and _cte.group(1) != nova:
        return f"plugin com versao trocada pela metade (cabecalho {nova}, constante {_cte.group(1)}): nao enviei"
    erro = testar_local()
    if erro:
        return erro
    if not site_no_ar(blog):
        return "site fora do ar: nao mexo no plugin agora"
    code = ARQ.read_text(encoding="utf-8")
    r = wp.session.post(f"{blog.url}/wp-json/autopilot/v1/self-update", timeout=60,
                        json={"code": code, "sha256": hashlib.sha256(code.encode("utf-8")).hexdigest()})
    if not r.ok:
        return f"atualizacao do plugin recusada: {r.text[:200]}"
    time.sleep(3)
    depois = versao_site(wp, blog)
    if depois != nova or not site_no_ar(blog):
        wp.session.post(f"{blog.url}/wp-json/autopilot/v1/rollback", timeout=60)
        return f"plugin nao respondeu depois da atualizacao (versao {depois}); voltei para a {atual}"
    try:  # o cache (WP Rocket) guardava a versao antiga das paginas
        wp.session.post(f"{blog.url}/wp-json/autopilot/v1/purge", timeout=60)
    except Exception:  # noqa: BLE001
        pass
    registrar(blog.data_dir, "plugin atualizado", f"Blog Autopilot Helper {atual} -> {nova}", blog.url,
              [f"Atualizado sozinho de {atual} para {nova}, sem baixar arquivo"])
    return f"plugin atualizado {atual} -> {nova}"


def nome_publico(blog: Blog) -> str | None:
    """Troca o nome publico do usuario (que estava aparecendo como e-mail) pelo nome do site."""
    wp = WordPress(blog)
    r = wp.session.get(f"{wp.base}/users/me", params={"context": "edit"}, timeout=30)
    if not r.ok:
        return None
    u = r.json()
    nome = blog.get("site_name") or blog.url.split("//")[-1].split(".")[0].capitalize()
    if "@" in (u.get("name") or "") or "@" in (u.get("nickname") or ""):
        wp.session.post(f"{wp.base}/users/me", json={"name": nome, "nickname": nome}, timeout=30).raise_for_status()
        registrar(blog.data_dir, "site ajustado", "Nome publico do usuario trocado", blog.url,
                  [f"O e-mail deixou de aparecer como autor; nome publico agora: {nome}"])
        return f"nome publico: {u.get('name')} -> {nome}"
    return None
