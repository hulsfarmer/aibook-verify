"""4단계: 결과 종합 — 검증 결과를 집계하고 점수 산출"""

import logging
from verifier.models import VerifiedClaim, AggregatedResult

logger = logging.getLogger(__name__)


def aggregate_results(claims: list[VerifiedClaim]) -> AggregatedResult:
    """검증 결과를 종합 (메인 진입점)"""
    total = len(claims)
    verified = sum(1 for c in claims if c.verdict == "verified")
    contradicted = sum(1 for c in claims if c.verdict == "contradicted")
    insufficient = sum(1 for c in claims if c.verdict == "insufficient")
    not_checked = sum(1 for c in claims if c.verdict == "not_checked")

    # 점수 산출: 검증 시도한 주장 중 verified 비율 (contradicted가 많을수록 감점)
    checked = verified + contradicted + insufficient
    if checked > 0:
        score = ((verified / checked) * 100) - (contradicted * 5)  # contradicted 1건당 5점 감점
        score = max(0.0, min(100.0, score))
    else:
        score = 50.0  # 검증 시도 없으면 중립

    # 통과 판정
    if contradicted == 0:
        pass_status = "pass"
    elif contradicted <= 2 and score >= 70:
        pass_status = "manual_review_needed"
    else:
        pass_status = "fail"

    # 주요 발견 (contradicted + 높은 신뢰도)
    critical = sorted(
        [c for c in claims if c.verdict == "contradicted"],
        key=lambda c: c.confidence,
        reverse=True,
    )

    logger.info(f"종합: verified={verified}, contradicted={contradicted}, "
                f"insufficient={insufficient}, not_checked={not_checked}")
    logger.info(f"점수: {score:.1f}, 판정: {pass_status}")

    return AggregatedResult(
        total_claims=total,
        verified_count=verified,
        contradicted_count=contradicted,
        insufficient_count=insufficient,
        not_checked_count=not_checked,
        overall_score=round(score, 1),
        pass_status=pass_status,
        critical_findings=critical,
    )
