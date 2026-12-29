"""Copia o conteudo dos sites (posts, paginas, categorias, tags, lista de midia) em JSON compactado,
numa pasta do servidor (fora do repositorio, que e publico). Guarda 14 dias."""
import gzip, json, os, sys, time, shutil, datetime
from pathlib import Path
sys.path.insert(0, ".")
from autopilot.config import load_blogs
from autopilot.wordpress import WordPress

raiz = Path(os.environ.get("BACKUP_DIR", str(Path.home() / "backups")))
hoje = raiz / datetime.date.today().isoformat()
hoje.mkdir(parents=True, exist_ok=True)

def tudo(wp, rota, extra=None):
    itens, pag = [], 1
    while pag <= 60:
        p = {"per_page": 100, "page": pag, "context": "edit", **(extra or {})}
        r = wp.session.get(f"{wp.base}/{rota}", params=p, timeout=90)
        if r.status_code in (400, 404):
            break
        r.raise_for_status()
        lote = r.json()
        if not lote:
            break
        itens += lote
        if len(lote) < 100:
            break
        pag += 1
    return itens

falhas = []
for key, b in load_blogs().items():
    if (len(sys.argv) > 1 and sys.argv[1] not in ("", "todos")) and key != sys.argv[1]:
        continue
    try:
        wp = WordPress(b)
        dados = {"site": b.url, "data": datetime.datetime.now().isoformat(timespec="seconds"),
                 "posts": tudo(wp, "posts", {"status": "any"}), "paginas": tudo(wp, "pages", {"status": "any"}),
                 "categorias": tudo(wp, "categories"), "tags": tudo(wp, "tags"),
                 "midia": [{k: m.get(k) for k in ("id", "source_url", "slug", "alt_text", "mime_type")} for m in tudo(wp, "media")]}
        with gzip.open(hoje / f"{key}.json.gz", "wt", encoding="utf-8") as f:
            json.dump(dados, f, ensure_ascii=False)
        print(f"[{key}] posts {len(dados['posts'])}, paginas {len(dados['paginas'])}, midia {len(dados['midia'])}", flush=True)
    except Exception as e:  # noqa: BLE001
        print(f"[{key}] FALHOU: {str(e)[:120]}", flush=True); falhas.append(key)
for d in sorted(p for p in raiz.iterdir() if p.is_dir())[:-14]:
    shutil.rmtree(d, ignore_errors=True)
if falhas:
    sys.exit(1)
