"""Dịch vụ AI.

- /v1/plan/review: bản giữ chỗ, người làm AI thay bằng mô hình thật (giữ đúng contracts/ai-api.yaml).
- /v1/change/message: viết thông báo thay đổi theo người nhận và kênh (Claude, có câu mẫu dự phòng).
- /v1/curriculum/ask: hỏi đáp về chương trình đã phát hành (Claude, có tra cứu theo mã môn dự phòng).
AI không bao giờ sửa hay phát hành chương trình: chỉ viết chữ từ dữ liệu đã có.
"""
import os
from typing import Literal

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel

from . import curriculum, messages, qa
from .llm import Claude

MODEL_VERSION = os.getenv("MODEL_VERSION", "placeholder-0")
MAX_COURSES_PER_TERM = 6

app = FastAPI(title="Interactive Curriculum AI", version="0.2.0")
app.state.claude = Claude()
app.state.store = curriculum.Store.from_env()


class PlanTerm(BaseModel):
    term: int
    courses: list[str]


class ReviewRequest(BaseModel):
    program: Literal["IT", "CS", "DS"]
    plan: list[PlanTerm]
    completed: list[str] = []


class Comment(BaseModel):
    course: str | None = None
    term: int | None = None
    severity: Literal["info", "warning", "error"]
    message: str


class ReviewResponse(BaseModel):
    comments: list[Comment]
    model_version: str


@app.get("/health")
def health():
    claude = app.state.claude
    return {"status": "ok", "service": "ai", "model_version": MODEL_VERSION, "llm": claude.version,
            "llm_calls_today": claude.calls, "llm_usd_today": round(claude.spent, 4)}


@app.post("/v1/plan/review", response_model=ReviewResponse)
def review_plan(req: ReviewRequest) -> ReviewResponse:
    comments = []
    for t in req.plan:
        if len(t.courses) > MAX_COURSES_PER_TERM:
            comments.append(Comment(
                term=t.term,
                severity="warning",
                message=f"Kỳ {t.term} có {len(t.courses)} môn, có thể quá tải.",
            ))
    if not comments:
        comments.append(Comment(severity="info", message="Kế hoạch hợp lệ (nhận xét giữ chỗ)."))
    return ReviewResponse(comments=comments, model_version=MODEL_VERSION)


@app.post("/v1/change/message", response_model=messages.ChangeMessage)
def change_message(req: messages.ChangeMessageRequest) -> messages.ChangeMessage:
    return messages.write(req, app.state.claude)


@app.post("/v1/curriculum/ask", response_model=qa.AskResponse)
def curriculum_ask(req: qa.AskRequest) -> qa.AskResponse:
    try:
        return qa.ask(req, app.state.store, app.state.claude)
    except curriculum.Unavailable as e:
        raise HTTPException(503, str(e)) from e
