"""5단계: 데이터 저장 — 결과를 SQLite에 저장"""

import logging
from pathlib import Path
from verifier.models import VerifiedClaim, AggregatedResult
from verifier.config import CLAUDE_MODEL
from verifier import database as db

logger = logging.getLogger(__name__)


def store_results(
    filepath: Path,
    title: str,
    claims: list[VerifiedClaim],
    aggregated: AggregatedResult,
    total_cost: float,
    notes: str = "",
) -> int:
    """검증 결과를 DB에 저장. 반환: book_id"""
    db.init_db()

    fhash = db.file_hash(filepath)
    text = filepath.read_text(encoding="utf-8")

    # 기존 동일 파일 확인 (중복 방지 해제 — 같은 파일도 여러 번 검증 가능하도록)
    # 해시 충돌 시 notes에 차이를 두어 구분
    existing = db.get_book_by_hash(fhash)
    if existing:
        # 해시가 같으면 기존 ID 재사용 가능하지만, 여기선 새로운 검증 세트를 저장
        book_id = existing["id"]
        logger.info(f"기존 책 발견 (id={book_id}), 검증 결과만 추가")
    else:
        book_id = db.insert_book(title, filepath.name, fhash, len(text), notes)
        logger.info(f"새 책 등록 (id={book_id})")

    # 주장 + 검증 결과 저장
    for claim in claims:
        claim_id = db.insert_claim(book_id, claim.model_dump(), CLAUDE_MODEL)
        if claim.verdict != "not_checked":
            db.insert_verification(claim_id, claim.model_dump(), CLAUDE_MODEL)

    # 리포트 저장
    db.insert_report(book_id, {
        "total_claims": aggregated.total_claims,
        "verified_claims": aggregated.verified_count,
        "contradicted_claims": aggregated.contradicted_count,
        "insufficient_claims": aggregated.insufficient_count,
        "overall_score": aggregated.overall_score,
        "pass_status": aggregated.pass_status,
        "summary": f"verified={aggregated.verified_count}, contradicted={aggregated.contradicted_count}",
        "total_cost_usd": total_cost,
    })

    db.update_book_status(book_id, "completed")
    logger.info(f"DB 저장 완료 (book_id={book_id})")
    return book_id
