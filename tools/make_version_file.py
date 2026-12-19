"""PyInstaller --version-file용 파일을 만든다: exe 속성 → 자세히 탭에 버전이 보이게.

사용: python tools/make_version_file.py version_info.txt
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from receipt_renamer import APP_NAME, VERSION, version_text  # noqa: E402

nums = [int(x) for x in VERSION.split(".")][:4]
nums += [0] * (4 - len(nums))
t = tuple(nums)
text = f"""VSVersionInfo(
  ffi=FixedFileInfo(filevers={t}, prodvers={t}, mask=0x3f, flags=0x0, OS=0x40004,
                    fileType=0x1, subtype=0x0, date=(0, 0)),
  kids=[
    StringFileInfo([StringTable('041204B0', [
      StringStruct('FileDescription', {APP_NAME!r}),
      StringStruct('FileVersion', {VERSION!r}),
      StringStruct('InternalName', 'ReceiptRenamer'),
      StringStruct('OriginalFilename', 'ReceiptRenamer-v{VERSION}.exe'),
      StringStruct('ProductName', {APP_NAME!r}),
      StringStruct('ProductVersion', {version_text()[1:]!r})])]),
    VarFileInfo([VarStruct('Translation', [0x0412, 1200])])
  ]
)
"""
Path(sys.argv[1]).write_text(text, encoding="utf-8")
print(text)
