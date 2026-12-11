"""Teste offline do Google Trends (DataForSEO simulado)."""
import json
from autopilot import tendencias, dataforseo
from autopilot.config import Blog


def test_rodar_poe_buscas_em_alta_no_topo(tmp_path, monkeypatch):
    blog = Blog("x", {"country": "DE", "language_code": "de"})
    monkeypatch.setattr(Blog, "data_dir", property(lambda self: tmp_path))
    (tmp_path / "nichos.json").write_text(json.dumps([{"categoria": "Schlaf", "seeds": ["magnesium"]}]))
    (tmp_path / "queue.json").write_text(json.dumps([{"keyword": "alt"}]))
    (tmp_path / "history.json").write_text(json.dumps([{"keyword": "magnesium sport erfahrungen"}]))
    monkeypatch.setattr(dataforseo, "enabled", lambda: True)
    fake = [{"items": [{"type": "google_trends_queries_list", "data": {"top": [], "rising": [
        {"query": "magnesiumglycinat schlaf", "value": 350}, {"query": "magnesium sport erfahrungen", "value": 900},
        {"query": "magnesium", "value": 100}, {"query": "magnesium bisglycinat", "value": "Breakout"}]}}]}]
    monkeypatch.setattr(dataforseo, "_post", lambda path, payload: fake)
    msgs = tendencias.rodar(blog)
    fila = json.loads((tmp_path / "queue.json").read_text())
    assert [q["keyword"] for q in fila] == ["magnesium bisglycinat", "magnesiumglycinat schlaf", "alt"]
    assert fila[0]["origem"] == "tendencias" and "Breakout" in fila[0]["why"]
    assert "2 pauta" in msgs[0]
