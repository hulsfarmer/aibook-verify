"""1단계: 주장 추출 — 마크다운 파일에서 검증 가능한 사실 주장을 추출"""

import json
import logging
import re
from anthropic import Anthropic
from verifier.config import ANTHROPIC_API_KEY, CLAUDE_MODEL, LLM_TEMPERATURE, CHUNK_MAX_CHARS, EXTRACT_MAX_TOKENS
from verifier.models import ExtractedClaim
from verifier.prompts.extract_claims import SYSTEM, USER_TEMPLATE

logger = logging.getLogger(__name__)
client = Anthropic(api_key=ANTHROPIC_API_KEY)


def split_into_chapters(text: str) -> list[tuple[str, str]]:
    """마크다운을 장 단위로 분할. 반환: [(chapter_name, chapter_text), ...]"""
    # ## 또는 # 으로 시작하는 헤더를 장 구분자로 사용
    pattern = r'^(#{1,2}\s+.+)$'
    parts = re.split(pattern, text, flags=re.MULTILINE)

    chapters = []
    if parts[0].strip():
        chapters.append(("서문", parts[0].strip()))

    for i in range(1, len(parts), 2):
        header = parts[i].strip().lstrip("#").strip()
        body = parts[i + 1].strip() if i + 1 < len(parts) else ""
        if body:
            chapters.append((header, body))

    # 장이 없으면 전체를 하나의 장으로
    if not chapters:
        chapters.append(("전체", text))

    return chapters


def chunk_text(text: str, max_chars: int = CHUNK_MAX_CHARS) -> list[str]:
    """너무 긴 텍스트를 문단 단위로 분할"""
    if len(text) <= max_chars:
        return [text]

    paragraphs = text.split("\n\n")
    chunks = []
    current = ""

    for para in paragraphs:
        if len(current) + len(para) + 2 > max_chars and current:
            chunks.append(current)
            current = para
        else:
            current = current + "\n\n" + para if current else para

    if current:
        chunks.append(current)

    return chunks


def extract_claims_from_chunk(chapter: str, text: str) -> list[ExtractedClaim]:
    """단일 청크에서 주장 추출"""
    prompt = USER_TEMPLATE.format(chapter_text=text)

    for attempt in range(3):
        try:
            response = client.messages.create(
                model=CLAUDE_MODEL,
                max_tokens=EXTRACT_MAX_TOKENS,
                temperature=LLM_TEMPERATURE,
                system=SYSTEM,
                messages=[{"role": "user", "content": prompt}],
            )

            raw = response.content[0].text.strip()
            # JSON 배열 추출 (마크다운 코드블록 처리)
            if raw.startswith("```"):
                raw = re.sub(r'^```\w*\n?', '', raw)
                raw = re.sub(r'\n?```$', '', raw)

            claims_data = json.loads(raw)
            claims = []
            for c in claims_data:
                claim = ExtractedClaim(
                    claim_text=c.get("claim_text", ""),
                    claim_type=c.get("claim_type", "other"),
                    source_mentioned=c.get("source_mentioned"),
                    context_snippet=c.get("context_snippet", ""),
                    extraction_confidence=c.get("extraction_confidence", "medium"),
                    chapter=chapter,
                )
                if claim.claim_text:
                    claims.append(claim)

            logger.info(f"  [{chapter}] {len(claims)}개 주장 추출됨")
            return claims

        except json.JSONDecodeError as e:
            logger.warning(f"  [{chapter}] JSON 파싱 실패 (시도 {attempt + 1}/3): {e}")
            if attempt == 2:
                logger.error(f"  [{chapter}] 3회 실패, 건너뜀")
                return []
        except Exception as e:
            logger.error(f"  [{chapter}] API 오류 (시도 {attempt + 1}/3): {e}")
            if attempt == 2:
                return []

    return []


def extract_all_claims(text: str) -> list[ExtractedClaim]:
    """전체 텍스트에서 주장 추출 (메인 진입점)"""
    chapters = split_into_chapters(text)
    logger.info(f"총 {len(chapters)}개 장(섹션) 감지됨")

    all_claims = []
    for chapter_name, chapter_text in chapters:
        chunks = chunk_text(chapter_text)
        for chunk in chunks:
            claims = extract_claims_from_chunk(chapter_name, chunk)
            all_claims.extend(claims)

    logger.info(f"총 {len(all_claims)}개 주장 추출 완료")
    return all_claims
