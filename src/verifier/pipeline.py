"""6단계 파이프라인 오케스트레이션"""

import logging
import time
from pathlib import Path
from rich.console import Console
from rich.progress import Progress, SpinnerColumn, TextColumn, TimeElapsedColumn
from verifier.models import Report
from verifier.stages.s1_extract import extract_all_claims
from verifier.stages.s2_classify import classify_all_claims
from verifier.stages.s3_verify import verify_all_claims
from verifier.stages.s4_aggregate import aggregate_results
from verifier.stages.s5_store import store_results
from verifier.stages.s6_report import generate_report, save_report_json, print_report

logger = logging.getLogger(__name__)
console = Console()


def run_pipeline(filepath: Path, title: str = "", notes: str = "") -> Report:
    """전체 검증 파이프라인 실행"""
    if not filepath.exists():
        raise FileNotFoundError(f"파일을 찾을 수 없습니다: {filepath}")

    if not title:
        title = filepath.stem.replace("_", " ")

    text = filepath.read_text(encoding="utf-8")
    console.print(f"\n[bold]검증 시작: {title}[/bold]")
    console.print(f"파일: {filepath.name} ({len(text):,}자)")

    start = time.time()

    with Progress(
        SpinnerColumn(),
        TextColumn("[progress.description]{task.description}"),
        TimeElapsedColumn(),
        console=console,
    ) as progress:
        # 1단계: 주장 추출
        task = progress.add_task("1/6 주장 추출 중...", total=None)
        claims = extract_all_claims(text)
        progress.update(task, description=f"1/6 주장 추출 완료: {len(claims)}개")
        progress.remove_task(task)

        # 2단계: 분류
        task = progress.add_task("2/6 주장 분류 중...", total=None)
        classified = classify_all_claims(claims)
        verifiable = sum(1 for c in classified if c.verifiable)
        progress.update(task, description=f"2/6 분류 완료: {verifiable}개 검증 대상")
        progress.remove_task(task)

        # 3단계: 외부 검증
        to_verify = sum(1 for c in classified if c.verifiable and c.priority in ("high", "medium"))
        task = progress.add_task(f"3/6 외부 검증 중 (0/{to_verify})...", total=None)

        # 검증 진행률을 위한 콜백 대체 — 로그로 확인
        verified = verify_all_claims(classified)
        progress.update(task, description=f"3/6 검증 완료: {to_verify}개 처리")
        progress.remove_task(task)

        # 4단계: 종합
        task = progress.add_task("4/6 결과 종합 중...", total=None)
        aggregated = aggregate_results(verified)
        progress.update(task, description="4/6 종합 완료")
        progress.remove_task(task)

        # 5단계: 저장
        task = progress.add_task("5/6 DB 저장 중...", total=None)
        total_cost = sum(c.cost_usd for c in verified)
        store_results(filepath, title, verified, aggregated, total_cost, notes)
        progress.update(task, description="5/6 저장 완료")
        progress.remove_task(task)

        # 6단계: 리포트
        task = progress.add_task("6/6 리포트 생성 중...", total=None)
        elapsed = time.time() - start
        report = generate_report(title, filepath.name, verified, aggregated, elapsed, total_cost)
        report_path = save_report_json(report)
        progress.update(task, description="6/6 리포트 완료")
        progress.remove_task(task)

    # 터미널 출력
    print_report(report)
    console.print(f"[dim]리포트 파일: {report_path}[/dim]\n")

    return report
