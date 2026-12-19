"""Carrega blogs.yaml + .env e entrega a configuracao de cada blog."""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml
from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent
CONFIG_DIR = ROOT / "config"
DATA_DIR = ROOT / "data"

load_dotenv(ROOT / ".env")


@dataclass
class Product:
    id: str
    name: str
    hoplink: str
    tracking_param: str = "tid"
    topics: list[str] = field(default_factory=list)
    selling_points: list[str] = field(default_factory=list)
    guarantee: str = ""
    offer: str = ""
    network: str = ""
    sales_page: str = ""
    image_url: str = ""
    nicho: str = ""   # dor/nicho que o produto resolve (alimenta a inteligencia de funil)

    def __post_init__(self):
        # o rastreador da AdCombo abre tambem em HTTPS; o navegador alerta quando o link e http://
        if self.hoplink.startswith("http://erhhewrh.cc"):
            self.hoplink = "https://" + self.hoplink[len("http://"):]

    def link(self, tracking_id: str) -> str:
        """Link de afiliado com ID de rastreio por artigo (para saber qual artigo vendeu)."""
        if self.network == "digistore24" or "checkout-ds24.com/redir/" in self.hoplink:
            # Digistore24: campaign key vai no fim do caminho
            clean = "".join(ch for ch in tracking_id if ch.isalnum())[:30]
            return f"{self.hoplink.rstrip('/')}/{clean}" if clean else self.hoplink
        if not tracking_id or not self.tracking_param:
            return self.hoplink
        sep = "&" if "?" in self.hoplink else "?"
        # ClickBank aceita ate 24 caracteres alfanumericos no tid
        clean = "".join(ch for ch in tracking_id if ch.isalnum())[:24]
        return f"{self.hoplink}{sep}{self.tracking_param}={clean}"


@dataclass
class Blog:
    key: str
    raw: dict[str, Any]

    def __getattr__(self, item: str) -> Any:  # acesso tipo blog.url
        raw = self.__dict__["raw"]
        if item in raw:
            return raw[item]
        raise AttributeError(item)

    def get(self, item: str, default: Any = None) -> Any:
        return self.raw.get(item, default)

    @property
    def products(self) -> list[Product]:
        """Produtos do blogs.yaml + os escolhidos automaticamente do catalogo (data/<blog>/produtos.json)."""
        import json
        items = [Product(**p) for p in self.raw.get("products", [])]
        auto = DATA_DIR / self.key / "produtos.json"
        if auto.exists():
            known = {p.id for p in items}
            fields = Product.__dataclass_fields__
            _m = DATA_DIR / "ofertas" / "landings_mortas.json"  # ofertas AdCombo com a pagina de destino fora do ar nao entram mais nos artigos
            mortas = set((json.loads(_m.read_text(encoding="utf-8")).get("ofertas") or {}).keys()) if _m.exists() else set()
            for p in json.loads(auto.read_text(encoding="utf-8")):
                if str(p.get("offer_id", "")) in mortas:
                    continue
                if p.get("id") not in known:
                    items.append(Product(**{k: v for k, v in p.items() if k in fields}))
        return items

    @property
    def wp_password(self) -> str:
        env = self.raw.get("wp_password_env", "")
        value = os.getenv(env, "").strip() or _segredo(env)
        if not value:
            raise RuntimeError(f"Defina {env} no arquivo .env (senha de aplicativo do WordPress)")
        # aceita "brasmed.de: abcd efgh ..." -> pega so a senha (6 blocos de 4 caracteres)
        import re
        m = re.search(r"((?:[A-Za-z0-9]{4}\s?){6})\s*$", value)
        return m.group(1).replace(" ", "") if m else value

    @property
    def data_dir(self) -> Path:
        d = DATA_DIR / self.key
        d.mkdir(parents=True, exist_ok=True)
        return d


def load_blogs(path: Path | None = None) -> dict[str, Blog]:
    path = path or CONFIG_DIR / "blogs.yaml"
    cfg = yaml.safe_load(path.read_text(encoding="utf-8"))
    defaults = cfg.get("defaults", {})
    blogs = {}
    extra = DATA_DIR / "sites_extra.json"  # sites criados pelo painel (ex.: sites de aluguel)
    todos = dict(cfg.get("blogs") or {})
    if extra.exists():
        import json
        for k, v in (json.loads(extra.read_text(encoding="utf-8")) or {}).items():
            todos.setdefault(k, v)
    for key, raw in todos.items():
        merged = {**defaults, **raw}
        merged["url"] = merged["url"].rstrip("/")
        blogs[key] = Blog(key=key, raw=merged)
    return blogs


def load_compliance() -> dict[str, list[str]]:
    return yaml.safe_load((CONFIG_DIR / "compliance.yaml").read_text(encoding="utf-8"))


def _segredo(nome: str) -> str:
    """Secret do GitHub pelo nome, mesmo os criados depois (sites novos do painel), sem mexer no workflow."""
    import json
    try:
        return str((json.loads(os.getenv("ALL_SECRETS") or "{}") or {}).get(nome) or "").strip()
    except Exception:  # noqa: BLE001
        return ""


def env(name: str, required: bool = True) -> str:
    value = os.getenv(name, "") or _segredo(name)
    if required and not value:
        raise RuntimeError(f"Defina {name} no arquivo .env")
    return value
