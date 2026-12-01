"""Gọi Claude, có trần chi phí mỗi ngày. Lỗi gì cũng ném Unavailable để nơi gọi dùng câu mẫu không cần AI.

AI_PROVIDER   anthropic (Claude API, cần ANTHROPIC_API_KEY)
              bedrock   (Amazon Bedrock, dùng quyền AWS sẵn có của máy: role IAM hoặc AWS_ACCESS_KEY_ID...)
              off       (mặc định khi không có khóa nào: chỉ dùng câu mẫu)
AI_MODEL      mặc định claude-opus-5-5 (trên Bedrock tự thêm tiền tố anthropic.)
AI_MAX_USD_PER_DAY  trần chi phí ước tính mỗi ngày, mặc định 1. Vượt trần thì dùng câu mẫu tới hết ngày (UTC).
"""
import datetime as dt
import logging
import os
import threading

import anthropic

log = logging.getLogger("ai.llm")

# USD cho 1 triệu token (vào, ra), để ước tính chi phí và giữ trần.
PRICES = {"claude-opus-5-5": (4.0, 20.0), "claude-sonnet-5-5": (2.0, 10.0), "claude-haiku-5-5": (0.10, 0.50)}
FALLBACK_BETA = "server-side-fallback-2026-07-01"


class Unavailable(Exception):
    """AI không dùng được lúc này (tắt, hết trần, lỗi mạng, từ chối...)."""


class Claude:
    def __init__(self, provider=None, model=None, max_usd_per_day=None, client=None):
        if provider is None:
            provider = os.getenv("AI_PROVIDER") or ("anthropic" if os.getenv("ANTHROPIC_API_KEY") else "off")
        self.provider = provider
        self.model = model or os.getenv("AI_MODEL", "claude-opus-5-5")
        self.max_usd = float(max_usd_per_day if max_usd_per_day is not None else os.getenv("AI_MAX_USD_PER_DAY", "1"))
        self._client = client
        self._lock = threading.Lock()
        self._day, self.spent = dt.date.today(), 0.0
        self.calls = 0

    @property
    def enabled(self):
        return self.provider in ("anthropic", "bedrock")

    @property
    def version(self):
        return f"{self.provider}:{self.model}" if self.enabled else "template"

    def client(self):
        if self._client is None:
            if self.provider == "bedrock":
                self._client = anthropic.AnthropicBedrockMantle(aws_region=os.getenv("AWS_REGION", "us-east-1"),
                                                                timeout=60, max_retries=2)
            else:
                self._client = anthropic.Anthropic(timeout=60, max_retries=2)
        return self._client

    def _budget_left(self):
        today = dt.date.today()
        if today != self._day:
            self._day, self.spent = today, 0.0
        return self.spent < self.max_usd

    def _charge(self, usage):
        pin, pout = PRICES.get(self.model, PRICES["claude-opus-5-5"])
        tokens_in = (usage.input_tokens or 0) + (getattr(usage, "cache_creation_input_tokens", 0) or 0) * 1.25 \
            + (getattr(usage, "cache_read_input_tokens", 0) or 0) * 0.1
        cost = tokens_in / 1e6 * pin + (usage.output_tokens or 0) / 1e6 * pout
        with self._lock:
            self.spent += cost
            self.calls += 1
        return cost

    def structured(self, system, user, schema, effort="low", max_tokens=4000):
        """Một lần gọi, trả về đối tượng Pydantic `schema` đã kiểm. `system` ổn định nên được cache."""
        if not self.enabled:
            raise Unavailable("AI đang tắt.")
        with self._lock:
            if not self._budget_left():
                raise Unavailable(f"Đã chạm trần chi phí AI hôm nay ({self.max_usd} USD).")
        kwargs = {
            "max_tokens": max_tokens,
            "system": [{"type": "text", "text": system, "cache_control": {"type": "ephemeral"}}],
            "messages": [{"role": "user", "content": user}],
            "output_format": schema,
            "output_config": {"effort": effort},
        }
        try:
            if self.provider == "bedrock":
                # Bedrock chưa có fallbacks phía máy chủ; bị từ chối thì nơi gọi dùng câu mẫu.
                resp = self.client().messages.parse(model=f"anthropic.{self.model}", **kwargs)
            else:
                # Bị bộ lọc an toàn từ chối thì API tự chạy lại trên mô hình dự phòng phù hợp.
                resp = self.client().beta.messages.parse(model=self.model, betas=[FALLBACK_BETA], fallbacks="default",
                                                         **kwargs)
        except anthropic.APIStatusError as e:
            log.warning("Claude %s: %s (request %s)", e.status_code, e.message, e.request_id if hasattr(e, "request_id") else "-")
            raise Unavailable(f"Claude trả lỗi {e.status_code}.") from e
        except anthropic.APIConnectionError as e:
            raise Unavailable("Không kết nối được Claude.") from e
        cost = self._charge(resp.usage)
        log.info("Claude %s: %s token vào, %s token ra, ~%.4f USD", self.model, resp.usage.input_tokens,
                 resp.usage.output_tokens, cost)
        if resp.stop_reason == "refusal":
            raise Unavailable("Claude từ chối yêu cầu này.")
        if resp.stop_reason == "max_tokens" or resp.parsed_output is None:
            raise Unavailable("Câu trả lời của Claude không đầy đủ.")
        return resp.parsed_output
