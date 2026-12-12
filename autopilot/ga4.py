"""Google Analytics 4 para os sites (principalmente os de aluguel).

- configurar(): cria (ou acha) a propriedade GA4 do site usando a mesma conta de servico do Search Console,
  cria o fluxo da web, marca os contatos (WhatsApp, telefone, formulario) como eventos-chave e instala a tag
  no site pelo plugin. Tambem aceita o ID colado no painel ("G-XXXX|123456789").
- relatorio(): numeros dos ultimos 28 dias direto da API do GA4 (para o relatorio de valor do inquilino).

Requisitos (uma vez so): APIs "Google Analytics Admin" e "Google Analytics Data" ativas no projeto da conta de
servico, e o e-mail da conta de servico como Editor (para criar) ou Leitor (so para ler) na conta do Analytics.
"""
from __future__ import annotations

import json
import os
from datetime import date, datetime, timedelta
from typing import Any

from .config import ROOT, Blog
from .storage import log, read_json, write_json
from .wordpress import WordPress

ADMIN = "https://analyticsadmin.googleapis.com/v1beta"
DATA = "https://analyticsdata.googleapis.com/v1beta"
CTAS = ["cta_topo", "cta_meio", "cta_final", "cta_sticky", "cta_video"]
EVENTOS = ["generate_lead", "clique_whatsapp", "clique_telefone", "venda_fechada"] + CTAS


def _sessao(editar: bool = False):
    key_path = os.getenv("GSC_SERVICE_ACCOUNT_JSON", "")
    path = key_path if os.path.isabs(key_path) else str(ROOT / key_path)
    if not key_path or not os.path.exists(path):
        return None, None
    from google.auth.transport.requests import AuthorizedSession
    from google.oauth2 import service_account
    scopes = ["https://www.googleapis.com/auth/analytics.readonly"]
    if editar:
        scopes.append("https://www.googleapis.com/auth/analytics.edit")
    creds = service_account.Credentials.from_service_account_file(path, scopes=scopes)
    email = json.load(open(path)).get("client_email")
    return AuthorizedSession(creds), email


def _erro(r) -> str:
    try:
        e = r.json().get("error") or {}
        msg = e.get("message") or r.text
    except Exception:  # noqa: BLE001
        msg = r.text
    return f"{r.status_code}: {str(msg)[:300]}"


def _moeda(blog: Blog) -> str:
    dom = blog.url.lower()
    if blog.language_code == "pt":
        return "BRL"
    if blog.language_code == "en":
        return "USD"
    return "MXN" if dom.endswith(".mx") or ".com.mx" in dom else "EUR"


def _setor(blog: Blog) -> str:  # valores aceitos pela API do GA4 (HEALTH nao existe; e HEALTHCARE)
    if blog.get("tipo") == "local":
        return "HOME_AND_GARDEN"
    if "dog" in blog.url.lower() or "pet" in blog.url.lower():
        return "PETS_AND_ANIMALS"
    return "HEALTHCARE"


def _arquivo(blog: Blog):
    return blog.data_dir / "ga4.json"


def dados(blog: Blog) -> dict:
    return read_json(_arquivo(blog), {})


def _instalar_tag(blog: Blog, mid: str) -> str:
    wp = WordPress(blog)
    r = wp.session.post(f"{blog.url}/wp-json/autopilot/v1/ga4", json={"id": mid}, timeout=60)
    return "tag instalada no site" if r.ok else f"nao consegui instalar a tag ({r.status_code}); atualize o plugin"


def configurar(blog: Blog, kw: str = "") -> list[str]:
    msgs: list[str] = []
    dom = blog.url.split("//")[-1].strip("/")
    salvo = dados(blog)
    kw = (kw or "").strip()
    if kw:  # ID colado no painel: "G-XXXX|123456789"
        mid, _, prop = kw.partition("|")
        salvo.update({"measurement_id": mid.strip().upper(), "property_id": prop.strip() or salvo.get("property_id", "")})
        write_json(_arquivo(blog), salvo)
        msgs.append(f"ID salvo: {salvo['measurement_id']}" + (f" (propriedade {salvo['property_id']})" if salvo.get("property_id") else ""))
        msgs.append(_instalar_tag(blog, salvo["measurement_id"]))
        return msgs

    s, email = _sessao(editar=True)
    if not s:
        return ["Conta de servico do Google nao configurada (secret GSC_SERVICE_ACCOUNT_JSON)"]
    r = s.get(f"{ADMIN}/accountSummaries", params={"pageSize": 200}, timeout=60)
    if r.status_code == 403 and ("has not been used" in r.text or "SERVICE_DISABLED" in r.text):
        return [f"A API 'Google Analytics Admin' esta desligada no projeto da conta de servico. Ative em "
                f"https://console.cloud.google.com/apis/library/analyticsadmin.googleapis.com e tambem "
                f"https://console.cloud.google.com/apis/library/analyticsdata.googleapis.com"]
    if not r.ok:
        return [f"Erro no Analytics: {_erro(r)}"]
    contas = r.json().get("accountSummaries") or []
    if not contas:
        return [f"A conta de servico ainda nao tem acesso a nenhuma conta do Analytics. No Analytics: Administrador > "
                f"Gerenciamento de acesso da CONTA > + > adicionar {email} como Editor."]
    # ja existe propriedade com o dominio no nome?
    prop_id = salvo.get("property_id")
    conta = contas[0]["account"]
    for c in contas:
        for p in c.get("propertySummaries") or []:
            if not prop_id and dom in (p.get("displayName") or ""):
                prop_id, conta = p["property"].split("/")[-1], c["account"]
    if not prop_id:
        r = s.post(f"{ADMIN}/properties", timeout=60, json={
            "parent": conta, "displayName": dom, "timeZone": "America/Sao_Paulo" if blog.language_code == "pt" else "Europe/Berlin",
            "currencyCode": _moeda(blog), "industryCategory": _setor(blog)})
        if not r.ok:
            return [f"Nao consegui criar a propriedade: {_erro(r)}. Confira se {email} e Editor na conta do Analytics."]
        prop_id = r.json()["name"].split("/")[-1]
        msgs.append(f"Propriedade GA4 criada: {dom} ({prop_id})")
    else:
        msgs.append(f"Propriedade GA4 encontrada: {prop_id}")
    # fluxo da web
    r = s.get(f"{ADMIN}/properties/{prop_id}/dataStreams", timeout=60)
    fluxos = [f for f in (r.json().get("dataStreams") or []) if f.get("type") == "WEB_DATA_STREAM"] if r.ok else []
    if not fluxos:
        r = s.post(f"{ADMIN}/properties/{prop_id}/dataStreams", timeout=60,
                   json={"type": "WEB_DATA_STREAM", "displayName": dom, "webStreamData": {"defaultUri": blog.url}})
        if not r.ok:
            return msgs + [f"Nao consegui criar o fluxo da web: {_erro(r)}"]
        fluxos = [r.json()]
        msgs.append("Fluxo da web criado")
    mid = fluxos[0]["webStreamData"]["measurementId"]
    # eventos-chave (contatos)
    r = s.get(f"{ADMIN}/properties/{prop_id}/keyEvents", timeout=60)
    ja = {k.get("eventName") for k in (r.json().get("keyEvents") or [])} if r.ok else set()
    for ev in EVENTOS[:4]:  # so os contatos viram evento-chave; os cliques de botao (cta_*) ficam como evento comum
        if ev not in ja:
            rr = s.post(f"{ADMIN}/properties/{prop_id}/keyEvents", timeout=60, json={"eventName": ev, "countingMethod": "ONCE_PER_EVENT"})
            if rr.ok:
                msgs.append(f"Evento-chave criado: {ev}")
    salvo.update({"measurement_id": mid, "property_id": prop_id, "account_id": conta.split("/")[-1]})
    # chave do Measurement Protocol: deixa o servidor mandar a venda fechada ao Analytics, ligada ao visitante que veio da busca
    try:
        fl = fluxos[0]["name"]
        r = s.get(f"{ADMIN}/{fl}/measurementProtocolSecrets", timeout=60)
        seg = (r.json().get("measurementProtocolSecrets") or []) if r.ok else []
        if not seg:
            r = s.post(f"{ADMIN}/{fl}/measurementProtocolSecrets", timeout=60, json={"displayName": "crm"})
            seg = [r.json()] if r.ok else []
            if not r.ok:
                msgs.append(f"chave de envio de vendas nao criada: {_erro(r)}")
        if seg:
            rp = WordPress(blog).session.post(f"{blog.url}/wp-json/autopilot/v1/ga4-secret", json={"secret": seg[0]["secretValue"]}, timeout=60)
            msgs.append("vendas fechadas passam a ser enviadas ao Analytics pelo servidor" if rp.ok else "atualize o plugin para enviar vendas ao Analytics")
    except Exception as e:  # noqa: BLE001
        msgs.append(f"chave de envio de vendas: {str(e)[:100]}")
    write_json(_arquivo(blog), salvo)
    msgs.append(f"ID de medicao: {mid}")
    msgs.append(_instalar_tag(blog, mid))
    return msgs


def _relatorio(s, prop: str, corpo: dict, metodo: str = "runReport") -> list[dict]:
    r = s.post(f"{DATA}/properties/{prop}:{metodo}", json=corpo, timeout=60)
    if not r.ok:
        raise RuntimeError(_erro(r))
    j = r.json()
    dims = [d["name"] for d in j.get("dimensionHeaders") or []]
    mets = [m["name"] for m in j.get("metricHeaders") or []]
    out = []
    for row in j.get("rows") or []:
        it = {d: row["dimensionValues"][i]["value"] for i, d in enumerate(dims)}
        for i, m in enumerate(mets):
            v = row["metricValues"][i]["value"]
            it[m] = float(v) if "." in v else int(v)
        out.append(it)
    return out


def relatorio(blog: Blog, dias: int = 28) -> dict[str, Any]:
    d = dados(blog)
    prop = d.get("property_id")
    if not prop:
        return {}
    s, email = _sessao()
    if not s:
        return {}
    fim = date.today() - timedelta(days=1)
    per = [{"startDate": str(fim - timedelta(days=dias - 1)), "endDate": str(fim)}]
    try:
        tot = _relatorio(s, prop, {"dateRanges": per, "metrics": [{"name": n} for n in
                         ("activeUsers", "sessions", "screenPageViews", "engagedSessions", "keyEvents")]})
        canais = _relatorio(s, prop, {"dateRanges": per, "dimensions": [{"name": "sessionDefaultChannelGroup"}],
                                      "metrics": [{"name": "sessions"}], "orderBys": [{"metric": {"metricName": "sessions"}, "desc": True}]})
        dia = _relatorio(s, prop, {"dateRanges": per, "dimensions": [{"name": "date"}], "metrics": [{"name": "activeUsers"}],
                                   "orderBys": [{"dimension": {"dimensionName": "date"}}]})
        evs = _relatorio(s, prop, {"dateRanges": per, "dimensions": [{"name": "eventName"}], "metrics": [{"name": "eventCount"}],
                                   "dimensionFilter": {"filter": {"fieldName": "eventName", "inListFilter": {"values": EVENTOS}}}})
        pags = _relatorio(s, prop, {"dateRanges": per, "dimensions": [{"name": "pagePath"}], "metrics": [{"name": "screenPageViews"}],
                                    "orderBys": [{"metric": {"metricName": "screenPageViews"}, "desc": True}], "limit": 10})
        try:  # visitas hora a hora (ultimos 3 dias): serve para o filtro de 24 horas do /stats
            hr = _relatorio(s, prop, {"dateRanges": [{"startDate": str(date.today() - timedelta(days=2)), "endDate": str(date.today())}],
                                      "dimensions": [{"name": "dateHour"}], "metrics": [{"name": "sessions"}, {"name": "activeUsers"}],
                                      "orderBys": [{"dimension": {"dimensionName": "dateHour"}}]})
        except Exception:  # noqa: BLE001
            hr = []
    except Exception as e:  # noqa: BLE001
        msg = str(e)
        log(blog.data_dir, f"ga4 relatorio: {msg}")
        if "403" in msg:
            msg = f"Sem acesso ao GA4 ({msg[:160]}). Adicione {email} como Leitor na propriedade e ative a API Google Analytics Data."
        return {"erro": msg}
    t = tot[0] if tot else {}
    return {"periodo_dias": dias, "usuarios": t.get("activeUsers", 0), "sessoes": t.get("sessions", 0),
            "visualizacoes": t.get("screenPageViews", 0), "sessoes_engajadas": t.get("engagedSessions", 0),
            "eventos_chave": t.get("keyEvents", 0),
            "canais": {c["sessionDefaultChannelGroup"]: c["sessions"] for c in canais},
            "usuarios_dia": [{"data": f"{x['date'][:4]}-{x['date'][4:6]}-{x['date'][6:]}", "usuarios": x["activeUsers"]} for x in dia],
            "contatos": {e["eventName"]: e["eventCount"] for e in evs},
            "paginas": {p["pagePath"]: p["screenPageViews"] for p in pags},
            "horas": [{"h": x["dateHour"], "sessoes": x.get("sessions", 0), "usuarios": x.get("activeUsers", 0)} for x in hr],
            "measurement_id": d.get("measurement_id"), "property_id": prop, "account_id": d.get("account_id")}


def link_looker(blog: Blog) -> dict[str, str]:
    """Links que criam, na conta Google de quem clicar, um relatorio pronto do Looker Studio (Linking API)."""
    from urllib.parse import quote
    d = dados(blog)
    dom = blog.url.split("//")[-1].strip("/")
    out = {}
    if d.get("property_id") and d.get("account_id"):
        out["ga4"] = ("https://lookerstudio.google.com/reporting/create?r.reportName=" + quote(f"{dom} - Google Analytics")
                      + f"&ds.ds0.connector=googleAnalytics&ds.ds0.accountId={d['account_id']}&ds.ds0.propertyId={d['property_id']}")
    gp = blog.get("gsc_property")
    if gp:
        out["search_console"] = ("https://lookerstudio.google.com/reporting/create?r.reportName=" + quote(f"{dom} - Search Console")
                                 + "&ds.ds0.connector=searchConsole&ds.ds0.siteUrl=" + quote(gp, safe="")
                                 + "&ds.ds0.tableType=SITE_IMPRESSION&ds.ds0.searchType=WEB")
    return out


def tempo_real(blog: Blog) -> dict[str, Any]:
    """Pessoas no site agora (ultimos 30 min do GA4 em tempo real) e paginas que estao vendo."""
    d = dados(blog)
    prop = d.get("property_id")
    s, _ = _sessao()
    if not prop or not s:
        return {}
    try:
        tot = _relatorio(s, prop.replace("properties/", ""), {"metrics": [{"name": "activeUsers"}]}, "runRealtimeReport")
        pg = _relatorio(s, prop.replace("properties/", ""), {"dimensions": [{"name": "unifiedScreenName"}], "metrics": [{"name": "activeUsers"}],
                                                              "orderBys": [{"metric": {"metricName": "activeUsers"}, "desc": True}], "limit": 5}, "runRealtimeReport")
    except Exception as e:  # noqa: BLE001
        return {"erro": str(e)[:200]}
    return {"agora": (tot[0].get("activeUsers", 0) if tot else 0),
            "paginas": [{"pagina": x.get("unifiedScreenName", ""), "usuarios": x.get("activeUsers", 0)} for x in pg]}


def resumo(blog: Blog) -> dict[str, Any]:
    """Resumo do GA4 para o painel: 7 e 28 dias de visitas e cliques (WhatsApp, telefone, formulario) + gente online agora."""
    d = dados(blog)
    prop = d.get("property_id")
    if not prop:
        return {}
    r7, r28 = relatorio(blog, 7), relatorio(blog, 28)
    if not r28 or r28.get("erro"):
        return {"erro": (r28 or {}).get("erro", "sem dados")}

    def cut(r):
        c = r.get("contatos") or {}
        return {"usuarios": r.get("usuarios", 0), "sessoes": r.get("sessoes", 0), "paginas_vistas": r.get("visualizacoes", 0),
                "cliques_whatsapp": c.get("clique_whatsapp", 0), "cliques_telefone": c.get("clique_telefone", 0),
                "formularios": c.get("generate_lead", 0), "vendas": c.get("venda_fechada", 0),
                "cta": {k: c.get(k, 0) for k in CTAS}}
    out = {"atualizado": datetime.now().isoformat(timespec="minutes"), "d7": cut(r7 or {}), "d28": cut(r28), "canais": r28.get("canais", {}),
           "paginas": r28.get("paginas", {}), "tempo_real": tempo_real(blog)}
    write_json(blog.data_dir / "ga4_resumo.json", out)
    return out
