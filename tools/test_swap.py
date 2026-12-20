"""Windows에서 자동 업데이트의 '닫힌 뒤 바꾸기' 과정을 실제로 돌려 본다(CI용).

한글 폴더에 옛 exe(가짜)와 새 버전(마커 파일을 쓰는 .cmd)을 두고, 자식 프로세스가 launch_swap 후 끝나면
옛 파일이 지워지고 새 버전이 실행되는지 본다.
"""
import subprocess
import sys
import tempfile
import time
from pathlib import Path

if len(sys.argv) > 1 and sys.argv[1] == "child":
    old, new = Path(sys.argv[2]), Path(sys.argv[3])
    sys.path.insert(0, sys.argv[4])
    from receipt_renamer import updater
    sys.executable = str(old)
    updater.launch_swap(new)
    time.sleep(2)   # 바꾸기는 이 프로세스가 끝난 뒤여야 한다
    sys.exit(0)

root = Path(tempfile.mkdtemp()) / "문서 My Claude"
root.mkdir(parents=True)
old = root / "ReceiptRenamer-v1.0.0.exe"
old.write_bytes(b"MZ old")
marker = root / "started.txt"
new = root / "ReceiptRenamer-v9.9.9.cmd"
new.write_bytes(f'@chcp 65001 >nul\r\n@echo ok> "{marker}"\r\n'.encode("utf-8"))
repo = str(Path(__file__).resolve().parent.parent)
# start로 띄워 부모(cmd)가 바로 끝나게: 실제 exe처럼 '부모+자식'이 모두 끝나는 상황
subprocess.run(["cmd", "/c", "start", "", "/b", sys.executable, __file__, "child", str(old), str(new), repo], check=True)
for _ in range(40):
    time.sleep(1)
    if marker.exists() and not old.exists():
        break
print("old deleted:", not old.exists(), "| new started:", marker.exists())
if old.exists() or not marker.exists():
    sys.exit("자동 업데이트 바꾸기 시험 실패")
print("자동 업데이트 바꾸기 시험 통과")
