"""CLI 진입점"""

import logging
from pathlib import Path
import typer
from rich.console import Console
from verifier.config import LOG_DIR, LOG_LEVEL, DATABASE_PATH
from verifier.database import init_db

app = typer.Typer(help="AI 책 검증 시스템 — 환각 자동 검출")
console = Console()


def setup_logging():
    LOG_DIR.mkdir(parents=True, exist_ok=True)
    from datetime import datetime
    log_file = LOG_DIR / f"{datetime.now().strftime('%Y-%m-%d')}.log"

    logging.basicConfig(
        level=getattr(logging, LOG_LEVEL),
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
        handlers=[
            logging.FileHandler(log_file, encoding="utf-8"),
            logging.StreamHandler(),
        ],
    )


@app.command()
def verify(
    filepath: Path = typer.Argument(..., help="검증할 마크다운 파일 경로"),
    title: str = typer.Option("", "--title", "-t", help="책 제목 (미지정 시 파일명 사용)"),
    notes: str = typer.Option("", "--notes", "-n", help="메모 (예: '정답 버전', '오류 삽입 버전')"),
):
    """마크다운 파일의 사실 주장을 검증합니다."""
    setup_logging()

    if not filepath.exists():
        console.print(f"[red]파일을 찾을 수 없습니다: {filepath}[/red]")
        raise typer.Exit(1)

    from verifier.pipeline import run_pipeline
    run_pipeline(filepath, title, notes)


@app.command()
def init():
    """데이터베이스를 초기화합니다."""
    setup_logging()
    DATABASE_PATH.parent.mkdir(parents=True, exist_ok=True)
    init_db()
    console.print(f"[green]DB 초기화 완료: {DATABASE_PATH}[/green]")


@app.command()
def evaluate(
    correct_report: Path = typer.Argument(..., help="정답 버전 리포트 JSON"),
    error_report: Path = typer.Argument(..., help="오류 버전 리포트 JSON"),
    answer_key: Path = typer.Option(None, "--answer-key", "-a", help="정답표 파일"),
):
    """두 버전의 검증 결과를 비교 평가합니다."""
    setup_logging()
    from verifier.evaluate import run_evaluation
    run_evaluation(correct_report, error_report, answer_key)


if __name__ == "__main__":
    app()
