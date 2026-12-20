"""추출 결과 검증·정리: 가맹점 표기, 사용자 판정(매핑표), 부가세 제외 금액."""
from __future__ import annotations

import datetime as _dt
import re
import unicodedata
from typing import Optional

from .config import NO_CARD_USER, MappingEntry
from .models import ReceiptData, ReceiptItem
from .romanize import to_korean
from .rules import ZERO_DECIMAL, is_person_name

# ------------------------------------------------------------------ 가맹점

_CORP = re.compile(
    r"\(\s*주\s*\)|㈜|\(\s*유\s*\)|\(\s*사\s*\)|주식\s*회사|유한\s*회사|유한책임회사|사단법인|재단법인|"
    r",?\s*\b(inc|llc|l\.l\.c|pbc|ltd|limited|corp|corporation|co\.,?\s*ltd|co|gmbh|plc|s\.a|pte)\b\.?",
    re.I)

_MERCHANT_UNIFY = [
    (re.compile(r"^개인\s+택시"), "개인택시"),
    (re.compile(r"^개인택시\s*\[?\d{6,12}\]?$"), "개인택시"),
    # OCR이 '개인택시'를 'ㄱH인택Al', '7H인택시', '개인댁AI'처럼 읽은 경우 (법인택시는 제외)
    (re.compile(r"^(?:개|게|캐|ㄱ\s*H|ㄱ\s*ㅐ|7\s*H|7\s*ㅐ|기\s*H|J\s*H)\s*인\s*(?:택|댁|텍|태|탁)\s*"
                r"(?:시|사|지|AI|Al|A1|A\||ㅅ\s*[Il1|]|人\s*[Il1|]?)?$", re.I), "개인택시"),
    (re.compile(r"^(카카오\s*T|카카오\s*모빌리티|kakao\s*t|카카오T블루|카카오\s*T\s*블루)$", re.I), "카카오택시"),
]


def clean_merchant(name: str) -> str:
    if not name:
        return ""
    s = name.strip()
    s = _CORP.sub(" ", s)
    s = re.sub(r"\s+", " ", s).strip(" ,.-_·:：")
    for pat, rep in _MERCHANT_UNIFY:
        if pat.search(s):
            s = rep
            break
    else:
        # OCR이 '개'·'시'를 어떤 글자로 깨뜨려도(ㅋH인택Al, ᄀH인택Äl …) 짧은 값에 '인택'이 있으면 개인택시
        c = re.sub(r"\s+", "", unicodedata.normalize("NFKC", s))
        if len(c) <= 8 and re.search(r"인(?:택|댁|텍|태|탁)(?!배)", c) and not re.match(r"법|회사|주식", c) \
                and "운수" not in c:
            s = "개인택시"
    # 가맹점번호 같은 숫자만 남으면 버림
    if re.fullmatch(r"[\d\-\s]+", s):
        return ""
    return s


_BIZ_NO = re.compile(r"(?<![\w-])(\d{3})\s?-\s?(\d{2})\s?-\s?(\d{5})(?!\d)")
_BIZ_NO_PLAIN = re.compile(r"사\s*업\s*자[^\d\n]{0,12}(\d{10})(?!\d)")


def biz_nos_of(text: str) -> list[str]:
    """글에서 읽은 사업자등록번호(숫자 10자리), 많이 나온 순(여러 번 판독한 글이면 맞게 읽힌 번호가 앞)."""
    cnt: dict[str, int] = {}
    for m in _BIZ_NO.finditer(text or ""):
        n = "".join(m.groups())
        cnt[n] = cnt.get(n, 0) + 1
    for m in _BIZ_NO_PLAIN.finditer(text or ""):
        cnt[m.group(1)] = cnt.get(m.group(1), 0) + 1
    return [n for n, _ in sorted(cnt.items(), key=lambda kv: -kv[1])]


def biz_lookup(nos: list[str], biz_map: dict) -> str:
    for n in nos:
        if n in biz_map:
            return biz_map[n]
    # OCR이 한 자리 틀리게 읽은 번호(450-81-03511): 사전의 한 곳과만 한 자리 다르면 그 가게
    near = {v for n in nos for k, v in biz_map.items() if len(k) == len(n) and sum(a != b for a, b in zip(k, n)) == 1}
    return near.pop() if len(near) == 1 else ""


# ------------------------------------------------------------------ 사용자

def _match_last4(pattern: str, last4: str) -> Optional[bool]:
    """정확히 일치 True, *때문에 일치 False(근사), 불일치 None."""
    if len(pattern) != 4 or len(last4) != 4:
        return None
    exact = True
    for a, b in zip(pattern, last4):
        if a == b and a != "*":
            continue
        if a == "*" or b == "*":
            exact = False
            continue
        return None
    return exact


def lookup_user(mapping: list[MappingEntry], last4: str, first4: str = "", ocr_fuzzy: bool = False):
    """(이름, 신뢰도). 후보가 둘 이상이면 틀린 이름을 넣지 않도록 비운다."""
    if last4:
        exact = [e for e in mapping if e.kind == "last" and _match_last4(e.pattern, last4) is True]
        names = {e.name for e in exact}
        if len(names) == 1:
            return names.pop(), 1.0
        if len(names) > 1:
            return "", 0.0
        loose = [e for e in mapping if e.kind == "last" and _match_last4(e.pattern, last4) is False]
        names = {e.name for e in loose}
        if len(names) == 1:
            return names.pop(), 0.85
        if len(names) > 1:
            return "", 0.0
    if first4:
        cands = {e.name for e in mapping if e.kind == "first" and e.pattern == first4}
        if len(cands) == 1:
            return cands.pop(), 0.7
        if not cands and ocr_fuzzy:
            near = {e.name for e in mapping if e.kind == "first"
                    and sum(a != b for a, b in zip(e.pattern, first4)) == 1}
            if len(near) == 1:
                return near.pop(), 0.5
    return "", 0.0


_NOT_A_NAME = re.compile(r"법인|회사|organization|'s\b|@|주식|inc\b|llc|corp|팀$|부$|본부", re.I)


def resolve_user(item: ReceiptItem, mapping: list[MappingEntry], fuzzy: bool = False) -> None:
    """사용자 판단 우선순위: 사람이 고친 값 > 결재자 이름 > 매핑표(카드번호) > 영수증의 이름 > 카드번호가 없으면 NO_CARD_USER."""
    d = item.data
    if "user" in item.manual:
        d.user_source = "manual"
        d.confidence["user"] = 1.0
        return
    if d.approver_name and is_person_name(d.approver_name):
        d.set("user", d.approver_name, max(d.conf("user"), 0.85))
        d.user_source = "approver"
        return
    name, conf = lookup_user(mapping, d.card_last4, d.card_first4, fuzzy)
    if not name and d.card_last4 and d.card_first4:
        # 끝번호로 못 찾으면 앞 4자리로
        name, conf = lookup_user(mapping, "", d.card_first4, fuzzy)
    if name:
        d.set("user", name, conf)
        d.user_source = "mapping"
        return
    # 영수증에서 읽은 이름: 카드 별칭·회사명·이메일은 버림
    u = (d.user or "").strip()
    if u and (_NOT_A_NAME.search(u) or not re.search(r"[가-힣A-Za-z]", u)):
        u = ""
    if u and re.fullmatch(r"[가-힣]{2,4}", u) and not is_person_name(u):
        u = ""
    if u and not re.search(r"[가-힣]", u):
        # 영문 이름(MINBAE KIM)이 매핑표의 한 사람과 맞으면 한글 이름으로
        ko = to_korean(u, [e.name for e in mapping])
        if ko:
            u = ko
    if not u and not d.card_last4 and not d.card_first4:
        d.set("user", NO_CARD_USER, 1.0)
        d.user_source = "nocard"
        return
    d.set("user", u, min(d.conf("user"), 0.75) if u else 0.0)
    d.user_source = "receipt" if u else ""


# ------------------------------------------------------------------ 검증

def validate(d: ReceiptData, today: Optional[_dt.date] = None) -> None:
    today = today or _dt.date.today()
    if d.date:
        try:
            dt = _dt.datetime.strptime(d.date, "%Y%m%d").date()
            if dt > today + _dt.timedelta(days=1) or dt.year < 2000:
                d.confidence["date"] = min(d.conf("date"), 0.4)
        except ValueError:
            d.set("date", "", 0.0)
    if d.time and not re.fullmatch(r"([01]\d|2[0-3])[0-5]\d", d.time):
        d.set("time", "", 0.0)
    d.currency = (d.currency or "KRW").upper()
    if d.amount is not None:
        if d.currency in ZERO_DECIMAL:
            d.amount = float(round(d.amount))
        else:
            d.amount = round(float(d.amount), 2)
        if d.amount == 0:
            d.confidence["amount"] = min(d.conf("amount"), 0.4)
    d.merchant = clean_merchant(d.merchant)
    if not d.merchant:
        d.confidence["merchant"] = 0.0
    if d.card_last4:
        c = d.card_last4.replace("x", "*").replace("X", "*")
        d.card_last4 = c if re.fullmatch(r"[\d*]{4}", c) and re.search(r"\d", c) else ""
    if d.card_first4 and not re.fullmatch(r"\d{4}", d.card_first4):
        d.card_first4 = ""
    if d.category not in ("숙박", "음식점", "기타"):
        d.category = "기타"


# ------------------------------------------------------------------ 부가세

def net_amount(d: ReceiptData) -> Optional[float]:
    """파일명·요약에 쓰는 금액. 숙박·음식점 원화 영수증은 부가세를 뺀 공급가액."""
    if d.amount is None:
        return None
    if d.currency == "KRW" and d.category in ("숙박", "음식점"):
        a = d.amount
        if d.supply_amount and 0 < abs(d.supply_amount) < abs(a):
            # 영수증의 공급가액이 결제 금액과 맞으면(부가세 ≈ 10%) 그대로
            vat = abs(a) - abs(d.supply_amount)
            if abs(vat - round(abs(a) / 11)) <= 2 or abs(vat - round(abs(d.supply_amount) / 10)) <= 2:
                return abs(d.supply_amount) * (1 if a >= 0 else -1)
        sign = 1 if a >= 0 else -1
        return sign * (abs(a) - round(abs(a) / 11))
    return d.amount


def vat_excluded(d: ReceiptData) -> bool:
    return d.amount is not None and d.currency == "KRW" and d.category in ("숙박", "음식점")
