"""Gửi một tin qua từng kênh. Phân loại lỗi để worker quyết định thử lại hay bỏ:
RetryLater (tạm thời, có thể kèm số giây chờ), PermanentError (sai địa chỉ, bị chặn: không thử lại)."""
import json
import smtplib
import socket
import urllib.error
import urllib.request
from email.message import EmailMessage


class RetryLater(Exception):
    def __init__(self, message, after=None):
        super().__init__(message)
        self.after = after


class PermanentError(Exception):
    pass


def _post_json(url, payload, timeout=15):
    req = urllib.request.Request(url, data=json.dumps(payload).encode(), method="POST",
                                 headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.status, r.read()
    except urllib.error.HTTPError as e:
        return e.code, e.read()
    except (urllib.error.URLError, TimeoutError, ConnectionError) as e:
        raise RetryLater(f"mạng: {e}") from e


def _classify_http(status, body, what):
    if 200 <= status < 300:
        return
    text = body[:300].decode(errors="replace")
    if status == 429:
        after = None
        try:
            after = json.loads(body).get("parameters", {}).get("retry_after")
        except (ValueError, AttributeError):
            pass
        raise RetryLater(f"{what} 429 quá tải", after=after)
    if status >= 500 or status in (408, 409):
        raise RetryLater(f"{what} {status}: {text}")
    raise PermanentError(f"{what} {status}: {text}")


def send_telegram(cfg, d):
    status, body = _post_json(f"{cfg.telegram_api}/bot{cfg.telegram_token}/sendMessage",
                              {"chat_id": d["address"], "text": d["body"][:4096]})
    _classify_http(status, body, "Telegram")


def send_teams(cfg, d):
    status, body = _post_json(cfg.teams_webhook, json.loads(d["body"]))
    _classify_http(status, body, "Teams")


class _SMTPv4(smtplib.SMTP):
    """Chỉ dùng IPv4: runner GitHub Actions không ra được IPv6 (giống notify.py)."""

    def _get_socket(self, host, port, timeout):
        infos = socket.getaddrinfo(host, port, socket.AF_INET, socket.SOCK_STREAM)
        return socket.create_connection(infos[0][4], timeout)


def send_email(cfg, d):
    msg = EmailMessage()
    msg["Subject"], msg["From"], msg["To"] = d["subject"], cfg.mail_from, d["address"]
    msg["Message-ID"] = f"<{d['idem_key'].replace('|', '.')}@curriculum>"   # cùng tin thì cùng Message-ID
    msg.set_content(d["body"])
    try:
        with _SMTPv4(cfg.smtp_host, cfg.smtp_port, timeout=30) as smtp:
            if cfg.smtp_starttls:
                smtp.starttls()
            if cfg.smtp_user:
                smtp.login(cfg.smtp_user, cfg.smtp_password)
            smtp.send_message(msg)
    except smtplib.SMTPRecipientsRefused as e:
        raise PermanentError(f"SMTP từ chối người nhận: {e.recipients}") from e
    except smtplib.SMTPResponseException as e:
        if 500 <= e.smtp_code < 600 and e.smtp_code not in (552,):
            raise PermanentError(f"SMTP {e.smtp_code}") from e
        raise RetryLater(f"SMTP {e.smtp_code}") from e
    except (smtplib.SMTPException, OSError) as e:
        raise RetryLater(f"SMTP: {type(e).__name__}: {e}") from e


SENDERS = {"email": send_email, "telegram": send_telegram, "teams": send_teams}
