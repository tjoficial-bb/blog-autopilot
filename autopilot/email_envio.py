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
