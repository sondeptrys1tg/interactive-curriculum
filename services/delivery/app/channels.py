"""Gửi một tin qua từng kênh. Phân loại lỗi để worker quyết định thử lại hay bỏ:
RetryLater (tạm thời, có thể kèm số giây chờ), PermanentError (sai địa chỉ, bị chặn: không thử lại),
AuthError (token hoặc webhook của TÀI KHOẢN hỏng: lỗi của khoa chứ không của người nhận, tin chờ khoa sửa).

Mỗi hàm send_<kênh>(cfg, acct, d) nhận acct là cấu hình tài khoản (của khoa, hoặc tài khoản chung lấy từ biến môi
trường, xem app/accounts.py) và d là một dòng deliveries. Địa chỉ API gốc (Telegram, Zalo, Messenger) luôn lấy từ
cfg chứ không từ cấu hình của khoa, để khoa không thể bắt máy chủ gọi tới một địa chỉ tùy ý."""
import json
import smtplib
import socket
import urllib.error
import urllib.parse
import urllib.request
from email.message import EmailMessage


class RetryLater(Exception):
    """Lỗi tạm thời, thử lại sau. throttled=True: nền tảng báo quá tải (429, giới hạn tốc độ). Nền tảng vẫn sống,
    chỉ bảo gửi chậm lại, nên KHÔNG tính là một lần lỗi của circuit breaker; việc giữ tốc độ là của token bucket."""

    def __init__(self, message, after=None, throttled=False):
        super().__init__(message)
        self.after = after
        self.throttled = throttled


class PermanentError(Exception):
    pass


class AuthError(PermanentError):
    """Token sai, hết hạn, bị thu hồi, hoặc webhook đã bị xóa."""


def _post_json(url, payload, timeout=15, headers=None):
    req = urllib.request.Request(url, data=json.dumps(payload).encode(), method="POST",
                                 headers={"Content-Type": "application/json", **(headers or {})})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:  # nosec B310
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
        raise RetryLater(f"{what} 429 quá tải", after=after, throttled=True)
    if status == 401:
        raise AuthError(f"{what} 401: token sai hoặc đã bị thu hồi")
    if status >= 500 or status in (408, 409):
        raise RetryLater(f"{what} {status}: {text}")
    raise PermanentError(f"{what} {status}: {text}")


def send_telegram(cfg, acct, d):
    status, body = _post_json(f"{cfg.telegram_api}/bot{acct['token']}/sendMessage",
                              {"chat_id": d["address"], "text": d["body"][:4096]})
    if status == 404:   # Telegram trả 404 khi token bot sai
        raise AuthError("Telegram 404: token bot sai")
    _classify_http(status, body, "Telegram")


def send_teams(cfg, acct, d):
    status, body = _post_json(acct["webhook"], json.loads(d["body"]))
    if status in (403, 404, 410):
        raise AuthError(f"Teams {status}: webhook đã bị xóa hoặc tắt")
    _classify_http(status, body, "Teams")


DISCORD_LIMIT = 2000


def discord_webhook(acct, program):
    hooks = acct.get("webhooks") or {}
    return hooks.get(program) or hooks.get("*")


def send_discord(cfg, acct, d):
    """Kênh chung của ngành trên Discord, qua webhook. address = mã ngành, để chọn webhook riêng của ngành nếu có.
    allowed_mentions rỗng: nội dung có "@everyone" cũng không ping cả server."""
    url = discord_webhook(acct, d["address"])
    if not url:
        raise AuthError(f"Khoa chưa có webhook Discord cho ngành {d['address']}")
    text = d["body"] if len(d["body"]) <= DISCORD_LIMIT else d["body"][:DISCORD_LIMIT - 1] + "…"
    status, body = _post_json(url + ("&" if "?" in url else "?") + "wait=true",
                              {"content": text, "allowed_mentions": {"parse": []}})
    if status == 429:
        try:
            after = float(json.loads(body).get("retry_after"))
        except (ValueError, TypeError, AttributeError):
            after = None
        raise RetryLater("Discord 429 quá tải", after=after, throttled=True)
    if status in (401, 403, 404):
        raise AuthError(f"Discord {status}: webhook sai hoặc đã bị xóa")
    _classify_http(status, body, "Discord")


# Zalo OA: lỗi nằm trong body (error khác 0) kể cả khi HTTP 200. Mã lỗi cụ thể của Zalo thay đổi theo phiên bản API,
# nên chỉ coi là lỗi token khi thông báo nói về access token; còn lại là lỗi của người nhận (chưa quan tâm OA...).
def send_zalo(cfg, acct, d):
    status, body = _post_json(f"{cfg.zalo_api}/v3.0/oa/message/cs",
                              {"recipient": {"user_id": d["address"]}, "message": {"text": d["body"][:2000]}},
                              headers={"access_token": acct["access_token"]})
    if status != 200:
        _classify_http(status, body, "Zalo")
        return
    try:
        res = json.loads(body)
    except ValueError as e:
        raise RetryLater("Zalo trả về không phải JSON") from e
    if res.get("error", 0) == 0:
        return
    msg = str(res.get("message", ""))
    if "access token" in msg.lower() or "access_token" in msg.lower():
        raise AuthError(f"Zalo {res.get('error')}: {msg}")
    raise PermanentError(f"Zalo {res.get('error')}: {msg}")


def zalo_refresh(cfg, acct):
    """Đổi refresh token lấy access token mới (giống zalo_token() của curriculum/tools/notify.py).
    Trả cấu hình mới (cả refresh token mới nếu Zalo cấp), hoặc None nếu khoa không đưa refresh token."""
    if not all(acct.get(k) for k in ("refresh_token", "app_id", "app_secret")):
        return None
    form = urllib.parse.urlencode({"app_id": acct["app_id"], "refresh_token": acct["refresh_token"],
                                   "grant_type": "refresh_token"}).encode()
    req = urllib.request.Request(cfg.zalo_oauth, data=form, method="POST", headers={
        "Content-Type": "application/x-www-form-urlencoded", "secret_key": acct["app_secret"]})
    try:
        with urllib.request.urlopen(req, timeout=15) as r:  # nosec B310
            res = json.loads(r.read())
    except (urllib.error.URLError, TimeoutError, ConnectionError, ValueError) as e:
        raise RetryLater(f"Zalo OAuth: {e}") from e
    if not res.get("access_token"):
        raise AuthError(f"Zalo không cấp token mới: {str(res)[:200]}")
    return {**acct, "access_token": res["access_token"], "refresh_token": res.get("refresh_token") or acct["refresh_token"]}


# Messenger Send API. Ngoài 24 giờ kể từ lần cuối người dùng nhắn trang, chỉ gửi được với message tag hợp lệ.
MESSENGER_RETRY_CODES = {4, 17, 32, 613}   # giới hạn tốc độ của Graph API
MESSENGER_AUTH_CODES = {190}               # access token không hợp lệ hoặc hết hạn


def send_messenger(cfg, acct, d):
    payload = {"recipient": {"id": d["address"]}, "message": {"text": d["body"][:2000]}}
    if acct.get("tag"):
        payload.update(messaging_type="MESSAGE_TAG", tag=acct["tag"])
    else:
        payload["messaging_type"] = "UPDATE"
    status, body = _post_json(f"{cfg.messenger_api}/me/messages?access_token={urllib.parse.quote(acct['page_token'])}", payload)
    if 200 <= status < 300:
        return
    try:
        err = json.loads(body).get("error", {})
    except (ValueError, AttributeError):
        err = {}
    code = err.get("code")
    if code in MESSENGER_AUTH_CODES:
        raise AuthError(f"Messenger {code}: {err.get('message', '')[:200]}")
    if code in MESSENGER_RETRY_CODES or status == 429:
        raise RetryLater(f"Messenger {code or status}: quá tải", throttled=True)
    if status >= 500:
        raise RetryLater(f"Messenger {status}: lỗi máy chủ")
    raise PermanentError(f"Messenger {code or status}: {str(err.get('message', ''))[:200]}")


class _SMTPv4(smtplib.SMTP):
    """Chỉ dùng IPv4: runner GitHub Actions không ra được IPv6 (giống notify.py)."""

    def _get_socket(self, host, port, timeout):
        infos = socket.getaddrinfo(host, port, socket.AF_INET, socket.SOCK_STREAM)
        return socket.create_connection(infos[0][4], timeout)


def send_email(cfg, acct, d):
    msg = EmailMessage()
    msg["Subject"], msg["From"], msg["To"] = d["subject"], acct["mail_from"], d["address"]
    msg["Message-ID"] = f"<{d['idem_key'].replace('|', '.')}@curriculum>"   # cùng tin thì cùng Message-ID
    if d.get("unsubscribe_url"):
        # RFC 8058: nút "Hủy đăng ký" của Gmail/Outlook gửi POST tới link này, không cần mở trang.
        msg["List-Unsubscribe"] = f"<{d['unsubscribe_url']}>"
        msg["List-Unsubscribe-Post"] = "List-Unsubscribe=One-Click"
    msg.set_content(d["body"])
    try:
        with _SMTPv4(acct["host"], int(acct.get("port") or 587), timeout=30) as smtp:
            if acct.get("starttls", True):
                smtp.starttls()
            if acct.get("user"):
                smtp.login(acct["user"], acct.get("password", ""))
            smtp.send_message(msg)
    except smtplib.SMTPAuthenticationError as e:
        raise AuthError(f"SMTP {e.smtp_code}: sai tài khoản hoặc mật khẩu ứng dụng") from e
    except smtplib.SMTPRecipientsRefused as e:
        raise PermanentError(f"SMTP từ chối người nhận: {e.recipients}") from e
    except smtplib.SMTPResponseException as e:
        if 500 <= e.smtp_code < 600 and e.smtp_code not in (552,):
            raise PermanentError(f"SMTP {e.smtp_code}") from e
        raise RetryLater(f"SMTP {e.smtp_code}") from e
    except (smtplib.SMTPException, OSError) as e:
        raise RetryLater(f"SMTP: {type(e).__name__}: {e}") from e


SENDERS = {"email": send_email, "telegram": send_telegram, "teams": send_teams,
           "discord": send_discord, "zalo": send_zalo, "messenger": send_messenger}
