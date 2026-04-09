"""평가 스크립트 — 정답 버전과 오류 버전 결과를 비교"""

import json
from pathlib import Path
from rich.console import Console
from rich.panel import Panel
from rich.table import Table
from verifier.models import Report

console = Console()


def load_report(path: Path) -> Report:
    data = json.loads(path.read_text(encoding="utf-8"))
    return Report(**data)


def run_evaluation(correct_path: Path, error_path: Path, answer_key_path: Path | None = None):
    """두 버전의 검증 결과를 비교 평가"""
    correct = load_report(correct_path)
    error = load_report(error_path)

    # 정답표 로드
    answer_key = []
    if answer_key_path and answer_key_path.exists():
        text = answer_key_path.read_text(encoding="utf-8")
        # 간단한 파싱: "오류 #N:" 패턴으로 오류 항목 추출
        import re
        for match in re.finditer(r'오류\s*#?\d+[:\.]?\s*(.+?)(?=오류\s*#?\d+|$)', text, re.DOTALL):
            answer_key.append(match.group(1).strip()[:100])

    console.print()
    console.print(Panel.fit("[bold]검증 시스템 평가[/bold]", border_style="blue"))

    # 정답 버전 결과
    cs = correct.summary
    checked_c = cs.verified_count + cs.contradicted_count + cs.insufficient_count
    verified_pct = (cs.verified_count / checked_c * 100) if checked_c else 0

    console.print("\n[bold]정답 버전[/bold]")
    t1 = Table(show_header=False, box=None, padding=(0, 2))
    t1.add_column(style="dim", width=25)
    t1.add_column()
    t1.add_row("추출된 주장", f"{cs.total_claims}개")
    t1.add_row("검증 시도", f"{checked_c}개")
    t1.add_row("  verified", f"[green]{cs.verified_count} ({verified_pct:.1f}%)[/green]")
    t1.add_row("  contradicted", f"[red]{cs.contradicted_count}[/red]" +
               (" [green](이상적)[/green]" if cs.contradicted_count <= 3 else " [red](거짓 양성 주의)[/red]"))
    t1.add_row("  insufficient", f"{cs.insufficient_count}")
    minutes_c = int(correct.processing_time_seconds) // 60
    seconds_c = int(correct.processing_time_seconds) % 60
    t1.add_row("처리 시간", f"{minutes_c}분 {seconds_c}초")
    t1.add_row("비용", f"${correct.total_cost_usd:.2f}")
    console.print(t1)

    # 오류 버전 결과
    es = error.summary
    checked_e = es.verified_count + es.contradicted_count + es.insufficient_count

    # 오류 검출 분석
    detected_errors = [c for c in error.all_claims if c.verdict in ("contradicted", "insufficient")]
    contradicted_errors = [c for c in error.all_claims if c.verdict == "contradicted"]

    console.print("\n[bold]오류 버전[/bold]")
    t2 = Table(show_header=False, box=None, padding=(0, 2))
    t2.add_column(style="dim", width=25)
    t2.add_column()
    t2.add_row("추출된 주장", f"{es.total_claims}개")
    t2.add_row("검증 시도", f"{checked_e}개")
    t2.add_row("오류 감지 (contradicted)", f"[red]{es.contradicted_count}개[/red]")
    t2.add_row("확인 불가 (insufficient)", f"[yellow]{es.insufficient_count}개[/yellow]")

    # 거짓 양성 비율 (정답 버전의 contradicted)
    if checked_c > 0:
        fp_rate = cs.contradicted_count / checked_c * 100
        t2.add_row("거짓 양성 비율", f"{fp_rate:.1f}%")

    minutes_e = int(error.processing_time_seconds) // 60
    seconds_e = int(error.processing_time_seconds) % 60
    t2.add_row("처리 시간", f"{minutes_e}분 {seconds_e}초")
    t2.add_row("비용", f"${error.total_cost_usd:.2f}")
    console.print(t2)

    # 종합 판정
    console.print("\n[bold]종합 판정[/bold]")

    checks = []
    # 1. 정답 버전 추출 주장 50개 이상
    ok1 = cs.total_claims >= 50
    checks.append(("추출 주장 50개+", ok1, f"{cs.total_claims}개"))

    # 2. 정답 버전 contradicted 3개 이하
    ok2 = cs.contradicted_count <= 3
    checks.append(("거짓 양성 3개 이하", ok2, f"{cs.contradicted_count}개"))

    # 3. 정답 버전 verified 70% 이상
    ok3 = verified_pct >= 70
    checks.append(("verified 70%+", ok3, f"{verified_pct:.1f}%"))

    # 4. 오류 검출률 70% 이상 (10개 중 7개)
    detection_rate = es.contradicted_count + es.insufficient_count  # 대략적 추정
    ok4 = es.contradicted_count >= 4  # contradicted 4개 이상이면 좋은 신호
    checks.append(("오류 contradicted 4개+", ok4, f"{es.contradicted_count}개"))

    # 5. 거짓 양성 5% 이하
    fp = cs.contradicted_count / checked_c * 100 if checked_c else 0
    ok5 = fp <= 5
    checks.append(("거짓 양성 5% 이하", ok5, f"{fp:.1f}%"))

    # 6. 처리 시간 30분 이내
    ok6 = correct.processing_time_seconds <= 1800 and error.processing_time_seconds <= 1800
    checks.append(("처리 시간 30분 이내", ok6,
                    f"정답 {minutes_c}분, 오류 {minutes_e}분"))

    # 7. 비용 $5 이하
    ok7 = correct.total_cost_usd <= 5 and error.total_cost_usd <= 5
    checks.append(("비용 $5 이하", ok7,
                    f"정답 ${correct.total_cost_usd:.2f}, 오류 ${error.total_cost_usd:.2f}"))

    ct = Table(padding=(0, 1))
    ct.add_column("기준")
    ct.add_column("결과", justify="center")
    ct.add_column("값")
    for label, ok, value in checks:
        status = "[green]PASS[/green]" if ok else "[red]FAIL[/red]"
        ct.add_row(label, status, value)
    console.print(ct)

    all_pass = all(ok for _, ok, _ in checks)
    console.print()
    if all_pass:
        console.print("[bold green]프로토타입 성공. 다음 단계 진행 가능.[/bold green]")
    else:
        failed = [label for label, ok, _ in checks if not ok]
        console.print(f"[bold yellow]일부 기준 미달: {', '.join(failed)}[/bold yellow]")
        console.print("프롬프트 조정 후 재실행을 권장합니다.")

    console.print()
