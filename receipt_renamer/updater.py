"""새 버전 확인·자동 업데이트 (Windows exe 전용).

GitHub 릴리스(app-latest)의 'ReceiptRenamer-v버전.exe' 이름으로 최신 버전을 알아내고,
더 새로우면 같은 폴더에 내려받은 뒤 지금 프로그램이 닫히면 옛 파일을 지우고 새 파일을 실행한다.
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import tempfile
import urllib.request
from pathlib import Path
from typing import Callable, Optional

from . import VERSION

REPO = "sepapuri-lgtm/test"
RELEASE_API = f"https://api.github.com/repos/{REPO}/releases/tags/app-latest"
ASSET_RE = re.compile(r"^ReceiptRenamer-v(\d+(?:\.\d+){1,3})\.exe$")
UA = "ReceiptRenamer-updater"


def _ver(s: str) -> tuple[int, ...]:
    return tuple(int(x) for x in s.split("."))


def is_newer(remote: str, local: str = VERSION) -> bool:
    try:
        return _ver(remote) > _ver(local)
    except ValueError:
        return False


def can_self_update() -> bool:
    """PyInstaller로 만든 Windows exe에서만 스스로 바꿀 수 있다."""
    return sys.platform == "win32" and bool(getattr(sys, "frozen", False))


def check(timeout: float = 8.0) -> Optional[dict]:
    """새 버전이 있으면 {'version', 'url', 'name', 'size', 'notes'}, 없으면 None. 실패는 예외."""
    req = urllib.request.Request(RELEASE_API, headers={"User-Agent": UA, "Accept": "application/vnd.github+json"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        rel = json.load(r)
    best = None
    for a in rel.get("assets", []):
        m = ASSET_RE.match(a.get("name", ""))
        if m and (best is None or _ver(m.group(1)) > _ver(best["version"])):
            best = {"version": m.group(1), "url": a["browser_download_url"], "name": a["name"],
                    "size": int(a.get("size") or 0), "notes": (rel.get("body") or "").split("\n")[0].split(" · 커밋")[0]}
    if best and is_newer(best["version"]):
        return best
    return None


def download(info: dict, dest_dir: Path, progress: Callable[[int, int], None] = lambda done, total: None) -> Path:
    """새 exe를 dest_dir에 '.download'로 받은 뒤 크기를 확인하고 이름을 바꾼다."""
    dest = dest_dir / info["name"]
    part = dest.with_name(dest.name + ".download")
    req = urllib.request.Request(info["url"], headers={"User-Agent": UA})
    with urllib.request.urlopen(req, timeout=30) as r, open(part, "wb") as f:
        total = int(r.headers.get("Content-Length") or info.get("size") or 0)
        done = 0
        while True:
            chunk = r.read(1 << 16)
            if not chunk:
                break
            f.write(chunk)
            done += len(chunk)
            progress(done, total)
    size = part.stat().st_size
    if (info.get("size") and size != info["size"]) or size < 1_000_000:
        part.unlink(missing_ok=True)
        raise RuntimeError("내려받은 파일이 완전하지 않습니다. 잠시 뒤 다시 시도하세요.")
    with open(part, "rb") as f:
        if f.read(2) != b"MZ":
            part.unlink(missing_ok=True)
            raise RuntimeError("내려받은 파일이 실행 파일이 아닙니다.")
    if dest.exists() and dest.resolve() != Path(sys.executable).resolve():
        dest.unlink()
    os.replace(part, dest)
    return dest


def launch_swap(new_exe: Path) -> None:
    """지금 프로그램이 끝나기를 기다렸다가 옛 exe를 지우고 새 exe를 실행하는 배치 파일을 띄운다.

    onefile exe는 부모(시작 프로그램)와 자식(파이썬) 두 프로세스로 돌기 때문에 둘 다 끝나기를 기다린다.
    """
    old = Path(sys.executable).resolve()
    pids = [os.getpid()]
    try:
        pids.append(os.getppid())
    except (AttributeError, OSError):
        pass
    bat = Path(tempfile.gettempdir()) / f"receipt_renamer_update_{pids[0]}.cmd"
    lines = ["@echo off", "set n=0", ":wait", "set /a n+=1", "if %n% gtr 60 goto swap"]
    for pid in pids:
        lines.append(f'tasklist /FI "PID eq {pid}" 2>nul | find " {pid} " >nul && (timeout /t 1 /nobreak >nul & goto wait)')
    lines += [":swap", "timeout /t 1 /nobreak >nul"]
    if old != new_exe.resolve():
        # 옛 파일은 잠시 잠겨 있을 수 있어 몇 번 다시 지운다. 끝내 못 지우면 그대로 둔다
        lines += ["set k=0", ":del", f'del /f /q "{old}" >nul 2>&1',
                  f'if exist "{old}" (set /a k+=1 & if %k% lss 10 (timeout /t 1 /nobreak >nul & goto del))']
    lines += [f'start "" "{new_exe}"', '(goto) 2>nul & del "%~f0"']
    body = "\r\n".join(lines) + "\r\n"
    try:
        data = body.encode("oem")  # 한국어 Windows 명령 창의 글자 표(cp949): '문서' 같은 경로도 그대로
    except (LookupError, UnicodeEncodeError):
        data = ("@chcp 65001 >nul\r\n" + body).encode("utf-8")
    bat.write_bytes(data)
    subprocess.Popen(["cmd", "/c", str(bat)], creationflags=0x08000000, close_fds=True)  # CREATE_NO_WINDOW


def target_dir() -> Path:
    """새 exe를 둘 폴더: 지금 exe가 있는 폴더, 쓸 수 없으면 내려받기 폴더."""
    here = Path(sys.executable).resolve().parent
    try:
        probe = here / ".rr_write_test"
        probe.write_bytes(b"")
        probe.unlink()
        return here
    except OSError:
        d = Path.home() / "Downloads"
        d.mkdir(exist_ok=True)
        return d
