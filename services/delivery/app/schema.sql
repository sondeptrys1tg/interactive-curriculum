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

-- ---------------------------------------------------------------- Phân phối theo đăng ký (phần 1, 12/2026)
-- Các bảng trên tạo bằng CREATE TABLE IF NOT EXISTS nên DB đã có sẵn không nhận cột mới; vì vậy cột mới thêm bằng
-- ALTER TABLE ... IF NOT EXISTS, CHECK thì bỏ rồi tạo lại. Chạy lại nhiều lần vẫn không sao.

-- Người nhận: thêm người theo dõi (trưởng khoa, phòng đào tạo...), chủ đề, tần suất, xác nhận hai bước, kênh mới.
ALTER TABLE subscribers DROP CONSTRAINT IF EXISTS subscribers_kind_check;
ALTER TABLE subscribers ADD CONSTRAINT subscribers_kind_check CHECK (kind IN ('student', 'teacher', 'follower'));
ALTER TABLE subscribers ADD COLUMN IF NOT EXISTS programs text[] NOT NULL DEFAULT '{}';   -- ngành theo dõi thêm
ALTER TABLE subscribers ADD COLUMN IF NOT EXISTS mode text NOT NULL DEFAULT 'affected';  -- affected | all
ALTER TABLE subscribers ADD COLUMN IF NOT EXISTS frequency text NOT NULL DEFAULT 'now';  -- now | weekly
-- Người có sẵn trước khi thêm cột (do quản trị nạp) coi là đã xác nhận; người tự đăng ký về sau mặc định chưa.
ALTER TABLE subscribers ADD COLUMN IF NOT EXISTS confirmed boolean NOT NULL DEFAULT true;
ALTER TABLE subscribers ALTER COLUMN confirmed SET DEFAULT false;
ALTER TABLE subscribers ADD COLUMN IF NOT EXISTS confirm_sent_at timestamptz;          -- chống gửi thư xác nhận liên tục
ALTER TABLE subscribers ADD COLUMN IF NOT EXISTS confirm_count integer NOT NULL DEFAULT 0;
ALTER TABLE subscribers ADD COLUMN IF NOT EXISTS source text NOT NULL DEFAULT 'import'; -- import | web
ALTER TABLE subscribers ADD COLUMN IF NOT EXISTS zalo_user_id text;
ALTER TABLE subscribers ADD COLUMN IF NOT EXISTS messenger_psid text;
ALTER TABLE subscribers DROP CONSTRAINT IF EXISTS subscribers_mode_check;
ALTER TABLE subscribers ADD CONSTRAINT subscribers_mode_check CHECK (mode IN ('affected', 'all'));
ALTER TABLE subscribers DROP CONSTRAINT IF EXISTS subscribers_frequency_check;
ALTER TABLE subscribers ADD CONSTRAINT subscribers_frequency_check CHECK (frequency IN ('now', 'weekly'));
CREATE UNIQUE INDEX IF NOT EXISTS subscribers_email_lower ON subscribers (lower(email)) WHERE source = 'web';

-- Tin: kênh mới; tin không thuộc sự kiện phát hành nào (thư xác nhận, bản tin gộp) có event_id NULL;
-- khoa của tin để worker lấy đúng tài khoản kênh của khoa; header hủy nhận một chạm cho email.
ALTER TABLE deliveries DROP CONSTRAINT IF EXISTS deliveries_channel_check;
ALTER TABLE deliveries ADD CONSTRAINT deliveries_channel_check
    CHECK (channel IN ('email', 'telegram', 'teams', 'discord', 'zalo', 'messenger'));
ALTER TABLE deliveries ALTER COLUMN event_id DROP NOT NULL;
ALTER TABLE deliveries ADD COLUMN IF NOT EXISTS faculty text;
ALTER TABLE deliveries ADD COLUMN IF NOT EXISTS unsubscribe_url text;

-- Bản tin gộp tuần: người chọn 'weekly' không nhận tin ngay; mỗi lần phát hành để lại một mục ở đây.
-- digest_delivery = id tin bản tin đã gom mục này (NULL = chưa gom). Gom và đánh dấu trong cùng một giao dịch.
CREATE TABLE IF NOT EXISTS digest_items (
    id              bigserial PRIMARY KEY,
    subscriber_id   text NOT NULL REFERENCES subscribers (id) ON DELETE CASCADE,
    event_id        text NOT NULL REFERENCES events (id),
    tag             text NOT NULL,
    relation        text NOT NULL,                    -- direct | indirect | follow
    subject         text NOT NULL,
    lines           jsonb NOT NULL,
    digest_key      text,                             -- khóa lần gom (NULL = chưa gom)
    created_at      timestamptz NOT NULL DEFAULT now(),
    UNIQUE (subscriber_id, event_id)
);
CREATE INDEX IF NOT EXISTS digest_items_pending ON digest_items (subscriber_id) WHERE digest_key IS NULL;

-- Mỗi tuần chỉ chạy gom một lần dù có nhiều tiến trình digest (INSERT ... ON CONFLICT DO NOTHING).
CREATE TABLE IF NOT EXISTS digest_runs (
    week   text PRIMARY KEY,                          -- 2026-W49
    ran_at timestamptz NOT NULL DEFAULT now(),
    sent   integer NOT NULL DEFAULT 0
);

-- Khoa tự kết nối kênh (bước 1.5b). Delivery Service không giữ tài khoản Zalo, Discord... chung cho mọi khoa:
-- mỗi khoa gắn tài khoản của mình qua cổng web. config là JSON đã mã hóa bằng Fernet (khóa CHANNEL_SECRET_KEY
-- nằm ngoài DB), API không bao giờ trả lại bản rõ.
CREATE TABLE IF NOT EXISTS channel_accounts (
    faculty         text NOT NULL,
    channel         text NOT NULL CHECK (channel IN ('email', 'telegram', 'teams', 'discord', 'zalo', 'messenger')),
    config          text NOT NULL,                    -- Fernet token
    summary         jsonb NOT NULL DEFAULT '{}',      -- bản che để hiện lại (s***@gmail.com, ...ab12)
    status          text NOT NULL DEFAULT 'connected' CHECK (status IN ('connected', 'failing')),
    last_error      text,
    last_checked_at timestamptz,
    updated_by      text NOT NULL DEFAULT '',
    updated_at      timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (faculty, channel)
);

-- Ngành thuộc khoa nào (cổng web gửi sang, vì chỉ cổng web biết khoa).
CREATE TABLE IF NOT EXISTS program_faculties (
    program text PRIMARY KEY,
    faculty text NOT NULL
);

-- Nhật ký thay đổi tài khoản kênh: ai đổi, lúc nào, làm gì (không ghi token).
CREATE TABLE IF NOT EXISTS channel_audit (
    id      bigserial PRIMARY KEY,
    faculty text NOT NULL,
    channel text NOT NULL,
    action  text NOT NULL,     -- set, delete, test, failing, recovered
    actor   text NOT NULL DEFAULT '',
    detail  text NOT NULL DEFAULT '',
    at      timestamptz NOT NULL DEFAULT now()
);

-- ---------------------------------------------------------------- Chịu tải (phần 2, 12/2026)
-- Mức ưu tiên của tin: 0 = trực tiếp (môn của người nhận bị đổi; thư xác nhận), 1 = gián tiếp, giảng viên, kênh chung,
-- 2 = theo dõi cả ngành, 3 = bản tin tuần. Relay lấy tin theo (priority, id) và chỉ đẩy vào Redis khi hàng đợi của
-- kênh còn chỗ (RELAY_MAX_BACKLOG), nên lúc 10.000 tin dồn một lúc, tin trực tiếp vẫn đi trước tin theo dõi.
ALTER TABLE deliveries ADD COLUMN IF NOT EXISTS priority smallint NOT NULL DEFAULT 1;
CREATE INDEX IF NOT EXISTS deliveries_ready ON deliveries (channel, priority, id) WHERE status = 'pending';

-- ---------------------------------------------------------------- Chiến dịch nội dung (ADR 0023, 12/2026)
-- Một nội dung chia thành nhiều bài, mỗi bài một giờ đăng. Bài là tin nhắn (trạng thái phân phối), không phải dữ liệu
-- chương trình: chương trình vẫn chỉ nằm trong Git (ADR 0022). Tới giờ, app/campaign.py chọn người nhận và ghi tin vào
-- deliveries trong cùng giao dịch với việc đánh dấu bài 'released'.
CREATE TABLE IF NOT EXISTS campaigns (
    id           bigserial PRIMARY KEY,
    faculty      text,                              -- khoa sở hữu (tài khoản kênh của khoa); NULL = tài khoản chung
    program      text NOT NULL,
    tag          text,                              -- phiên bản chương trình mà chiến dịch giới thiệu (không bắt buộc)
    title        text NOT NULL,
    audience     text[] NOT NULL,                   -- group, followers
    status       text NOT NULL DEFAULT 'draft' CHECK (status IN ('draft', 'scheduled', 'done', 'cancelled')),
    created_by   text NOT NULL DEFAULT '',
    created_at   timestamptz NOT NULL DEFAULT now(),
    approved_by  text,
    approved_at  timestamptz,
    cancelled_by text,
    cancelled_at timestamptz
);
CREATE INDEX IF NOT EXISTS campaigns_faculty ON campaigns (faculty, id);

CREATE TABLE IF NOT EXISTS campaign_posts (
    id          bigserial PRIMARY KEY,
    campaign_id bigint NOT NULL REFERENCES campaigns (id) ON DELETE CASCADE,
    seq         integer NOT NULL,
    send_at     timestamptz NOT NULL,
    title       text NOT NULL,
    body        text NOT NULL,
    link        text NOT NULL DEFAULT '',
    status      text NOT NULL DEFAULT 'waiting' CHECK (status IN ('waiting', 'released', 'cancelled')),
    released_at timestamptz,
    messages    integer,                            -- số tin đã ghi vào outbox lúc đăng
    UNIQUE (campaign_id, seq)
);
CREATE INDEX IF NOT EXISTS campaign_posts_due ON campaign_posts (send_at) WHERE status = 'waiting';

-- Tin thuộc bài nào (NULL = tin phát hành, thư xác nhận, bản tin tuần), để đếm đã gửi/lỗi theo từng bài.
ALTER TABLE deliveries ADD COLUMN IF NOT EXISTS campaign_post_id bigint REFERENCES campaign_posts (id);
CREATE INDEX IF NOT EXISTS deliveries_campaign_post ON deliveries (campaign_post_id) WHERE campaign_post_id IS NOT NULL;
