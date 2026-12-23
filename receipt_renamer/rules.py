"""규칙(정규식) 기반 추출.

텍스트 PDF의 텍스트층, 또는 오프라인 OCR이 읽은 글자에서
결제일·시각·금액·통화·가맹점·카드번호 등을 찾는다.
"""
from __future__ import annotations

import datetime as _dt
import re
from typing import Optional

from .models import ReceiptData

# ------------------------------------------------------------------ 공통

_AMOUNT_ONLY = re.compile(r"^[-₩\\]?\s*\d{1,3}(?:,\d{3})+\s*\S?$|^\d{1,3}\s*원$")
_LABEL_ONLY = re.compile(r"^[가-힣A-Za-z ()]{1,12}$")


def _pair_label_values(lines: list[str]) -> list[str]:
    """'판매금액/부가세/합계'가 몇 줄 이어지고 그다음 같은 수의 금액 줄이 이어지면(OCR이 왼쪽 칸과
    오른쪽 칸을 따로 읽은 경우) 차례로 짝지어 '판매금액 51,819원'처럼 한 줄로 만든다."""
    out, i = [], 0
    while i < len(lines):
        j = i
        while j < len(lines) and _LABEL_ONLY.match(lines[j]) and re.search(r"금\s*액|세|계|가\s*액|합|total|vat|amount", lines[j], re.I):
            j += 1
        k = j - i
        if k >= 2 and j + k <= len(lines) and all(_AMOUNT_ONLY.match(x) for x in lines[j:j + k]):
            out.extend(f"{a} {b}" for a, b in zip(lines[i:j], lines[j:j + k]))
            i = j + k
            continue
        out.append(lines[i])
        i += 1
    return out


def _lines(text: str) -> list[str]:
    out = []
    for ln in text.replace("\r", "\n").split("\n"):
        ln = re.sub(r"[ \t　]+", " ", ln).strip()
        if ln:
            out.append(ln)
    return out


def _compact(s: str) -> str:
    return re.sub(r"\s+", "", s)


# ------------------------------------------------------------------ 날짜

_EN_MONTHS = {
    m: i + 1 for i, m in enumerate(
        ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"])
}

_DATE_PATTERNS = [
    # 2026-10-07, 2026.10.07, 2026/10/07, 2026. 10. 07
    re.compile(r"(?<!\d)(20\d{2})\s*[-./]\s*(\d{1,2})\s*[-./]\s*(\d{1,2})(?!\d)"),
    # 2026년 10월 7일
    re.compile(r"(20\d{2})\s*년\s*(\d{1,2})\s*월\s*(\d{1,2})\s*일"),
    # 26/10/07, 26.10.07 (두 자리 연도)
    re.compile(r"(?<![\d.\-/])(\d{2})\s*[./-]\s*(\d{1,2})\s*[./-]\s*(\d{1,2})(?![\d.\-/])"),
]
_EN_DATE_1 = re.compile(
    r"\b(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\.?\s+(\d{1,2})(?:st|nd|rd|th)?,?\s+(20\d{2})\b",
    re.I)
_EN_DATE_2 = re.compile(
    r"\b(\d{1,2})(?:st|nd|rd|th)?\s+(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\.?,?\s+(20\d{2})\b",
    re.I)
# 20261007 처럼 붙은 날짜 (항목명이 있을 때만)
_DATE_COMPACT = re.compile(r"(?<!\d)(20\d{2})(\d{2})(\d{2})(?!\d)")

_DATE_LABEL_RANK = [
    (re.compile(r"승인\s*(일자|일시|날짜)|승인일"), 0),
    (re.compile(r"(결제|거래|판매|매출)\s*(일자|일시|날짜|일)|paid|payment date|date paid", re.I), 1),
    (re.compile(r"(이용|발행|사용|탑승)\s*(일자|일시|날짜)|일시|일자|날짜|date", re.I), 2),
]


def _valid_date(y: int, m: int, d: int) -> Optional[str]:
    try:
        _dt.date(y, m, d)
    except ValueError:
        return None
    return f"{y:04d}{m:02d}{d:02d}"


def _fix_ocr_month(y: int, m: int, d: int) -> tuple[int, int, int]:
    # OCR이 1을 6으로 읽는 경우(16월 → 10월) 보정
    if m > 12 and 10 <= m <= 19:
        m = 10 + (m % 10) if m % 10 <= 2 else 10
    return y, m, d


def find_dates(lines: list[str], today: Optional[_dt.date] = None) -> list[tuple[int, str, int]]:
    """(우선순위, YYYYMMDD, 줄번호) 목록."""
    today = today or _dt.date.today()
    found = []
    for i, ln in enumerate(lines):
        rank = 3
        for pat, r in _DATE_LABEL_RANK:
            if pat.search(ln):
                rank = r
                break
        cands = []
        for p in _DATE_PATTERNS:
            for m in p.finditer(ln):
                y, mo, d = (int(g) for g in m.groups())
                if y < 100:
                    y += 2000
                y, mo, d = _fix_ocr_month(y, mo, d)
                v = _valid_date(y, mo, d)
                if v:
                    cands.append(v)
        for m in _EN_DATE_1.finditer(ln):
            v = _valid_date(int(m.group(3)), _EN_MONTHS[m.group(1)[:3].lower()], int(m.group(2)))
            if v:
                cands.append(v)
        for m in _EN_DATE_2.finditer(ln):
            v = _valid_date(int(m.group(3)), _EN_MONTHS[m.group(2)[:3].lower()], int(m.group(1)))
            if v:
                cands.append(v)
        if not cands and rank < 3:
            for m in _DATE_COMPACT.finditer(ln):
                v = _valid_date(*(int(g) for g in m.groups()))
                if v:
                    cands.append(v)
        for v in cands:
            y = int(v[:4])
            # 미래 연도·2000년 이전은 버림 (OCR 오독)
            if y < 2000 or y > today.year + 1:
                continue
            found.append((rank, v, i))
    return found


def best_date(lines, today=None):
    found = find_dates(lines, today)
    if not found:
        return "", 0.0, None
    found.sort(key=lambda t: (t[0], t[2]))
    rank, v, idx = found[0]
    conf = {0: 0.95, 1: 0.92, 2: 0.85, 3: 0.75}[rank]
    today = today or _dt.date.today()
    if _dt.datetime.strptime(v, "%Y%m%d").date() > today + _dt.timedelta(days=1):
        conf = min(conf, 0.5)
    return v, conf, idx


# ------------------------------------------------------------------ 시각

_TIME = re.compile(
    r"(오전|오후|AM|PM|am|pm)?\s*(?<!\d)([01]?\d|2[0-3])\s*[:시]\s*([0-5]\d)(?:\s*[:분]\s*([0-5]\d))?\s*(초)?\s*(AM|PM|am|pm|a\.m\.|p\.m\.)?")
_TIME_LABEL = re.compile(r"승인|결제|판매|거래|매출|일시|paid", re.I)


def best_time(lines, date_line=None):
    cands = []
    for i, ln in enumerate(lines):
        for m in _TIME.finditer(ln):
            ap = (m.group(1) or m.group(6) or "").lower().replace(".", "")
            h, mi = int(m.group(2)), int(m.group(3))
            if ap in ("오후", "pm") and h < 12:
                h += 12
            if ap in ("오전", "am") and h == 12:
                h = 0
            if h > 23:
                continue
            score = 2
            if _TIME_LABEL.search(ln):
                score = 0
            elif date_line is not None and abs(i - date_line) <= 1:
                score = 1
            cands.append((score, i, f"{h:02d}{mi:02d}"))
    if not cands:
        return "", 0.0
    cands.sort()
    score, _, v = cands[0]
    return v, {0: 0.92, 1: 0.85, 2: 0.7}[score]


# ------------------------------------------------------------------ 금액

CURRENCY_SYMBOLS = {"₩": "KRW", "$": "USD", "€": "EUR", "£": "GBP", "¥": "JPY", "￥": "JPY"}
CURRENCY_CODES = ("KRW", "USD", "EUR", "JPY", "GBP", "CNY", "CHF", "CAD", "AUD", "HKD",
                  "SGD", "TWD", "THB", "VND", "PHP", "NZD", "SEK", "NOK", "DKK", "INR", "MYR", "IDR")
ZERO_DECIMAL = {"KRW", "JPY", "VND", "TWD", "IDR"}

# 원화: 세 자리 쉼표 모양만 (OCR이 '원'을 숫자로 읽는 오류 방지)
_KRW_NUM = r"-?\d{1,3}(?:\s?,\s?\d{3})+|-?\d{1,3}"
_KRW_AMOUNT = re.compile(
    r"(?<![\d,.])(-?\s?\d{1,3}(?:\s?,\s?\d{3})+)(?![\d,])\s*(원|워|윈|”|\"|₩)?|(?<![\d,.])(\d{1,3})\s*(원)")
_FOREIGN_AMOUNT = re.compile(
    r"(?P<sym>[$€£¥￥]|US\$|USD|EUR|GBP|JPY|CHF|CAD|AUD|CNY|HKD|SGD)\s?(?P<num>-?\d{1,3}(?:,\d{3})*(?:\.\d{1,2})?|-?\d+(?:\.\d{1,2})?)"
    r"|(?P<num2>-?\d{1,3}(?:,\d{3})*(?:\.\d{2})|-?\d+\.\d{2})\s?(?P<code>USD|EUR|GBP|JPY|CHF|CAD|AUD|CNY|HKD|SGD)\b")

_TOTAL_LABEL = re.compile(
    r"(총\s*)?(합\s*계|결\s*제\s*금\s*액|승\s*인\s*금\s*액|결제\s*합계|총\s*액|총\s*결제|받을\s*금액|청구\s*금액|"
    r"요금\s*총[액엑역]|이용\s*금액|결제\s*요금|카드\s*결제|매출\s*금액|거래\s*금액|판매\s*금액|금\s*액|"
    r"total fare|amount paid|grand total|total|amount due|amount charged|charged)", re.I)
_TOTAL_STRONG = re.compile(
    r"합\s*계|결\s*제\s*금\s*액|승\s*인\s*금\s*액|총\s*액|요금\s*총|받을\s*금액|청구\s*금액|total fare|amount paid|grand total|amount charged",
    re.I)
_NOT_TOTAL = re.compile(
    r"공\s*급\s*가|부\s*가\s*세|과\s*세|면\s*세|봉사료|vat|tax|sub\s*total|subtotal|할인|포인트|잔액|거스름|받은\s*금액|"
    r"통행료|물품\s*[가기]액|단가|수량|부가가치세", re.I)
# 택시 미터기: OCR이 '통행료'를 '통행무'처럼 읽기도 하고, '35,800원'의 '원'을 8로 읽어 '35,8008'이 되기도 한다
_FARE_LABEL = re.compile(r"요\s*금\s*[총종]\s*[액엑역]|total\s*fa", re.I)
_TOLL = re.compile(r"통\s*행|toll", re.I)
_METER_SKIP = re.compile(r"통\s*행|toll|할\s*증|surcharge", re.I)
_LOOSE_KRW = re.compile(r"(?<![\d,])(\d{1,3}(?:\s?,\s?\d{3})+)")
_SUPPLY_LABEL = re.compile(r"공\s*급\s*가\s*액?|물품\s*[가기]액|과세\s*물품|공급\s*금액|판\s*매\s*금\s*액|과\s*세\s*금\s*액", re.I)
_VAT_LABEL = re.compile(r"부\s*가\s*세|부가가치세|vat", re.I)


def _to_num(s: str) -> float:
    s = s.replace(" ", "").replace(",", "")
    return float(s)


def krw_amounts(line: str) -> list[float]:
    out = []
    for m in _KRW_AMOUNT.finditer(line):
        if m.group(1):
            num = m.group(1)
            # 1,234 자체는 쉼표가 있어야만. '원'이 없으면 쉼표 필수(이미 패턴으로 보장)
            out.append(_to_num(num))
        elif m.group(3):
            out.append(_to_num(m.group(3)))
    return out


def detect_currency(text: str) -> tuple[str, float]:
    t = text
    if "₩" in t or re.search(r"\d\s*원", t) or "KRW" in t:
        return "KRW", 0.9
    for code in CURRENCY_CODES:
        if re.search(rf"\b{code}\b", t):
            return code, 0.9
    if "US$" in t or "$" in t:
        return "USD", 0.85
    if "€" in t:
        return "EUR", 0.9
    if "£" in t:
        return "GBP", 0.9
    if "¥" in t or "￥" in t:
        return "JPY", 0.8
    if re.search(r"[가-힣]", t):
        return "KRW", 0.8
    return "KRW", 0.5


def _labelled_amounts(lines, currency):
    """(강한항목명여부, 줄번호, 금액) — 합계 항목명이 붙은 금액."""
    out = []
    for i, ln in enumerate(lines):
        if not _TOTAL_LABEL.search(ln) or _NOT_TOTAL.search(ln):
            continue
        strong = bool(_TOTAL_STRONG.search(ln))
        vals = _amounts_in(ln, currency)
        if not vals and i + 1 < len(lines):
            # 항목명 다음 줄에 금액 (요금총액(Total Fare): ↵ 28,300원)
            nxt = lines[i + 1]
            if not _NOT_TOTAL.search(nxt):
                vals = _amounts_in(nxt, currency)
        for v in vals:
            out.append((strong, i, v))
    return out


def _amounts_in(line, currency):
    if currency == "KRW":
        return krw_amounts(line)
    vals = []
    for m in _FOREIGN_AMOUNT.finditer(line):
        num = m.group("num") or m.group("num2")
        try:
            vals.append(_to_num(num))
        except ValueError:
            pass
    if not vals:
        for m in re.finditer(r"(?<![\d.])(-?\d{1,3}(?:,\d{3})*\.\d{2}|-?\d+\.\d{2})(?![\d])", line):
            vals.append(_to_num(m.group(1)))
    return vals


def _vat_triplet(all_amounts: list[float], with_supply: bool = False):
    """공급가액 a + 부가세 b(≈a의 10%) = 합계 c 인 세 금액이 있으면 합계(가장 큰 것)."""
    s = sorted(set(a for a in all_amounts if a > 0))
    best = None
    for a in s:
        for b in s:
            if b >= a:
                continue
            c = a + b
            if c in s and abs(b - round(a / 10)) <= 1 and (best is None or c > best[0]):
                best = (c, a)
    if with_supply:
        return best
    return best[0] if best else None


def best_amount(lines, currency):
    v, conf, supply = _best_amount(lines, currency)
    if v and currency == "KRW" and not supply:
        # 공급가액 줄을 못 읽었어도 합계의 1/11쯤 되는 금액(부가세)이 있으면 공급가 = 합계 - 부가세
        # (133,000 - 12,090 = 120,910: 133,000÷11 반올림 12,091로 계산하면 1원 틀린다)
        cands = {x for ln in lines for x in krw_amounts(ln) if 0 < x < v and abs(x - v / 11) <= 2}
        if len(cands) == 1:
            supply = v - cands.pop()
    # 합계에 붙은 부가세는 합계의 1/11이지 1/10이 아니다: 부가세 줄 금액이 고른 금액의 10%이면 고른 금액은 공급가
    if v and currency == "KRW":
        # 합계 줄이 깨져 공급가를 골랐으면(부가세 줄에 그 10%가 있음) 합계 = 공급가 + 부가세
        vats = [x for ln in lines if _VAT_LABEL.search(ln) for x in krw_amounts(ln)]
        b = next((x for x in vats if 100 <= x < v and abs(v - 10 * x) <= 10), None)
        if b is None and (conf < 0.8 or v == supply) and any(_VAT_LABEL.search(ln) for ln in lines):
            # 항목명과 금액이 따로 읽혀 부가세 줄을 모를 때: 고른 금액 바로 다음 금액 줄이 그 10%이면 부가세
            for i, ln in enumerate(lines[:-1]):
                if v in krw_amounts(ln):
                    nxt = krw_amounts(lines[i + 1])
                    if nxt and 100 <= nxt[0] < v and abs(v - 10 * nxt[0]) <= 10:
                        b = nxt[0]
                        break
        if b is not None:
            return v + b, 0.5, v
    return v, conf, supply


def _best_amount(lines, currency):
    text = "\n".join(lines)
    labelled = _labelled_amounts(lines, currency)
    all_amts = []
    for ln in lines:
        all_amts.extend(_amounts_in(ln, currency))
    supply = None
    for i, ln in enumerate(lines):
        if _SUPPLY_LABEL.search(ln):
            v = _amounts_in(ln, currency)
            if not v and i + 1 < len(lines):
                v = _amounts_in(lines[i + 1], currency)
            if v:
                supply = v[0]
                break

    # 카카오T: 운행 요금 결제 + 부가서비스 요금 결제 합산
    if "부가서비스" in text and currency == "KRW":
        idx = next(i for i, ln in enumerate(lines) if "부가서비스" in ln)
        before = [v for ln in lines[:idx] if "결제" in ln or "금액" in ln for v in krw_amounts(ln)]
        after = []
        for j in range(idx, min(idx + 6, len(lines))):
            after = krw_amounts(lines[j])
            if after:
                break
        if before and after:
            return before[-1] + after[0], 0.85, supply

    # 택시 미터기: 요금총액 줄(같은 줄 뒤나 바로 아래 줄)의 금액. 통행료·할증 줄은 건너뛰고,
    # 통행료로 읽힌 금액은 후보에서 뺀다. 요금총액을 못 읽으면 통행료 대신 비워 둔다
    if currency == "KRW" and any(_FARE_LABEL.search(ln) for ln in lines):
        tolls = {_to_num(m.group(1)) for ln in lines if _TOLL.search(ln) for m in _LOOSE_KRW.finditer(ln)}
        for i, ln in enumerate(lines):
            m = _FARE_LABEL.search(ln)
            if not m:
                continue
            nxt = lines[i + 1] if i + 1 < len(lines) else ""
            for cand in (ln[m.end():], "" if _METER_SKIP.search(nxt) else nxt):
                vals = [v for v in (_to_num(x.group(1)) for x in _LOOSE_KRW.finditer(cand)) if v >= 1000 and v not in tolls]
                if vals:
                    return vals[0], 0.9, supply
        won = [v for ln in lines if not _METER_SKIP.search(ln) and not _NOT_TOTAL.search(ln)
               for v in krw_amounts(ln) if v >= 1000 and v not in tolls]
        if won:
            return max(won), 0.6, supply
        return None, 0.0, supply

    if labelled:
        strong = [t for t in labelled if t[0]]
        pool = strong or labelled
        # 합계 항목이 여러 개면 가장 큰 값(최종 결제 합계)
        v = max(t[2] for t in pool)
        conf = 0.92 if strong else 0.8
        trip = _vat_triplet(all_amts, True)
        if trip and trip[0] > v + 0.5:
            # 합계로 고른 값이 사실 공급가·부가세였다(항목명과 금액이 다른 줄로 읽힌 경우):
            # 공급가 + 부가세 = 합계가 맞아떨어지는 금액이 더 믿을 만하다
            return trip[0], 0.8, supply or trip[1]
        return v, conf, supply

    trip = _vat_triplet(all_amts, True)
    if trip:
        return trip[0], 0.8, supply or trip[1]
    if all_amts:
        return max(all_amts), 0.55, supply
    return None, 0.0, supply


def is_cancel(text: str) -> bool:
    t = _compact(text)
    return bool(re.search(r"취소전표|승인취소|거래취소|취소영수증|매출취소|결제취소|refund|cancell?ed", t, re.I))


# ------------------------------------------------------------------ 카드번호

_CARD_FULL = re.compile(
    r"(?<![\d*])([\d*]{4})\s*[- ]\s*([\d*\"″'xX#•]{2,4})\s*[- ]\s*([\d*xX#•]{4})\s*[- ]\s*([\d*xX#•]{3,4})(?![\d*])")
_CARD_TAIL = re.compile(
    r"(?:\*{2,}|x{2,}|X{2,}|•{2,}|·{2,})[\s-]*(\d{3}[\d*]|\d{4})(?![\d])")
_CARD_EN = re.compile(r"(?:ending in|ends with|card\s*(?:no\.?|number)?\s*[:#]?\s*[x*•]+)\s*(\d{4})", re.I)
_CARD_BAD = re.compile(r"전표|사업자|가맹점\s*번호|승인\s*번호|전화|tel|fax|대표|주문|거래\s*번호|등록|차량|단말", re.I)
_CARD_LABEL = re.compile(r"카드|card|결제\s*수단|visa|master|amex", re.I)
# 영문 결제 내역: "Visa - 8452", "Mastercard •••• 1234"
_CARD_BRAND = re.compile(
    r"\b(?:visa|master\s*card|master|amex|american\s+express|jcb|union\s*pay|discover|diners)\b"
    r"\s*(?:card)?\s*[-–—:•*·xX\s]*\s*(?:ending\s+in\s*)?(\d{4})(?!\d)", re.I)


def find_card(lines):
    """(끝 4자리, 앞 4자리, 신뢰도)."""
    for strict in (True, False):
        for ln in lines:
            if _CARD_BAD.search(ln):
                continue
            if strict and not _CARD_LABEL.search(ln):
                continue
            m = _CARD_FULL.search(ln)
            if m:
                g1, g4 = m.group(1), m.group(4)
                g4 = re.sub(r"[xX#•]", "*", g4)
                if len(g4) == 3:
                    g4 = g4 + "*"
                # 숫자·하이픈뿐인 전표번호는 제외 (가린 자리가 하나도 없으면)
                full = "".join(m.groups())
                if re.fullmatch(r"\d+", full) and not _CARD_LABEL.search(ln):
                    continue
                first = g1 if re.fullmatch(r"\d{4}", g1) and not re.fullmatch(r"\d{16}", full) else ""
                if re.fullmatch(r"\d{16}", full):
                    first = g1
                if re.fullmatch(r"[\d*]{4}", g4) and re.search(r"\d", g4):
                    return g4, first, 0.9 if strict else 0.75
            m = _CARD_EN.search(ln)
            if m:
                return m.group(1), "", 0.9
            m = _CARD_BRAND.search(ln)
            if m:
                return m.group(1), "", 0.85
            m = _CARD_TAIL.search(ln)
            if m and (strict or _CARD_LABEL.search(ln) is None):
                return m.group(1), "", 0.85 if strict else 0.7
    # 값 모양으로 판단: 258* 처럼 숫자3+* 단독
    for ln in lines:
        if _CARD_BAD.search(ln):
            continue
        m = re.search(r"(?<![\d*])(\d{3}\*)(?![\d*])", ln)
        if m:
            return m.group(1), "", 0.6
    return "", "", 0.0


_KAKAO_CARD_ALIAS = re.compile(r"(?:결제\s*수단|카드)\s*[:：]?\s*([가-힣A-Za-z]{2,10})\s*(\d{4})(?!\d)")


def find_card_alias_first4(lines):
    """카카오T처럼 '카드 별칭 + 숫자 4자리'(나래법인 4289) → 앞 4자리."""
    for ln in lines:
        m = _KAKAO_CARD_ALIAS.search(ln)
        if m and "번호" not in m.group(1):
            return m.group(2), m.group(1)
    # '결제 수단 신용/체크카드' 다음 줄에 별칭과 번호만 있는 경우('나래법인 4289')
    for i, ln in enumerate(lines):
        m = re.fullmatch(r"([가-힣A-Za-z]{2,10})\s*(\d{4})", ln)
        if m and not re.search(r"번호|시간|일시|요금|금액|서울|경기", m.group(1)) and any(
                re.search(r"결제\s*수단|체크\s*카드|신용", x) for x in lines[max(0, i - 3):i]):
            return m.group(2), m.group(1)
    return "", ""


# ------------------------------------------------------------------ 기타 항목

_APPROVAL = re.compile(r"승\s*인\s*번\s*호\s*[:：]?\s*([0-9]{6,12})|approval\s*(?:no|code|#)\.?\s*[:：]?\s*([0-9A-Z]{4,12})", re.I)

CARD_COMPANIES_KO = ["신한", "KB국민", "국민", "삼성", "현대", "롯데", "하나", "우리", "비씨", "BC", "NH농협", "농협",
                     "씨티", "카카오뱅크", "케이뱅크", "IBK기업", "기업", "수협", "광주", "전북", "제주", "토스"]
CARD_COMPANIES_EN = {"visa": "Visa", "mastercard": "Mastercard", "master": "Mastercard", "amex": "Amex",
                     "american express": "Amex", "jcb": "JCB", "unionpay": "UnionPay", "discover": "Discover"}


def find_approval(lines):
    for i, ln in enumerate(lines):
        m = _APPROVAL.search(ln)
        if m:
            return (m.group(1) or m.group(2)), 0.9
    # 값 모양: 24004912/ 같은 8자리 + 슬래시
    for ln in lines:
        m = re.search(r"(?<!\d)(\d{8})/(?!\d)", ln)
        if m:
            return m.group(1), 0.6
    return "", 0.0


def find_card_company(lines):
    for ln in lines:
        if re.search(r"카드사|발급사|매입사|카드\s*종류|카드\s*명", ln):
            for c in CARD_COMPANIES_KO:
                if c in ln:
                    return _norm_company(c), 0.9
    text = "\n".join(lines)
    for c in CARD_COMPANIES_KO:
        if re.search(rf"{c}\s*(카드|체크|card)", text, re.I):
            return _norm_company(c), 0.8
    for k, v in CARD_COMPANIES_EN.items():
        if re.search(rf"\b{k}\b", text, re.I):
            return v, 0.8
    return "", 0.0


def _norm_company(c):
    return {"KB국민": "국민", "BC": "비씨", "NH농협": "농협", "IBK기업": "기업"}.get(c, c)


# 결재자·서명 칸의 사람 이름
_APPROVER_LABEL = re.compile(r"(?<![가-힣])(결\s*재\s*자|결\s*제\s*자|서\s*명\s*자|서\s*명|카드\s*소지자|소\s*지\s*자|사\s*용\s*자|이용자|성명)\s*[:：]?\s*(.*)")
NAME_STOPWORDS = {"서명", "본인", "고객", "법인", "회사", "카드", "사용자", "결제자", "결재자", "소지자", "이용자",
                  "성명", "확인", "님", "귀하", "대표", "고객님", "회원", "개인", "법인카드", "서명란", "결제", "승인",
                  "전표", "매입사", "완료", "생략", "필요", "없음", "대상", "전자", "무서명", "일시불", "할부", "금액"}


def is_person_name(s: str) -> bool:
    s = (s or "").strip()
    if not re.fullmatch(r"[가-힣]{2,4}", s):
        return False
    if s in NAME_STOPWORDS or any(w in s for w in ("법인", "회사", "주식", "카드", "서명", "고객", "본인", "전표", "매입")):
        return False
    return True


def find_approver(lines):
    for i, ln in enumerate(lines):
        m = _APPROVER_LABEL.search(ln)
        if not m:
            continue
        rest = m.group(2).strip()
        cand = re.split(r"[\s(/,]", rest)[0] if rest else ""
        if not cand and i + 1 < len(lines):
            cand = re.split(r"[\s(/,]", lines[i + 1].strip())[0]
        cand = cand.rstrip("님")
        if is_person_name(cand):
            return cand
    return ""


# 영문 청구서의 "Bill to" 다음 줄 이름 (카드 매핑이 없을 때 사용자로 씀)
_BILL_TO = re.compile(
    r"^\s*(bill(?:ed)?\s*to|billing\s*(?:name|address)|sold\s*to|customer(?:\s*name)?|guest(?:\s*name)?|"
    r"청구\s*대상|구매자|(?:고객|예약자|투숙객|구매자)?\s*(?:이름|성명)|고객명|예약자명)\s*[:：]?\s*(.*)$", re.I)


def find_bill_to(lines):
    for i, ln in enumerate(lines):
        m = _BILL_TO.match(ln)
        if not m:
            continue
        cand = m.group(2).strip() or (lines[i + 1].strip() if i + 1 < len(lines) else "")
        cand = cand.rstrip("님").strip()
        if is_person_name(cand):
            return cand
        # 영문 이름: 'John Smith', 'MINBAE KIM', 'Kim Min-bae'
        if re.fullmatch(r"[A-Z][A-Za-z]+(?:-[A-Za-z]+)?(?:[ /][A-Z][A-Za-z]+(?:-[A-Za-z]+)?){1,2}", cand) \
                and not re.search(r"\b(street|road|ave|city|korea|hotel|inc|ltd|llc|pbc|corp)\b", cand, re.I):
            return cand
    return ""


# ------------------------------------------------------------------ 가맹점

_MERCHANT_LABEL = re.compile(
    r"(가\s*맹\s*점\s*명|가\s*맹\s*점|상\s*호\s*명|상\s*호|매\s*장\s*명|점\s*포\s*명|판\s*매\s*자|판매처|사용처|이용\s*가맹점|merchant|store)\s*[\]】)]?\s*[:：]?\s*(.*)",
    re.I)
_MERCHANT_SKIP = re.compile(r"번호|주소|전화|tel|대표|사업자|no\.?$", re.I)
_HEADER_WORDS = re.compile(
    r"^(카드\s*)?(영수증|매출\s*전표|신용\s*카드|전표|receipt|invoice|거래\s*명세서|거래내역서|고객용|가맹점용|승인|"
    r"카드\s*매출|매출전표|신용승인|현금영수증|cash receipt)", re.I)
_EN_COMPANY = re.compile(r",?\s*\b(inc|llc|l\.l\.c|pbc|ltd|limited|corp|corporation|gmbh|plc|pte|b\.v|s\.a)\b\.?\s*$", re.I)
_EN_LABEL = re.compile(
    r"^(invoice|receipt|date|order|payment|bill|billing|ship|vat|tax|amount|total|subtotal|description|qty|"
    r"unit\s*price|page|paid|due)\b", re.I)
_CAR_PLATE = re.compile(r"(?<![\d])\d{2,3}\s?[가-힣]\s?\d{4}(?!\d)")


def detect_form(text: str) -> str:
    """양식으로 정하는 가맹점 이름. 순서: 택시 이용 상세 → 개인택시 → 택시 미터기 → 카카오T 흔적."""
    c = _compact(text)
    if "택시이용상세" in c:
        return "카카오택시"
    if re.search(r"가맹점\s*[:：]?\s*개인\s*택시", text) or "개인택시" in c:
        return "개인택시"
    if re.search(r"t[o0]t[ao0]l\s*f[ao]re", text, re.I) or ("요금총" in c and ("탑승" in c or _CAR_PLATE.search(text))):
        return "개인택시"
    if re.search(r"카카오\s*T|카카오모빌리티", text) and "택시" in c:
        return "카카오택시"
    return ""


def find_merchant(lines):
    text = "\n".join(lines)
    form = detect_form(text)
    if form:
        return form, 0.85
    for i, ln in enumerate(lines):
        m = _MERCHANT_LABEL.search(ln)
        if not m:
            continue
        # '가맹점명/주소가 실제와 다른 경우 …' 같은 안내문은 항목이 아니다
        if re.match(r"\s*/", ln[m.end(1):]) or re.search(r"실제와\s*다른|다른\s*경우|포상금", ln):
            continue
        if re.search(r"가\s*맹\s*점\s*번\s*호|가맹점\s*no|상호\s*번호", ln, re.I):
            # '가맹점번호'는 가맹점명이 아님. 같은 줄에 '가맹점명'이 따로 있으면 그것을 씀
            if not re.search(r"가\s*맹\s*점\s*명", ln):
                continue
        val = m.group(2).strip()
        if not val and i + 1 < len(lines):
            val = lines[i + 1].strip()
        val = re.split(r"\s{2,}|\s(?:사업자|대표|전화|tel|가맹점번호)", val, flags=re.I)[0].strip(" :：")
        if not val or re.fullmatch(r"[\d\-\s]+", val):
            continue
        if _CAR_PLATE.fullmatch(val.replace(" ", "")):
            return "개인택시", 0.8
        return val, 0.88
    # 매출전표 상호 줄: 사업자등록번호 왼쪽
    for ln in lines:
        m = re.search(r"^(.{2,30}?)\s+\d{3}-\d{2}-\d{5}", ln)
        # '사업자 번호 : 458-81-03511' 같은 항목 줄은 상호가 아니다
        if m and re.search(r"번\s*호|사\s*업|등\s*록|[:：]", m.group(1)):
            continue
        if m and not _HEADER_WORDS.search(m.group(1)):
            return m.group(1).strip(), 0.6
    for i, ln in enumerate(lines):
        # 번호가 줄 맨 앞일 때만 윗줄을 상호로 본다(상호 ↵ 123-45-67890)
        if re.match(r"\s*\d{3}-\d{2}-\d{5}", ln) and i > 0:
            prev = lines[i - 1]
            if re.search(r"[가-힣A-Za-z]{2,}", prev) and not _HEADER_WORDS.search(prev) and not _MERCHANT_SKIP.search(prev) \
                    and not re.search(r"[:：]|대\s*표|번\s*호", prev):
                return prev.strip(), 0.55
    # 영문 영수증: 회사 이름 줄 (Anthropic, PBC / Foo Inc.)
    for ln in lines[:30]:
        if _BILL_TO.match(ln):
            break
        if len(ln) <= 50 and _EN_COMPANY.search(ln) and re.search(r"[A-Za-z가-힣]{2,}", ln):
            return ln.strip(), 0.7
    for ln in lines[:6]:
        if _HEADER_WORDS.search(ln) or _EN_LABEL.match(ln) or re.search(r"\d{2,}|[:：]|카드|승인", ln) or len(ln) > 40:
            continue
        if re.search(r"[A-Za-z가-힣]{2,}", ln):
            return ln.strip(), 0.5
    return "", 0.0


# ------------------------------------------------------------------ 업종

_LODGING = re.compile(r"호텔|모텔|펜션|리조트|숙박|여기어때|야놀자|게스트\s*하우스|hotel|resort|inn\b|\d\s*박|airbnb|에어비앤비|콘도", re.I)
_FOOD = re.compile(
    r"식당|음식|카페|커피|coffee|cafe|주점|호프|치킨|피자|레스토랑|restaurant|베이커리|제과|분식|국밥|김밥|고기|갈비|횟집|"
    r"스타벅스|이디야|투썸|메가커피|빽다방|맥도날드|버거|롯데리아|테이블\s*[:：]|소주|맥주|펩시|콜라|사이다|공기밥|메뉴|"
    r"한식|중식|일식|양식|족발|보쌈|냉면|칼국수|짬뽕|짜장|초밥|라멘|돈까스|삼겹|막걸리|와인|bar\b|pub\b|bistro|diner|"
    r"뷔페|쿠우쿠우|다슬기|해장국|해물|수산|횟집|회센터|곱창|막창|닭갈비|삼계탕|감자탕|순대|국수|우동|스시|이자카야|포차|술집|반점|"
    r"아구|낙지|쭈꾸미|주꾸미|샤브|만두|떡볶이|도시락|밥집|수제비|추어탕|설렁탕|곰탕|순두부|보리밥|쌈밥|식육|정육식당|beer|kitchen|dining", re.I)


# 교통·주유·주차 영수증은 글자 일부가 음식점 단어처럼 읽혀도 부가세를 빼지 않는다
_TRANSPORT = re.compile(r"택시|카카오\s*T|kakao\s*t|모빌리티|운수|교통|코레일|korail|SRT|고속버스|버스|지하철|"
                        r"주차|주유|하이패스|도로공사|톨게이트|우버|uber|타다|아이엠택시", re.I)


def is_transport(merchant: str, text: str = "") -> bool:
    return bool(_TRANSPORT.search(merchant or "")) or bool(re.search(r"택시|운행\s*요금|승차|하차", text or ""))


def detect_category(text: str, merchant: str = "") -> str:
    if is_transport(merchant, text):
        return "기타"
    t = f"{merchant}\n{text}"
    if _LODGING.search(t):
        return "숙박"
    if _FOOD.search(t):
        return "음식점"
    return "기타"


# ------------------------------------------------------------------ POS 바코드 날짜

def pos_barcode_date(lines, today=None):
    """날짜를 못 읽으면 POS 바코드 번호 앞 YYMMDD."""
    today = today or _dt.date.today()
    for ln in lines:
        m = re.search(r"(?<!\d)(\d{2})(\d{2})(\d{2})\d{6,14}(?!\d)", ln)
        if m:
            v = _valid_date(2000 + int(m.group(1)), int(m.group(2)), int(m.group(3)))
            if v and 2000 <= int(v[:4]) <= today.year:
                return v
    return ""


# ------------------------------------------------------------------ 진입점

def extract_from_text(text: str, base_conf: float = 1.0, today=None) -> ReceiptData:
    """텍스트에서 영수증 항목을 뽑는다. base_conf로 신뢰도 상한을 정한다(OCR은 0.6)."""
    # '57.000원'처럼 천 단위를 점으로 찍은 영수증: '원' 앞의 금액만 쉼표로 바꾼다(달러 소수점은 그대로)
    text = re.sub(r"(?<![\d.,])(\d{1,3}(?:\.\d{3})+)(?=\s*원)", lambda m: m.group(1).replace(".", ","), text)
    if re.search(r"[가-힣]", text) and not re.search(r"[$€£]|USD|EUR", text):
        # 한글 영수증에서 소수점 뒤 세 자리('57. 000', '51 . 819웜')는 천 단위: 원 글자가 깨지거나 빠져도
        text = re.sub(r"(?<![\d.,:/-])(\d{1,3})\s?[.·]\s?(\d{3})(?![\d.,:])", r"\1,\2", text)
        # 점 글씨 금액을 Windows OCR이 잡티와 함께 읽은 줄 끝 금액('51* ` 819년l', '5 “ 181원', '57 000휜1'):
        # 앞 1~3자리와 뒤 3자리 사이에 잡티·빈칸만 있고, 뒤에 원(또는 원이 깨진 글자)이 오거나 줄이 끝나면 천 단위
        text = re.sub(r"(?m)(?<![\w\d.,:/-])(\d{1,3})[ *`“”\"'.,·•~]{1,5}(\d{3})\s*[원년된尋휜웜윈월왼원뭔]?[l1|I]?\s*$",
                      r"\1,\2원", text)
    # 가린 자리를 ※·%로 읽은 카드번호('4289-0993-*%***-258※')
    text = re.sub(r"[※＊✱✲]", "*", text)
    text = re.sub(r"(?<=\d{4}-\d{4}-)[*%#]{3,6}(?=-)", "****", text)
    lines = _pair_label_values(_lines(text))
    d = ReceiptData(raw_text=text)
    cap = lambda c: min(c, base_conf) if c else 0.0  # noqa: E731

    date, c, date_line = best_date(lines, today)
    if not date:
        date = pos_barcode_date(lines, today)
        c = 0.5 if date else 0.0
    d.set("date", date, cap(c))

    t, c = best_time(lines, date_line)
    d.set("time", t, cap(c))

    cur, c = detect_currency(text)
    d.set("currency", cur, cap(c))

    amt, c, supply = best_amount(lines, cur)
    if amt is not None and is_cancel(text) and amt > 0:
        amt = -amt
    d.set("amount", amt, cap(c))
    d.supply_amount = supply

    merchant, c = find_merchant(lines)
    d.set("merchant", merchant, cap(c))

    last4, first4, c = find_card(lines)
    d.set("card_last4", last4, cap(c))
    if first4:
        d.set("card_first4", first4, cap(c))
    else:
        alias_first, _alias = find_card_alias_first4(lines)
        if alias_first and not last4:
            d.set("card_first4", alias_first, cap(0.8))

    ap, c = find_approval(lines)
    d.set("approval_no", ap, cap(c))
    cc, c = find_card_company(lines)
    d.set("card_company", cc, cap(c))

    d.approver_name = find_approver(lines)
    bill = find_bill_to(lines)
    if bill:
        d.set("user", bill, cap(0.7))
    d.category = detect_category(text, merchant)
    d.confidence["category"] = cap(0.8)
    return d
