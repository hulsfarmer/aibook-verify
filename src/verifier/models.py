"""Pydantic 모델 — 단계 간 데이터는 반드시 이 모델들을 통해 전달"""

from pydantic import BaseModel, Field
from typing import Optional
from datetime import datetime


# 1단계 출력: 주장 추출
class ExtractedClaim(BaseModel):
    claim_text: str
    claim_type: str  # statistic, quote, event, definition, other
    source_mentioned: Optional[str] = None
    context_snippet: str
    extraction_confidence: str  # high, medium, low
    chapter: Optional[str] = None


# 2단계 출력: 검증 가능성 분류
class ClassifiedClaim(ExtractedClaim):
    priority: str  # high, medium, low
    verifiable: bool
    reasoning: str = ""


# 3단계 출력: 외부 검증
class VerifiedClaim(ClassifiedClaim):
    verdict: str  # verified, contradicted, insufficient, not_checked
    confidence: float = Field(default=0.0, ge=0.0, le=1.0)
    evidence_summary: str = ""
    search_queries_used: list[str] = Field(default_factory=list)
    sources_found: list[str] = Field(default_factory=list)
    cost_usd: float = 0.0


# 4단계 출력: 결과 종합
class AggregatedResult(BaseModel):
    total_claims: int
    verified_count: int
    contradicted_count: int
    insufficient_count: int
    not_checked_count: int
    overall_score: float  # 0.0 ~ 100.0
    pass_status: str  # pass, fail, manual_review_needed
    critical_findings: list[VerifiedClaim] = Field(default_factory=list)


# 6단계 출력: 리포트
class Report(BaseModel):
    book_title: str
    filename: str
    processed_at: datetime = Field(default_factory=datetime.now)
    processing_time_seconds: float = 0.0
    total_cost_usd: float = 0.0
    model: str = ""
    summary: AggregatedResult
    all_claims: list[VerifiedClaim] = Field(default_factory=list)
    breakdown_by_type: dict = Field(default_factory=dict)
    recommendations: list[str] = Field(default_factory=list)
