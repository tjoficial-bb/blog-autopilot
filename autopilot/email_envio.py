"""Envio de e-mails pelo SMTP da Hostinger (caixa propria do site). A senha fica so no Secret SMTP_PASSWORD do GitHub."""
from __future__ import annotations

import os
import smtplib
import ssl
from email.message import EmailMessage
from email.utils import formatdate, make_msgid

HOST = os.getenv("SMTP_HOST") or "smtp.hostinger.com"
PORTA = int(os.getenv("SMTP_PORT") or 465)
USUARIO = os.getenv("SMTP_USER") or "sac@brasmed.de"


def configurado() -> bool:
    return bool(os.getenv("SMTP_PASSWORD"))


def conectar() -> smtplib.SMTP:
    senha = os.getenv("SMTP_PASSWORD") or ""
    if not senha:
        raise RuntimeError("Falta o Secret SMTP_PASSWORD no GitHub (senha da caixa de e-mail da Hostinger)")
    if PORTA == 465:
        s = smtplib.SMTP_SSL(HOST, PORTA, context=ssl.create_default_context(), timeout=40)
    else:
        s = smtplib.SMTP(HOST, PORTA, timeout=40)
        s.starttls(context=ssl.create_default_context())
    s.login(USUARIO, senha)
    return s


def montar(para: str, assunto: str, corpo: str, nome: str = "", responder_para: str = "") -> EmailMessage:
    m = EmailMessage()
    m["From"] = f"{nome} <{USUARIO}>" if nome else USUARIO
    m["To"] = para
    m["Subject"] = assunto
    m["Date"] = formatdate(localtime=False)
    m["Message-ID"] = make_msgid(domain=USUARIO.split("@")[-1])
    if responder_para:
        m["Reply-To"] = responder_para
    m.set_content(corpo)
    return m


# ---- IMAP (mesma caixa): copia na pasta Enviados e leitura das respostas ----
IMAP_HOST = os.getenv("IMAP_HOST") or "imap.hostinger.com"


def _imap():
    import imaplib
    senha = os.getenv("SMTP_PASSWORD") or ""
    if not senha:
        raise RuntimeError("sem senha")
    c = imaplib.IMAP4_SSL(IMAP_HOST, 993, timeout=40)
    c.login(USUARIO, senha)
    return c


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


def salvar_enviado(msg: EmailMessage) -> str:
    """Poe uma copia da mensagem na pasta Enviados da caixa (o SMTP sozinho nao faz isso). Nunca derruba o envio."""
    import imaplib
    import time
    try:
        c = _imap()
        pasta = _pasta_enviados(c)
        c.append(f'"{pasta}"', "\\Seen", imaplib.Time2Internaldate(time.time()), msg.as_bytes())
        c.logout()
        return pasta
    except Exception as e:  # noqa: BLE001
        return f"nao salvou em Enviados: {type(e).__name__}: {str(e)[:100]}"


def respostas(dominios: set[str], dias: int = 45) -> list[dict]:
    """Mensagens recebidas na caixa vindas de algum dos dominios (quem respondeu aos nossos e-mails)."""
    import email
    from datetime import date, timedelta
    from email.header import decode_header, make_header
    c = _imap()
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
