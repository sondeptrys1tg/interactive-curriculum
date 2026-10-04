"""Dịch vụ AI: bản giữ chỗ.

Người làm AI thay phần logic trong review_plan bằng mô hình thật,
nhưng giữ nguyên đường dẫn và định dạng trong contracts/ai-api.yaml.
"""
import os
from typing import Literal

from fastapi import FastAPI
from pydantic import BaseModel

MODEL_VERSION = os.getenv("MODEL_VERSION", "placeholder-0")
MAX_COURSES_PER_TERM = 6

app = FastAPI(title="Interactive Curriculum AI", version="0.1.0")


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
    return {"status": "ok", "service": "ai", "model_version": MODEL_VERSION}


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
