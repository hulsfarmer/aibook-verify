"""3단계: 외부 검증 — 도서 API + LLM 지식으로 검증 (web_search 미사용)"""

import json
import logging
import re
import time
from anthropic import Anthropic, RateLimitError, APIConnectionError, APITimeoutError
from verifier.config import (
    ANTHROPIC_API_KEY, CLAUDE_MODEL_VERIFY, LLM_TEMPERATURE, VERIFY_MAX_TOKENS,
    COST_INPUT_PER_M_SONNET, COST_OUTPUT_PER_M_SONNET,
    COST_INPUT_PER_M_OPUS, COST_OUTPUT_PER_M_OPUS,
)
from verifier.models import ClassifiedClaim, VerifiedClaim
from verifier.stages.book_apis import verify_with_books

logger = logging.getLogger(__name__)
client = Anthropic(api_key=ANTHROPIC_API_KEY)

VERIFY_SYSTEM = """당신은 팩트 체커입니다.

규칙:
- 주장의 수치/날짜를 당신이 아는 정확한 값과 비교하세요.
- "약" 등 근사치 표현이 있으면 합리적 범위(±10%)는 허용하세요.
- 그러나 명백한 오류(2배 이상 차이, 연도 틀림, 단위 오류, 사실 왜곡)는 반드시 contradicted로 판정하세요.
- correct_value에 적은 값과 claim_value가 다르면 verdict도 반드시 contradicted여야 합니다.
- 확실히 모르면 insufficient. 추측으로 verified하지 마세요."""

VERIFY_TEMPLATE = """주장: "{claim_text}"
맥락: "{context_snippet}"
{source_line}
{book_evidence_section}

JSON으로만 응답:
{{
  "claim_value": "주장의 핵심 수치/날짜",
  "correct_value": "정확한 값 (모르면 unknown)",
  "verdict": "verified | contradicted | insufficient",
  "confidence": 0.0~1.0,
  "evidence_summary": "판단 근거 1~2문장"
}}"""


def _parse_json(text: str) -> dict:
    raw = text.strip()
    if "```" in raw:
        match = re.search(r'```(?:json)?\s*\n?(.*?)\n?```', raw, re.DOTALL)
        if match:
            raw = match.group(1)
    try:
        return json.loads(raw)
    except json.JSONDecodeError:
        match = re.search(r'\{[^{}]*"verdict"[^{}]*\}', raw, re.DOTALL)
        if match:
            try:
                return json.loads(match.group(0))
            except json.JSONDecodeError:
                pass
    return {}


def verify_single_claim(claim: ClassifiedClaim) -> VerifiedClaim:
    """단일 주장 검증: 도서 API 증거 + LLM 지식"""
    # 도서 API로 증거 수집 (무료)
    book_result = verify_with_books(claim.claim_text, claim.source_mentioned)

    source_line = f'출처: "{claim.source_mentioned}"' if claim.source_mentioned else ""
    if book_result["found"]:
        book_section = f"도서 검색 결과:\n{book_result['evidence']}"
    else:
        book_section = "도서 검색 결과: 관련 정보 없음. 당신의 지식만으로 판단하세요."

    prompt = VERIFY_TEMPLATE.format(
        claim_text=claim.claim_text,
        context_snippet=claim.context_snippet,
        source_line=source_line,
        book_evidence_section=book_section,
    )

    for attempt in range(5):
        try:
            response = client.messages.create(
                model=CLAUDE_MODEL_VERIFY,
                max_tokens=512,
                temperature=LLM_TEMPERATURE,
                system=VERIFY_SYSTEM,
                messages=[{"role": "user", "content": prompt}],
            )

            if "opus" in CLAUDE_MODEL_VERIFY:
                cost_in, cost_out = COST_INPUT_PER_M_OPUS, COST_OUTPUT_PER_M_OPUS
            else:
                cost_in, cost_out = COST_INPUT_PER_M_SONNET, COST_OUTPUT_PER_M_SONNET
            cost = (response.usage.input_tokens / 1_000_000) * cost_in + \
                   (response.usage.output_tokens / 1_000_000) * cost_out

            result = _parse_json(response.content[0].text)
            verdict = result.get("verdict", "insufficient")
            if verdict not in ("verified", "contradicted", "insufficient"):
                verdict = "insufficient"

            sources = book_result["sources"] if book_result["found"] else []

            return VerifiedClaim(
                **claim.model_dump(),
                verdict=verdict,
                confidence=min(max(result.get("confidence", 0.5), 0.0), 1.0),
                evidence_summary=result.get("evidence_summary", ""),
                search_queries_used=book_result.get("search_queries", []),
                sources_found=sources,
                cost_usd=cost,
            )

        except RateLimitError:
            wait = 30 * (attempt + 1)
            logger.warning(f"Rate limit, {wait}초 대기 (시도 {attempt + 1}/5)")
            time.sleep(wait)
        except (APIConnectionError, APITimeoutError) as e:
            wait = 10 * (attempt + 1)
            logger.warning(f"연결 오류, {wait}초 후 재시도 (시도 {attempt + 1}/5): {e}")
            time.sleep(wait)
        except Exception as e:
            logger.error(f"검증 실패 (시도 {attempt + 1}/5): {e}")
            if attempt == 4:
                return VerifiedClaim(
                    **claim.model_dump(),
                    verdict="insufficient",
                    confidence=0.0,
                    evidence_summary=f"검증 실패: {e}",
                    cost_usd=0.0,
                )
            time.sleep(5)

    return VerifiedClaim(**claim.model_dump(), verdict="insufficient")


def verify_all_claims(claims: list[ClassifiedClaim]) -> list[VerifiedClaim]:
    """검증 가능한 주장만 필터링하여 검증"""
    verified = []
    to_verify = [c for c in claims if c.verifiable and c.priority in ("high", "medium")]
    skip = [c for c in claims if not c.verifiable or c.priority == "low"]

    logger.info(f"검증 대상: {len(to_verify)}개, 건너뜀: {len(skip)}개")

    for i, claim in enumerate(to_verify):
        logger.info(f"  [{i + 1}/{len(to_verify)}] {claim.claim_text[:50]}...")
        result = verify_single_claim(claim)
        verified.append(result)
        logger.info(f"    → {result.verdict} (신뢰도: {result.confidence:.2f}, ${result.cost_usd:.4f})")

        # Rate limit 방지
        if i < len(to_verify) - 1:
            time.sleep(3)

    for claim in skip:
        verified.append(VerifiedClaim(
            **claim.model_dump(),
            verdict="not_checked",
            confidence=0.0,
            evidence_summary="검증 대상 아님 (low priority 또는 검증 불가)",
        ))

    total_cost = sum(c.cost_usd for c in verified)
    logger.info(f"검증 완료. 총 비용: ${total_cost:.4f}")
    return verified
