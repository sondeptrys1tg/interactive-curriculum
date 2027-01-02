"""Gọi Delivery Service (services/delivery) để khoa tự kết nối tài khoản kênh của mình (Discord, Zalo OA,
Messenger, Telegram, email SMTP, Teams). Cổng web kiểm tra người bấm là người duyệt của khoa; Delivery Service chỉ
nhận token quản trị (DELIVERY_ADMIN_TOKEN), mã hóa cấu hình và không bao giờ trả lại token ở dạng rõ.
Không có DELIVERY_URL thì phần "Kênh thông báo" không hiện, các phần khác của cổng web vẫn chạy."""
import httpx

from . import httpclient

LABELS = {"email": "Email (SMTP của khoa)", "telegram": "Telegram", "teams": "Microsoft Teams", "discord": "Discord",
          "zalo": "Zalo OA", "messenger": "Facebook Messenger"}
HELP = {
    "email": "Máy chủ SMTP của khoa (ví dụ smtp.gmail.com, cổng 587, mật khẩu ứng dụng). Để trống thì dùng email chung.",
    "telegram": "Token bot từ @BotFather; chat_id là nhóm chung của khoa (thêm bot vào nhóm trước).",
    "teams": "URL webhook của kênh Teams (Workflows: 'Post to a channel when a webhook request is received').",
    "discord": "Mỗi dòng một webhook: 'cs=https://discord.com/api/webhooks/...' cho từng ngành, hoặc chỉ một URL cho mọi "
               "ngành của khoa (Server Settings → Integrations → Webhooks).",
    "zalo": "Access token của Zalo Official Account của khoa. Thêm refresh token, App ID, App secret để hệ thống tự gia hạn "
            "(access token Zalo hết hạn sau khoảng 25 giờ).",
    "messenger": "Page access token của trang Facebook của khoa. Ngoài 24 giờ kể từ khi người dùng nhắn trang, cần chọn "
                 "message tag (ví dụ ACCOUNT_UPDATE) đúng chính sách của Meta.",
}


class DeliveryError(Exception):
    pass


NO_TOKEN = ("Chưa đặt DELIVERY_ADMIN_TOKEN cho cổng web. Đặt bằng đúng ADMIN_TOKEN của dịch vụ gửi thông báo "
            "(stack thử compose.test.yaml dùng test-admin), rồi chạy lại cổng web.")
BAD_TOKEN = ("Dịch vụ gửi thông báo từ chối token quản trị: DELIVERY_ADMIN_TOKEN của cổng web phải trùng "
             "ADMIN_TOKEN của dịch vụ (stack thử compose.test.yaml dùng test-admin).")


def client(cfg):
    token = cfg.delivery_admin_token
    http = httpclient.make_client(cfg.delivery_url, 20, {"Authorization": f"Bearer {token}"} if token else None)
    if http is not None and not token:
        # Header "Bearer " rỗng bị httpx từ chối (LocalProtocolError): báo thẳng thiếu biến thay vì lỗi khó hiểu.
        http.missing_admin_token = True
    return http


def problem(http):
    """Lỗi cấu hình thấy được trước khi gọi (cho trang Quản trị), hoặc None."""
    return NO_TOKEN if getattr(http, "missing_admin_token", False) else None


def _call(http, method, path, payload=None):
    if problem(http):
        raise DeliveryError(problem(http))
    try:
        r = httpclient.request(http, method, path, json=payload)
    except httpx.HTTPError as e:
        raise DeliveryError(f"Không gọi được dịch vụ gửi thông báo: {httpclient.explain(e, http)}. "
                            "Kiểm tra stack ở services/delivery đã chạy và DELIVERY_URL của cổng web.") from e
    if r.status_code == 401:
        raise DeliveryError(BAD_TOKEN)
    if r.status_code >= 400:
        try:
            detail = r.json().get("detail")
        except ValueError:
            detail = None
        raise DeliveryError(detail if isinstance(detail, str) else f"Dịch vụ gửi thông báo trả lỗi {r.status_code}.")
    return r.json()


def channels(http, faculty):
    return _call(http, "GET", f"/faculties/{faculty}/channels")


def set_programs(http, faculty, programs):
    return _call(http, "PUT", f"/faculties/{faculty}/programs", {"programs": list(programs)})


def save(http, faculty, channel, config, actor):
    return _call(http, "PUT", f"/faculties/{faculty}/channels/{channel}", {"config": config, "actor": actor})


def remove(http, faculty, channel, actor):
    return _call(http, "DELETE", f"/faculties/{faculty}/channels/{channel}?actor={actor}")


def test(http, faculty, channel, address, actor):
    return _call(http, "POST", f"/faculties/{faculty}/channels/{channel}/test", {"address": address, "actor": actor})


def config_from_form(channel, fields, form):
    """Form → cấu hình. Discord: mỗi dòng 'ngành=URL' hoặc một URL."""
    out = {}
    for f in fields:
        v = (form.get(f"f_{f['name']}") or "").strip()
        if not v:
            continue
        if channel == "discord" and f["name"] == "webhooks":
            hooks = {}
            for line in v.splitlines():
                line = line.strip()
                if not line:
                    continue
                key, _, url = line.partition("=") if "=" in line.split("://")[0] else ("*", "", line)
                hooks[key.strip().lower()] = url.strip()
            out["webhooks"] = hooks
        else:
            out[f["name"]] = v
    return out


def releases(http, programs, limit):
    return _call(http, "GET", f"/releases?programs={','.join(programs)}&limit={limit}")["releases"]


# ---------------------------------------------------------------- chiến dịch nội dung (ADR 0023)


def campaigns(http, faculty):
    return _call(http, "GET", f"/campaigns?faculty={faculty}")["campaigns"]


def campaign(http, cid):
    return _call(http, "GET", f"/campaigns/{int(cid)}")


def create_campaign(http, faculty, payload):
    return _call(http, "POST", "/campaigns", {**payload, "faculty": faculty})


def approve_campaign(http, cid, actor):
    return _call(http, "POST", f"/campaigns/{int(cid)}/approve", {"actor": actor})


def cancel_campaign(http, cid, actor):
    return _call(http, "POST", f"/campaigns/{int(cid)}/cancel", {"actor": actor})
