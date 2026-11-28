-- Lược đồ dịch vụ gửi thông báo. Chạy lại nhiều lần không sao (IF NOT EXISTS).

-- Người nhận: thay cho curriculum/subscribers.yaml, để email không nằm trong Git.
CREATE TABLE IF NOT EXISTS subscribers (
    id               text PRIMARY KEY,                -- SV001, GV002
    kind             text NOT NULL CHECK (kind IN ('student', 'teacher')),
    name             text NOT NULL,
    email            text,
    program          text,                            -- sinh viên: ngành; giảng viên: NULL
    courses          text[] NOT NULL DEFAULT '{}',    -- sinh viên: kế hoạch học; giảng viên: môn phụ trách
    telegram_chat_id text,
    channels         text[] NOT NULL DEFAULT '{email}',  -- kênh người nhận chọn trên trang tự quản lý
    active           boolean NOT NULL DEFAULT true,      -- false = đã hủy đăng ký
    token            text NOT NULL UNIQUE,               -- link tự quản lý, không cần mật khẩu
    updated_at       timestamptz NOT NULL DEFAULT now()
);

-- Sự kiện phát hành (CloudEvents). id trùng thì bỏ qua: gửi lại cùng sự kiện không tạo tin mới.
CREATE TABLE IF NOT EXISTS events (
    id          text PRIMARY KEY,
    type        text NOT NULL,
    source      text NOT NULL,
    tag         text NOT NULL,
    data        jsonb NOT NULL,
    received_at timestamptz NOT NULL DEFAULT now()
);

-- Outbox: mỗi dòng là một tin cần gửi, ghi cùng giao dịch với sự kiện.
-- idem_key = <tag>|<kênh>|<người nhận>: cùng một phiên bản không bao giờ gửi hai lần cho một người trên một kênh.
CREATE TABLE IF NOT EXISTS deliveries (
    id              bigserial PRIMARY KEY,
    event_id        text NOT NULL REFERENCES events (id),
    idem_key        text NOT NULL UNIQUE,
    recipient       text NOT NULL,                   -- id người nhận, hoặc 'broadcast' cho tin chung
    kind            text NOT NULL,
    channel         text NOT NULL CHECK (channel IN ('email', 'telegram', 'teams')),
    address         text NOT NULL,
    subject         text NOT NULL DEFAULT '',
    body            text NOT NULL,
    status          text NOT NULL DEFAULT 'pending' CHECK (status IN ('pending', 'queued', 'sent', 'dead')),
    attempts        integer NOT NULL DEFAULT 0,
    next_attempt_at timestamptz NOT NULL DEFAULT now(),
    last_error      text,
    created_at      timestamptz NOT NULL DEFAULT now(),
    updated_at      timestamptz NOT NULL DEFAULT now(),
    sent_at         timestamptz
);
CREATE INDEX IF NOT EXISTS deliveries_due ON deliveries (next_attempt_at) WHERE status = 'pending';
CREATE INDEX IF NOT EXISTS deliveries_queued ON deliveries (updated_at) WHERE status = 'queued';
CREATE INDEX IF NOT EXISTS deliveries_event ON deliveries (event_id, status);

-- Đồng bộ (G4): mỗi hệ thống đích phải phản ánh phiên bản mới nhất của mỗi ngành.
-- Khác deliveries (mỗi tin gửi một lần): đây là trạng thái mong muốn. Worker đối soát (app/sync.py) so phiên
-- bản đích đang có với expected_version, lệch thì đẩy lại, đích sập thì cứ thử lại tới khi khớp, không bỏ cuộc.
CREATE TABLE IF NOT EXISTS sync_targets (
    target           text NOT NULL,                   -- lms, pages
    program          text NOT NULL,
    tag              text NOT NULL,                   -- bản phát hành đang mong muốn
    expected_version text NOT NULL,
    observed_version text,                            -- phiên bản đích báo ở lần kiểm tra gần nhất
    payload          jsonb NOT NULL,
    mode             text NOT NULL CHECK (mode IN ('push', 'observe')),   -- observe: chỉ kiểm tra, không đẩy được
    status           text NOT NULL DEFAULT 'pending' CHECK (status IN ('pending', 'in_sync', 'failing', 'waiting')),
    attempts         integer NOT NULL DEFAULT 0,      -- số lần lỗi liên tiếp (tính backoff)
    applies          integer NOT NULL DEFAULT 0,      -- số lần đã đẩy cho phiên bản này
    drift_count      integer NOT NULL DEFAULT 0,      -- số lần đích tự lệch sau khi đã khớp (có người sửa tay)
    last_error       text,
    desired_at       timestamptz NOT NULL DEFAULT now(),   -- lúc nhận phiên bản mong muốn
    synced_at        timestamptz,                          -- lúc đích khớp lần đầu: synced_at - desired_at = thời gian hội tụ
    last_checked_at  timestamptz,
    next_check_at    timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (target, program)
);
CREATE INDEX IF NOT EXISTS sync_targets_due ON sync_targets (next_check_at);

-- Nhật ký đồng bộ: những lần đổi trạng thái (nhận phiên bản, lỗi, đẩy, khớp, phát hiện lệch), để xem lại và đo.
CREATE TABLE IF NOT EXISTS sync_log (
    id      bigserial PRIMARY KEY,
    target  text NOT NULL,
    program text NOT NULL,
    tag     text NOT NULL,
    action  text NOT NULL,      -- desired, ignored, error, applied, converged, drift, waiting
    ok      boolean NOT NULL,
    detail  text NOT NULL DEFAULT '',
    at      timestamptz NOT NULL DEFAULT now()
);
