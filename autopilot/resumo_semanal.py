"""Resumo semanal por e-mail (sai pela caixa do brasmed para o e-mail do dono) e copia em data/resumo_semanal.json."""
from __future__ import annotations

from datetime import date, datetime, timedelta

from .config import DATA_DIR, Blog
from .storage import read_json, write_json

DEST = "jadermourabh@gmail.com"


def _soma(g: dict, ini: date, fim: date) -> tuple[int, int]:
    c = i = 0
    for d, cl, im, _ in g.get("total") or []:
        if str(ini) <= d <= str(fim):
            c += cl
            i += im
    return c, i


def _var(a: float, b: float) -> str:
    if not b:
        return "novo" if a else "-"
    return f"{(a - b) / b * 100:+.0f}%"


def _bloco(b: Blog) -> list[str]:
    d = b.data_dir
    g = read_json(d / "gsc_diario.json", {})
    L = [f"{b.url.replace('https://', '')}"]
    if g.get("total"):
        fim = date.fromisoformat(g.get("ultimo_dia") or str(date.today()))
        c1, i1 = _soma(g, fim - timedelta(days=6), fim)
        c0, i0 = _soma(g, fim - timedelta(days=13), fim - timedelta(days=7))
        L.append(f"  Google: {c1} cliques ({_var(c1, c0)}), {i1} impressoes ({_var(i1, i0)})")
        pags = g.get("paginas") or []
        top: dict[int, int] = {}
        for di, p, c, i, _ in g.get("pag") or []:
            if g["datas"][di] >= str(fim - timedelta(days=6)):
                top[p] = top.get(p, 0) + c
        best = sorted(top.items(), key=lambda x: -x[1])[:3]
        if best and best[0][1]:
            L.append("  Mais cliques: " + "; ".join(f"{pags[p].replace(b.url, '') or '/'} ({c})" for p, c in best if c))
    ga = read_json(d / "ga4_resumo.json", {}).get("d7") or {}
    if ga:
        L.append(f"  Visitantes (7 dias): {ga.get('usuarios', 0)}; contatos: {ga.get('cliques_whatsapp', 0)} WhatsApp, {ga.get('cliques_telefone', 0)} telefone, {ga.get('formularios', 0)} formularios")
        cta = ga.get("cta") or {}
        if sum(cta.values()):
            L.append("  Cliques nos botoes: " + ", ".join(f"{k[4:]} {v}" for k, v in sorted(cta.items(), key=lambda x: -x[1]) if v))
    im = read_json(d / "impacto.json", {}).get("resumo")
    if im and im.get("avaliados"):
        L.append(f"  Titulos novos: {im['melhorou']} melhoraram, {im['neutro']} neutros, {im['revertido']} revertidos (CTR {im['ctr_antes']}% -> {im['ctr_depois']}%)")
    elif im:
        L.append(f"  Titulos novos: {im.get('aguardando', 0)} aguardando 2 semanas de dados para medir")
    sem = str(date.today() - timedelta(days=7))
    env = [e for e in read_json(d / "backlinks_envios.json", []) if e.get("ok") and str(e.get("quando", ""))[:10] >= sem]
    resp = len(read_json(d / "backlinks_respostas.json", []) or [])
    conq = len(read_json(d / "backlinks_conquistas.json", []) or [])
    if env or resp or conq:
        L.append(f"  Backlinks: {len(env)} e-mails enviados na semana, {resp} respostas no total, {conq} links conquistados")
    sem7 = str(date.today() - timedelta(days=7))
    vids = read_json(d / "videos.json", {})
    if vids:
        novos = sum(1 for v in vids.values() if isinstance(v, dict) and str(v.get("quando", ""))[:10] >= sem7)
        L.append(f"  Videos nos artigos: {len(vids)} no site ({novos} novos na semana)")
    yt = {k: v for k, v in read_json(DATA_DIR / "youtube.json", {}).items() if k.startswith(b.key + ":") and isinstance(v, dict)}
    if yt:
        ynov = sum(1 for v in yt.values() if str(v.get("quando", ""))[:10] >= sem7)
        L.append(f"  YouTube: {len(yt)} videos no canal ({ynov} novos na semana)")
        est_yt = (read_json(DATA_DIR / "youtube_stats.json", {}).get("videos") or {})
        mine = [v for k, v in est_yt.items() if k.startswith(b.key + ":")]
        if mine:
            L.append(f"  YouTube resultados: {sum(v['views'] for v in mine)} visualizacoes, {sum(v['likes'] for v in mine)} curtidas, {sum(v['comentarios'] for v in mine)} comentarios")
    pins = read_json(d / "pins.json", {})
    if pins:
        L.append(f"  Pinterest: {len(pins)} pins prontos (imagem vertical) | feed: {b.url.rstrip('/')}/feed/")
    sa = read_json(d / "seo_saude.json", {})
    if sa:
        L.append("  SEO: " + ("; ".join(sa.get("problemas") or []) or "sem problemas") + f" ({sa.get('data', '')})")
    la = read_json(d / "links_afiliado.json", {})
    if la.get("problemas"):
        L.append(f"  ATENCAO: {len(la['problemas'])} link(s) de afiliado com problema (ver painel)")
    return L


def montar(blogs: dict[str, Blog]) -> str:
    linhas = [f"Resumo semanal - {datetime.now():%d/%m/%Y}", ""]
    for b in blogs.values():
        try:
            linhas += _bloco(b) + [""]
        except Exception as e:  # noqa: BLE001
            linhas += [f"{b.url}: erro no resumo ({str(e)[:60]})", ""]
    from .config import ROOT
    if (ROOT / "data" / "alerta.json").exists():
        linhas.append("ATENCAO: o sistema esta parado por limite de gasto ou falta de credito.")
    return "\n".join(linhas).strip()


def enviar(blogs: dict[str, Blog]) -> str:
    from . import email_envio
    from .config import ROOT
    marca = ROOT / "data" / "resumo_semanal.json"
    semana = date.today().strftime("%G-W%V")
    est = read_json(marca, {})
    if est.get("semana") == semana:
        return "ja enviado nesta semana"
    texto = montar(blogs)
    cta = email_envio.conta(blogs["brasmed"])
    if not email_envio.configurado(cta):
        write_json(marca, {"semana": semana, "texto": texto, "enviado": False})
        return "sem caixa configurada: resumo salvo so no painel"
    smtp = email_envio.conectar(cta)
    m = email_envio.montar(cta, DEST, f"Resumo semanal - Blog Autopilot ({date.today():%d/%m})", texto, nome="Blog Autopilot", responder_para=cta.usuario)
    smtp.send_message(m)
    try:
        email_envio.salvar_enviado(cta, m)
        smtp.quit()
    except Exception:  # noqa: BLE001
        pass
    write_json(marca, {"semana": semana, "texto": texto, "enviado": True, "quando": datetime.now().isoformat(timespec="minutes"), "para": DEST})
    return f"enviado para {DEST}"
