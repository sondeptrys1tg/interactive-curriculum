"""Token bucket dùng chung trong Redis cho mỗi tài khoản gửi (bot Telegram, Zalo OA, trang Facebook, webhook Discord).

Mỗi xô là một HASH {tokens, ts} ở khóa `ratelimit:<kênh>:<khoa|chung>`. Toàn bộ phần đọc, nạp, trừ chạy trong một
script Lua, nên Redis thực hiện nó nguyên tử: 3 worker của cùng một tài khoản không thể cùng thấy "còn token" rồi cùng
trừ. Giờ lấy bằng lệnh TIME của Redis chứ không dùng giờ của từng máy worker, vì đồng hồ các máy có thể lệch nhau.

    b = TokenBucket(r, "ratelimit:zalo:cntt", rate=15, burst=15)
    wait = b.acquire()    # 0 = được gửi, đã trừ 1 token; > 0 = số giây phải chờ, chưa trừ gì

Tham khảo: Stripe "Scaling your API with rate limiters" (2017); Redis "Scripting with Lua", "TIME".
"""

# KEYS[1] = khóa xô; ARGV = rate (token/giây), burst (sức chứa), n (số token cần).
# Trả về chuỗi số giây phải chờ ("0" = đã lấy được): Lua đổi số thực sang số nguyên khi trả về, nên trả chuỗi.
ACQUIRE = """
local rate = tonumber(ARGV[1])
local burst = tonumber(ARGV[2])
local n = tonumber(ARGV[3])
local t = redis.call('TIME')
local now = tonumber(t[1]) + tonumber(t[2]) / 1000000

local state = redis.call('HMGET', KEYS[1], 'tokens', 'ts')
local tokens = tonumber(state[1])
local ts = tonumber(state[2])
if tokens == nil or ts == nil then
  tokens = burst
  ts = now
end

local elapsed = now - ts
if elapsed < 0 then elapsed = 0 end
tokens = math.min(burst, tokens + elapsed * rate)

local wait = 0
if tokens >= n then
  tokens = tokens - n
else
  wait = (n - tokens) / rate
end

redis.call('HSET', KEYS[1], 'tokens', tostring(tokens), 'ts', tostring(now))
-- Xô bỏ không thì tự biến mất: sau thời gian nạp đầy (burst / rate) xô đã về trạng thái đầy, giữ hay xóa như nhau.
local ttl = math.ceil(burst / rate * 1000) + 1000
redis.call('PEXPIRE', KEYS[1], ttl)
return tostring(wait)
"""


class TokenBucket:
    def __init__(self, redis, key, rate, burst):
        if rate <= 0 or burst <= 0:
            raise ValueError("rate và burst phải lớn hơn 0")
        self.r, self.key, self.rate, self.burst = redis, key, float(rate), float(burst)
        self._script = redis.register_script(ACQUIRE)

    def acquire(self, n=1):
        """0 nếu lấy được n token (đã trừ); ngược lại số giây phải chờ tới khi đủ n token, không trừ gì.
        Xin nhiều hơn sức chứa thì không bao giờ đủ: báo lỗi thay vì bắt chờ mãi."""
        if n > self.burst:
            raise ValueError(f"cần {n} token nhưng xô chỉ chứa {self.burst:g}")
        return float(self._script(keys=[self.key], args=[self.rate, self.burst, n]))
