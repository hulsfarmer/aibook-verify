"""6단계: 리포트 생성 — JSON 파일 + 터미널 출력"""

import json
import logging
from collections import Counter
from datetime import datetime
from pathlib import Path
from rich.console import Console
from rich.panel import Panel
from rich.table import Table
from rich.text import Text
from verifier.models import VerifiedClaim, AggregatedResult, Report
from verifier.config import REPORT_DIR, CLAUDE_MODEL

logger = logging.getLogger(__name__)
console = Console()


def generate_report(
    title: str,
    filename: str,
    claims: list[VerifiedClaim],
    aggregated: AggregatedResult,
    elapsed_seconds: float,
    total_cost: float,
) -> Report:
    """리포트 객체 생성"""
    # 유형별 분류
    breakdown = {}
    for claim in claims:
        ct = claim.claim_type
        if ct not in breakdown:
            breakdown[ct] = {"verified": 0, "contradicted": 0, "insufficient": 0, "not_checked": 0}
        breakdown[ct][claim.verdict] = breakdown[ct].get(claim.verdict, 0) + 1

    # 권장사항
    recs = []
    for finding in aggregated.critical_findings:
        recs.append(f"'{finding.claim_text[:60]}...' — {finding.evidence_summary}")
    if not recs:
        recs.append("특별히 수정이 필요한 사항이 없습니다.")

    return Report(
        book_title=title,
        filename=filename,
        processed_at=datetime.now(),
        processing_time_seconds=elapsed_seconds,
        total_cost_usd=total_cost,
        model=CLAUDE_MODEL,
        summary=aggregated,
        all_claims=claims,
        breakdown_by_type=breakdown,
        recommendations=recs,
    )


def save_report_json(report: Report) -> Path:
    """JSON 리포트 파일 저장"""
    REPORT_DIR.mkdir(parents=True, exist_ok=True)
    ts = report.processed_at.strftime("%Y%m%d_%H%M%S")
    filename = f"{ts}_{report.filename.replace('.md', '')}.json"
    path = REPORT_DIR / filename

    data = report.model_dump(mode="json")
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    logger.info(f"리포트 저장: {path}")
    return path


def print_report(report: Report):
    """터미널에 리포트 출력 (rich)"""
    s = report.summary

    # 헤더
    console.print()
    console.print(Panel.fit(
        f"[bold]AI 책 검증 시스템 — 리포트[/bold]",
        border_style="blue",
    ))

    # 메타 정보
    meta = Table(show_header=False, box=None, padding=(0, 2))
    meta.add_column(style="dim")
    meta.add_column()
    meta.add_row("책 제목", report.book_title)
    minutes = int(report.processing_time_seconds) // 60
    seconds = int(report.processing_time_seconds) % 60
    meta.add_row("처리 시간", f"{minutes}분 {seconds}초")
    meta.add_row("총 비용", f"${report.total_cost_usd:.2f}")
    meta.add_row("모델", report.model)
    console.print(meta)

    # 종합 판정
    console.print()
    console.print("[bold]종합 판정[/bold]", style="underline")

    result_table = Table(show_header=False, box=None, padding=(0, 2))
    result_table.add_column(style="dim", width=20)
    result_table.add_column()
    result_table.add_row("추출된 주장", f"{s.total_claims}개")

    checked = s.verified_count + s.contradicted_count + s.insufficient_count
    result_table.add_row("검증된 주장", f"{checked}개")
    result_table.add_row("  검증됨", f"[green]{s.verified_count}개[/green]")
    result_table.add_row("  오류 감지", f"[red]{s.contradicted_count}개[/red]")
    result_table.add_row("  확인 불가", f"[yellow]{s.insufficient_count}개[/yellow]")
    result_table.add_row("미검증", f"{s.not_checked_count}개")

    # 판정 표시
    if s.pass_status == "pass":
        status_text = "[bold green]PASS[/bold green]"
    elif s.pass_status == "manual_review_needed":
        status_text = "[bold yellow]MANUAL REVIEW NEEDED[/bold yellow]"
    else:
        status_text = "[bold red]FAIL[/bold red]"

    result_table.add_row("최종 판정", status_text)
    result_table.add_row("정확도 점수", f"{s.overall_score:.1f} / 100.0")
    console.print(result_table)

    # 주요 오류
    if s.critical_findings:
        console.print()
        console.print("[bold]발견된 주요 오류[/bold]", style="underline")
        for i, finding in enumerate(s.critical_findings, 1):
            console.print(f"\n  [{i}] 신뢰도: {finding.confidence:.0%}")
            console.print(f"      주장: {finding.claim_text[:80]}")
            console.print(f"      근거: {finding.evidence_summary}")
            if finding.chapter:
                console.print(f"      위치: {finding.chapter}")

    # 유형별 분류
    if report.breakdown_by_type:
        console.print()
        console.print("[bold]유형별 분류[/bold]", style="underline")
        bt = Table(padding=(0, 1))
        bt.add_column("유형")
        bt.add_column("검증됨", justify="right")
        bt.add_column("오류", justify="right")
        bt.add_column("불확실", justify="right")
        bt.add_column("미검증", justify="right")
        for ctype, counts in report.breakdown_by_type.items():
            bt.add_row(
                ctype,
                str(counts.get("verified", 0)),
                str(counts.get("contradicted", 0)),
                str(counts.get("insufficient", 0)),
                str(counts.get("not_checked", 0)),
            )
        console.print(bt)

    # 권장사항
    console.print()
    console.print("[bold]권장사항[/bold]", style="underline")
    for rec in report.recommendations:
        console.print(f"  - {rec}")

    console.print()
