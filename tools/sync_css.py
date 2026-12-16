"""Copia layouts.CSS (minificado) para o plugin: bloco <<<'CSS' ... CSS do wp_head 'bap-lx'. Rodar depois de mudar o CSS em autopilot/layouts.py."""
import re
import sys
from pathlib import Path

root = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(root))
from autopilot import layouts as L  # noqa: E402

css = re.sub(r"/\*.*?\*/", "", L.CSS, flags=re.S)
css = re.sub(r"\s*\n\s*", "", css).strip()
php = root / "wordpress" / "blog-autopilot-helper.php"
s = php.read_text(encoding="utf-8")
m = re.search(r"(echo '<style id=\"bap-lx\">' \. <<<'CSS'\n)(.*?)(\nCSS\n)", s, re.S)
assert m, "bloco CSS do plugin nao encontrado"
s = s[:m.start(2)] + css + s[m.end(2):]
php.write_text(s, encoding="utf-8")
print("CSS sincronizado:", len(css), "bytes")
