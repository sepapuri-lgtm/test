"""카드 영수증 파일명 자동 변환기 (Receipt Renamer)."""

VERSION = "1.3.3"
APP_NAME = "영수증 파일명 변환기"

# 빌드 정보(커밋·날짜). GitHub Actions가 exe를 만들 때 _build.py를 써 넣는다. 직접 실행하면 비어 있다
try:
    from ._build import BUILD
except ImportError:
    BUILD = ""


def version_text() -> str:
    """'v1.1.0 (빌드 31cfaca · 2026-12-19)' 또는 'v1.1.0'."""
    return f"v{VERSION}" + (f" (빌드 {BUILD})" if BUILD else "")
