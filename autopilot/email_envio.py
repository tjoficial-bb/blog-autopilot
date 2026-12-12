"""Envio de e-mails pelo SMTP da Hostinger (caixa propria do site). A senha fica so no Secret SMTP_PASSWORD do GitHub."""
from __future__ import annotations

import os
import smtplib
import ssl
from dataclasses import dataclass
from email.message import EmailMessage
from email.utils import formatdate, make_msgid

@dataclass
class Conta:
    """Caixa de e-mail de UM site. Cada site usa so a propria caixa (nunca a de outro site)."""
    usuario: str
    senha: str
    host: str = "smtp.hostinger.com"
    porta: int = 465
    imap_host: str = "imap.hostinger.com"

    @property
    def ok(self) -> bool:
        return bool(self.usuario and self.senha)


def _segredo(nome: str) -> str:
    try:
        from .config import env
        return env(nome, required=False).strip()
    except Exception:  # noqa: BLE001
        return (os.getenv(nome) or "").strip()


def conta(blog) -> Conta:
    """Caixa do site. Endereco: data/<site>/email_envio.json {"usuario": ...} ou Secret SMTP_USER_<SITE>.
    Senha: Secret SMTP_PASSWORD_<SITE> (so o brasmed ainda aceita o antigo SMTP_PASSWORD)."""
    import json
    k = blog.key.upper()
    cfg: dict = {}
    try:
        cfg = json.loads((blog.data_dir / "email_envio.json").read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        pass
    antigo = blog.key == "brasmed"
    usuario = (cfg.get("usuario") or _segredo(f"SMTP_USER_{k}") or (_segredo("SMTP_USER") or "sac@brasmed.de" if antigo else "")).strip()
    senha = _segredo(f"SMTP_PASSWORD_{k}") or (_segredo("SMTP_PASSWORD") if antigo else "")
    host = (cfg.get("host") or _segredo(f"SMTP_HOST_{k}") or (_segredo("SMTP_HOST") if antigo else "") or "smtp.hostinger.com").strip()
    return Conta(usuario, senha, host, int(cfg.get("porta") or 465), cfg.get("imap_host") or host.replace("smtp.", "imap.", 1))


def configurado(c: Conta) -> bool:
    return bool(c and c.ok)


def conectar(c: Conta) -> smtplib.SMTP:
    if not c.ok:
        raise RuntimeError(f"Falta a caixa de e-mail deste site (Secret SMTP_PASSWORD_<SITE> no GitHub e o endereco nos Ajustes)")
    if c.porta == 465:
        s = smtplib.SMTP_SSL(c.host, c.porta, context=ssl.create_default_context(), timeout=40)
    else:
        s = smtplib.SMTP(c.host, c.porta, timeout=40)
        s.starttls(context=ssl.create_default_context())
    s.login(c.usuario, c.senha)
    return s


def montar(c: Conta, para: str, assunto: str, corpo: str, nome: str = "", responder_para: str = "") -> EmailMessage:
    m = EmailMessage()
    m["From"] = f"{nome} <{c.usuario}>" if nome else c.usuario
    m["To"] = para
    m["Subject"] = assunto
    m["Date"] = formatdate(localtime=False)
    m["Message-ID"] = make_msgid(domain=c.usuario.split("@")[-1])
    if responder_para:
        m["Reply-To"] = responder_para
    m.set_content(corpo)
    return m


# ---- IMAP (mesma caixa): copia na pasta Enviados e leitura das respostas ----
def _imap(c: Conta):
    import imaplib
    if not c.ok:
        raise RuntimeError("sem senha")
    i = imaplib.IMAP4_SSL(c.imap_host, 993, timeout=40)
    i.login(c.usuario, c.senha)
    return i


def _pasta_enviados(c) -> str:
    import re
    typ, linhas = c.list()
    nomes = []
    for l in linhas or []:
        t = l.decode("utf-8", "ignore")
        m = re.search(r'\((.*?)\)\s+"(.*?)"\s+"?(.*?)"?$', t)
        if not m:
            continue
        flags, nome = m.group(1), m.group(3)
        if "\\Sent" in flags:
            return nome
        nomes.append(nome)
    for alvo in ("INBOX.Sent", "Sent", "INBOX.Sent Items", "Sent Items", "Enviados", "INBOX.Enviados"):
        if alvo in nomes:
            return alvo
    return "INBOX.Sent"


def salvar_enviado(c: Conta, msg: EmailMessage) -> str:
    """Poe uma copia da mensagem na pasta Enviados da caixa (o SMTP sozinho nao faz isso). Nunca derruba o envio."""
    import imaplib
    import time
    try:
        i = _imap(c)
        pasta = _pasta_enviados(i)
        i.append(f'"{pasta}"', "\\Seen", imaplib.Time2Internaldate(time.time()), msg.as_bytes())
        i.logout()
        return pasta
    except Exception as e:  # noqa: BLE001
        return f"nao salvou em Enviados: {type(e).__name__}: {str(e)[:100]}"


def respostas(cta: Conta, dominios: set[str], dias: int = 45) -> list[dict]:
    """Mensagens recebidas na caixa vindas de algum dos dominios (quem respondeu aos nossos e-mails)."""
    import email
    from datetime import date, timedelta
    from email.header import decode_header, make_header
    c = _imap(cta)
    c.select("INBOX", readonly=True)
    desde = (date.today() - timedelta(days=dias)).strftime("%d-%b-%Y")
    typ, dados = c.search(None, f'(SINCE "{desde}")')
    out = []
    for num in (dados[0].split() if dados and dados[0] else [])[-400:]:
        typ, d = c.fetch(num, "(BODY.PEEK[HEADER.FIELDS (FROM SUBJECT DATE)])")
        if not d or not d[0]:
            continue
        m = email.message_from_bytes(d[0][1])
        de = str(make_header(decode_header(m.get("From", ""))))
        dom = (de.rsplit("@", 1)[-1].strip("> ").lower()) if "@" in de else ""
        dom = dom[4:] if dom.startswith("www.") else dom
        alvo = next((x for x in dominios if dom == x or dom.endswith("." + x) or x.endswith("." + dom)), None)
        if alvo:
            out.append({"dominio": alvo, "de": de[:120], "assunto": str(make_header(decode_header(m.get("Subject", ""))))[:140],
                        "data": m.get("Date", "")[:31]})
    c.logout()
    return out
