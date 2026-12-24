"""Sending a one-time code by email: the fallback for signing in when a text message does not arrive.

Providers (KM_MAIL_PROVIDER):
- `smtp`: any mail server (KM_SMTP_HOST, KM_SMTP_PORT, KM_SMTP_USER, KM_SMTP_PASSWORD, KM_MAIL_FROM). The connection is always
  encrypted (TLS from the start on port 465, STARTTLS otherwise), except to a server on this machine. Written against Python's
  smtplib and tested with a stand-in; NOT YET RUN AGAINST A REAL MAIL SERVICE.
- `memory`, `file`: development and test only; they keep the message instead of sending it, under the same rule as the SMS
  stand-ins (demo mode, or KM_DEV_SMS=1).
"""
import json
import smtplib
import ssl
from contextlib import contextmanager
from email.message import EmailMessage

DEV_PROVIDERS = ('memory', 'file')
PROVIDERS = ('smtp', *DEV_PROVIDERS)
LOCAL_HOSTS = ('localhost', '127.0.0.1', '::1')
OUTBOX = []             # what the `memory` provider "sent": {'to', 'subject', 'body'}; tests read it


class MailError(Exception):
    pass


def configured(cfg) -> bool:
    """Whether an email can be sent right now."""
    if cfg.mail_provider == 'smtp':
        return bool(cfg.smtp_host and cfg.mail_from)
    if cfg.mail_provider in DEV_PROVIDERS:
        return bool(cfg.demo_mode or cfg.dev_sms) and (cfg.mail_provider != 'file' or bool(cfg.mail_file))
    return False


def send(cfg, to: str, subject: str, body: str) -> None:
    """Sends one plain-text message. Raises MailError if it could not be sent."""
    if not configured(cfg):
        raise MailError('no mail provider is set up')
    if cfg.mail_provider == 'memory':
        OUTBOX.append({'to': to, 'subject': subject, 'body': body})
        return
    if cfg.mail_provider == 'file':
        with open(cfg.mail_file, 'a', encoding='utf-8') as f:
            f.write(json.dumps({'to': to, 'subject': subject, 'body': body}, ensure_ascii=False) + '\n')
        return
    deliver(cfg, to, subject, body)


@contextmanager
def _connected(cfg):
    """A connection to the mail server, encrypted and signed in."""
    secure = ssl.create_default_context()
    if cfg.smtp_port == 465:
        server = smtplib.SMTP_SSL(cfg.smtp_host, cfg.smtp_port, timeout=10, context=secure)
    else:
        server = smtplib.SMTP(cfg.smtp_host, cfg.smtp_port, timeout=10)
    with server:
        if cfg.smtp_port != 465 and cfg.smtp_host not in LOCAL_HOSTS:
            server.starttls(context=secure)             # raises if the server cannot encrypt: the code is not sent in the clear
        if cfg.smtp_user:
            server.login(cfg.smtp_user, cfg.smtp_password)
        yield server


def deliver(cfg, to, subject, body):
    """Sends through the mail server, whatever provider is chosen."""
    try:
        message = EmailMessage()
        message['From'], message['To'], message['Subject'] = cfg.mail_from, to, subject
        message.set_content(body)
        with _connected(cfg) as server:
            server.send_message(message)
    except (smtplib.SMTPException, OSError, ValueError) as e:
        raise MailError(f'the mail server did not take the message ({type(e).__name__})') from None


def sign_in(cfg):
    """Connects and signs in, and sends nothing: for scripts/verify_live.py."""
    try:
        with _connected(cfg):
            pass
    except (smtplib.SMTPException, OSError, ValueError) as e:
        raise MailError(f'could not connect or sign in to the mail server ({type(e).__name__})') from None
