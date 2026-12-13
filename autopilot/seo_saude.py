"""Teste diario de saude do SEO de cada blog (le /autopilot/v1/saude do plugin), avisa por e-mail se algo piorar."""
import os
from datetime import date
from .storage import read_json, write_json
from .wordpress import WordPress


def _sync_negocio(b, wp) -> None:
    from .pipeline import preferencias
    lead = (preferencias(b) or {}).get("lead") or {}
    if lead.get("ativo") and lead.get("empresa"):
        tel = lead.get("telefone") or ("+" + lead["whatsapp"] if lead.get("whatsapp") else "")
        wp.session.post(f"{b.url.rstrip('/')}/wp-json/autopilot/v1/negocio",
                        json={"nome": lead["empresa"], "telefone": tel, "cidade": lead.get("cidade", ""), "uf": lead.get("uf", ""), "pais": "BR"}, timeout=60)


def problemas(r: dict) -> list[str]:
    P = []
    if not r.get("blog_public"):
        P.append("site bloqueado para buscadores (Configuracoes > Leitura)")
    if r.get("noindex"):
        P.append(f"{len(r['noindex'])} pagina(s) com noindex")
    if r.get("sem_descricao"):
        P.append(f"{len(r['sem_descricao'])} pagina(s) sem descricao")
    if r.get("titulos_duplicados"):
        P.append(f"{len(r['titulos_duplicados'])} titulo(s) duplicado(s)")
    if r.get("sem_imagem"):
        P.append(f"{len(r['sem_imagem'])} artigo(s) sem imagem de destaque")
    if len(r.get("plugins_seo") or []) > 1:
        P.append("dois plugins de SEO ativos ao mesmo tempo")
    if r.get("top_404") and max(v["n"] for v in r["top_404"].values()) >= 5:
        P.append("enderecos com muitos erros 404: " + ", ".join(list(r["top_404"])[:3]))
    return P


def rodar(blogs, so: str = "", corrigir: bool = True) -> list[str]:
    out, novos = [], {}
    for key, b in blogs.items():
        if (so and key != so) or not os.getenv(b.get("wp_password_env") or "", ""):
            continue
        try:
            wp = WordPress(b)
            url = f"{b.url.rstrip('/')}/wp-json/autopilot/v1/saude"
            r = wp.session.post(url, json={}, timeout=120) if corrigir else wp.session.get(url, timeout=90)
            if not r.ok:
                out.append(f"[{key}] saude: precisa do plugin 1.82 ({r.status_code})")
                continue
            _sync_negocio(b, wp)
            d = r.json()
            P = problemas(d)
            antes = read_json(b.data_dir / "seo_saude.json", {}).get("problemas", [])
            write_json(b.data_dir / "seo_saude.json", {"data": str(date.today()), "problemas": P, **d})
            if d.get("corrigidos"):
                out.append(f"[{key}] descricao criada em {len(d['corrigidos'])} pagina(s): {d['corrigidos']}")
            out.append(f"[{key}] SEO saude: {d['paginas']} paginas | " + ("; ".join(P) if P else "tudo certo"))
            if [x for x in P if x not in antes]:
                novos[key] = [x for x in P if x not in antes]
        except Exception as e:  # noqa: BLE001
            out.append(f"[{key}] saude: erro {str(e)[:100]}")
    if novos and not so:
        try:
            from . import email_envio
            from .resumo_semanal import DEST
            cta = email_envio.conta(blogs["brasmed"])
            if email_envio.configurado(cta):
                txt = "Problemas novos de SEO encontrados hoje:\n\n" + "\n".join(f"{blogs[k].url}\n  - " + "\n  - ".join(v) for k, v in novos.items())
                smtp = email_envio.conectar(cta)
                smtp.send_message(email_envio.montar(cta, DEST, "Alerta de SEO - Blog Autopilot", txt, nome="Blog Autopilot", responder_para=cta.usuario))
                smtp.quit()
                out.append("alerta enviado por e-mail")
        except Exception as e:  # noqa: BLE001
            out.append(f"alerta: erro {str(e)[:80]}")
    return out
