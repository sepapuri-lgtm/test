"""설정과 사용자 매핑표(%APPDATA%\\receipt_renamer)."""
from __future__ import annotations

import csv
import io
import json
import os
import re
from dataclasses import dataclass
from pathlib import Path

DEFAULT_TEMPLATE = "{결제일}_{사용자}_{금액원화}_{가맹점}"
AI_ENABLED = False  # AI(Claude) 추출 방식을 쓰지 않음: True로 바꾸면 다시 켜진다
NO_CARD_USER = "김미미"  # 카드번호를 못 읽은 영수증의 사용자
OLD_DEFAULT_TEMPLATES = ("{결제일}_{사용자}_{금액}원_{가맹점}",)

DEFAULT_SETTINGS = {
    "template": DEFAULT_TEMPLATE,
    "engine": "offline",          # ai / offline
    "output_mode": "copy",        # copy / inplace
    "output_dir": "",             # 비어 있으면 영수증 폴더
    "keep_dates": False,          # 사본 파일 날짜를 원본과 같게
    "ai_consent": False,          # 외부 전송 동의
    "api_key": "",
    "split_pdf": True,            # 여러 페이지 PDF를 페이지별로 나누기
    "review_only": False,
    "magnifier_zoom": 2.5,
    "model": "claude-opus-5-5",
}


def app_dir() -> Path:
    base = os.environ.get("APPDATA")
    if base:
        d = Path(base) / "receipt_renamer"
    else:
        d = Path.home() / ".receipt_renamer"
    d.mkdir(parents=True, exist_ok=True)
    return d


def settings_path() -> Path:
    return app_dir() / "settings.json"


def users_path() -> Path:
    return app_dir() / "users.csv"


def load_settings() -> dict:
    s = dict(DEFAULT_SETTINGS)
    try:
        s.update(json.loads(settings_path().read_text(encoding="utf-8")))
    except (OSError, ValueError):
        pass
    if s.get("template") in OLD_DEFAULT_TEMPLATES:
        s["template"] = DEFAULT_TEMPLATE
    return s


def save_settings(s: dict) -> None:
    settings_path().write_text(json.dumps(s, ensure_ascii=False, indent=2), encoding="utf-8")


# 가맹점 사전: 사업자등록번호(숫자 10자리) → 가맹점 이름. 상호 줄을 OCR이 깨뜨려도 번호로 이름을 찾는다.
# 기본 항목 + 사용자가 가맹점을 직접 고치면 settings.json의 biz_map에 저장된다
BIZ_BUILTIN = {"4588103511": "쿠우쿠우 일산호수점", "1281231857": "다슬기이야기"}


def load_biz_map() -> dict:
    m = dict(BIZ_BUILTIN)
    biz = load_settings().get("biz_map")
    if isinstance(biz, dict):
        m.update({str(k): str(v) for k, v in biz.items() if v})
    return m


def save_biz_name(biz_no: str, name: str) -> None:
    s = load_settings()
    biz = s.get("biz_map") if isinstance(s.get("biz_map"), dict) else {}
    biz[biz_no] = name
    s["biz_map"] = biz
    save_settings(s)


# 사업자번호 → 업종(숙박·음식점). 상호에 업종이 드러나지 않는 가게(다슬기이야기)도 부가세를 빼도록.
# 사용자가 업종을 직접 고치면 settings.json의 biz_cat에 저장된다
BIZ_CAT_BUILTIN = {"4588103511": "음식점", "1281231857": "음식점"}


def load_biz_cat() -> dict:
    m = dict(BIZ_CAT_BUILTIN)
    cat = load_settings().get("biz_cat")
    if isinstance(cat, dict):
        m.update({str(k): str(v) for k, v in cat.items() if v})
    return m


def save_biz_category(biz_no: str, category: str) -> None:
    s = load_settings()
    cat = s.get("biz_cat") if isinstance(s.get("biz_cat"), dict) else {}
    cat[biz_no] = category
    s["biz_cat"] = cat
    save_settings(s)


def get_api_key(settings: dict) -> str:
    return (settings.get("api_key") or os.environ.get("ANTHROPIC_API_KEY") or "").strip()


# ---------------------------------------------------------------- 매핑표

@dataclass
class MappingEntry:
    pattern: str      # '2580', '845*' (끝 4자리) 또는 '4289' (앞 4자리)
    name: str
    kind: str         # 'last' / 'first'


_SPLIT = re.compile(r"\s*[,\t，、;]\s*|\s+")


def parse_mapping_line(line: str):
    """한 줄을 (카드번호, 이름)으로. 알아볼 수 없으면 None."""
    line = line.strip().lstrip("﻿")
    if not line or line.startswith("#"):
        return None
    parts = [p for p in _SPLIT.split(line, maxsplit=1) if p]
    if len(parts) != 2:
        raise ValueError(line)
    card, name = parts[0].strip(), parts[1].strip().strip(",")
    if card in ("카드번호", "card") and name in ("이름", "name"):
        return None
    card = card.replace("-", "").replace(" ", "")
    if re.fullmatch(r"\d{4}\*{4,12}", card):
        return MappingEntry(card[:4], name, "first")
    if re.fullmatch(r"[\d*]{4}", card):
        return MappingEntry(card, name, "last")
    if re.fullmatch(r"[\d*]{5,19}", card):
        return MappingEntry(card[-4:], name, "last")
    raise ValueError(line)


def parse_mapping_text(text: str) -> tuple[list[MappingEntry], list[str]]:
    entries, bad = [], []
    for line in text.splitlines():
        try:
            e = parse_mapping_line(line)
        except ValueError:
            bad.append(line.strip())
            continue
        if e:
            entries.append(e)
    return entries, bad


def mapping_to_text(entries: list[MappingEntry]) -> str:
    out = io.StringIO()
    w = csv.writer(out, lineterminator="\n")
    for e in entries:
        w.writerow([e.pattern + ("****" if e.kind == "first" else ""), e.name])
    return out.getvalue()


def load_mapping() -> list[MappingEntry]:
    p = users_path()
    if not p.exists():
        return []
    for enc in ("utf-8-sig", "cp949"):
        try:
            text = p.read_text(encoding=enc)
            break
        except UnicodeDecodeError:
            continue
    else:
        return []
    entries, _ = parse_mapping_text(text)
    return entries


def save_mapping(entries: list[MappingEntry]) -> None:
    users_path().write_text(mapping_to_text(entries), encoding="utf-8-sig")


def upsert_mapping(entries: list[MappingEntry], last4: str, name: str) -> list[MappingEntry]:
    out = [e for e in entries if not (e.kind == "last" and e.pattern == last4)]
    out.append(MappingEntry(last4, name, "last"))
    return out
