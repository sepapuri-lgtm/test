import datetime as dt
from pathlib import Path

import pytest

from receipt_renamer.config import MappingEntry, parse_mapping_line, parse_mapping_text
from receipt_renamer.models import ReceiptData, ReceiptItem
from receipt_renamer.naming import (format_amount, format_time_display, parse_amount_input, parse_time_input,
                                    render, sanitize)
from receipt_renamer.normalize import clean_merchant, lookup_user, net_amount, resolve_user, validate
from receipt_renamer.rules import extract_from_text

TODAY = dt.date(2026, 11, 22)
TPL = "{결제일}_{사용자}_{금액원화}_{가맹점}"


def item_with(data, name="IMG_4821.jpg"):
    it = ReceiptItem(path=Path(name), data=data)
    it.status = "완료"
    return it


# ------------------------------------------------------------------ 규칙 추출

STARBUCKS = """신용카드 매출전표
가맹점명: (주)스타벅스코리아 강남점
사업자번호 123-45-67890
카드번호 1234-****-****-5678
승인일시 2026-10-07 15:01:22
승인번호 30012345
공급가액 40,909
부가세 4,091
합계 45,000원
"""


def test_korean_card_receipt():
    d = extract_from_text(STARBUCKS, today=TODAY)
    assert d.date == "20261007"
    assert d.time == "1501"
    assert d.amount == 45000
    assert d.currency == "KRW"
    assert d.card_last4 == "5678"
    assert d.approval_no == "30012345"
    assert d.supply_amount == 40909
    validate(d, TODAY)
    assert d.merchant == "스타벅스코리아 강남점"
    assert d.category == "음식점"


ANTHROPIC = """Anthropic, PBC
Receipt
Date paid September 4, 2026
Visa •••• 8452
Amount paid $22.00
"""


def test_english_usd_receipt():
    d = extract_from_text(ANTHROPIC, today=TODAY)
    validate(d, TODAY)
    assert d.date == "20260904"
    assert d.currency == "USD"
    assert d.amount == 22.0
    assert d.card_last4 == "8452"
    assert d.merchant == "Anthropic"
    assert d.card_company == "Visa"


def test_masked_last_digit_and_approval_priority():
    t = "이용일자 2026.10.01\n승인일자 2026.10.02 오후 2:32\n카드 4289-0993-****-258*\n결제금액 28,300원"
    d = extract_from_text(t, today=TODAY)
    assert d.date == "20261002"
    assert d.time == "1432"
    assert d.card_last4 == "258*"
    assert d.card_first4 == "4289"
    assert d.amount == 28300


def test_vat_triplet_without_total_label():
    t = "호텔 그랜드\n145,455\n14,545\n160,000\n2026-10-05"
    d = extract_from_text(t, today=TODAY)
    assert d.amount == 160000
    assert d.category == "숙박"


def test_kakao_extra_service_sum():
    t = "택시 이용 상세\n2026.10.21 08:10\n결제 금액 8,000원\n부가서비스 요금\n블루파트너스 예약비\n결제 금액 3,000원\n결제수단 나래법인 4289"
    d = extract_from_text(t, today=TODAY)
    assert d.amount == 11000
    assert d.merchant == "카카오택시"
    assert d.card_first4 == "4289"
    assert d.card_last4 == ""


def test_taxi_meter():
    t = "36바4377\n탑승 2026-10-28 22:10\n통행료 1,500원\n요금총액(Total Fare):\n23,300원"
    d = extract_from_text(t, today=TODAY)
    assert d.merchant == "개인택시"
    assert d.amount == 23300


def test_cancel_negative_and_ocr_won():
    t = "승인취소\n2026-10-03\n합계 3,200워"
    d = extract_from_text(t, today=TODAY)
    assert d.amount == -3200


def test_future_year_and_bad_month_filtered():
    t = "2096-10-01\n2026-16-28\n합계 10,000원"
    d = extract_from_text(t, today=TODAY)
    assert d.date == "20261028"


def test_merchant_number_is_not_name():
    t = "가맹점번호 123456789\n상호: 김밥천국 역삼점\n합계 7,000원"
    d = extract_from_text(t, today=TODAY)
    assert d.merchant == "김밥천국 역삼점"


def test_approver_name():
    t = "결재자: 박지민\n합계 10,000원"
    d = extract_from_text(t, today=TODAY)
    assert d.approver_name == "박지민"
    t2 = "서명 본인\n합계 10,000원"
    assert extract_from_text(t2, today=TODAY).approver_name == ""


# ------------------------------------------------------------------ 매핑표·사용자

def test_mapping_parse_formats():
    assert parse_mapping_line("2580,김민배") == MappingEntry("2580", "김민배", "last")
    assert parse_mapping_line("4289****\t김민배") == MappingEntry("4289", "김민배", "first")
    assert parse_mapping_line("845* 홍길동") == MappingEntry("845*", "홍길동", "last")
    assert parse_mapping_line("1234，이순신") == MappingEntry("1234", "이순신", "last")
    entries, bad = parse_mapping_text("2580,김민배\n이상한줄\n\n카드번호,이름")
    assert len(entries) == 1 and bad == ["이상한줄"]


def test_lookup_rules():
    m = [MappingEntry("8451", "가", "last"), MappingEntry("8457", "나", "last"),
         MappingEntry("2580", "김민배", "last"), MappingEntry("4289", "김민배", "first")]
    assert lookup_user(m, "2580") == ("김민배", 1.0)
    assert lookup_user(m, "258*") == ("김민배", 0.85)
    assert lookup_user(m, "845*") == ("", 0.0)   # 후보 둘 → 비움
    assert lookup_user(m, "", "4289") == ("김민배", 0.7)
    assert lookup_user(m, "", "4283", ocr_fuzzy=True) == ("김민배", 0.5)


def test_user_priority():
    m = [MappingEntry("2580", "김민배", "last")]
    d = ReceiptData(user="나래법인", card_last4="2580")
    it = item_with(d)
    resolve_user(it, m)
    assert it.data.user == "김민배"
    d = ReceiptData(user="", card_last4="2580", approver_name="박지민")
    it = item_with(d)
    resolve_user(it, m)
    assert it.data.user == "박지민"
    d = ReceiptData(user="홍길동", card_last4="2580")
    it = item_with(d)
    it.manual.add("user")
    resolve_user(it, m)
    assert it.data.user == "홍길동"
    d = ReceiptData(user="Acme's Organization", card_last4="1111")
    it = item_with(d)
    resolve_user(it, [])
    assert it.data.user == ""
    # 카드번호를 못 읽은 영수증 → 김미미
    d = ReceiptData(user="")
    it = item_with(d)
    resolve_user(it, m)
    assert it.data.user == "김미미" and it.data.user_source == "nocard"
    # 카드번호는 읽었지만 매핑표에 없으면 비움
    d = ReceiptData(user="", card_last4="9999")
    it = item_with(d)
    resolve_user(it, m)
    assert it.data.user == ""


@pytest.mark.parametrize("text,amount", [
    ("요금(Fare) 15,800원\n통행료(Toll) 2,500원\n요금총액(Total Fare):\n18,300원", 18300),
    ("요금총액(Total Fare):\n35,8008\n* 시외할증 포함\n통행료(Toll) : 1,000원", 35800),  # '원'을 8로 읽음
    ("요금총액 35,800원\n통행무(Toll) : 1,000원", 35800),                                # '통행료'를 잘못 읽음
    ("oaz=oq(Total Fare):\n* 시외할증 포함\n통행무(|0||9) : 1,000%\n10:13 - 15:00 / 30.60 Km", None),  # 요금총액 못 읽음
])
def test_taxi_meter_total_fare(text, amount):
    d = extract_from_text(text)
    assert d.amount == amount


# ------------------------------------------------------------------ 정리·금액

@pytest.mark.parametrize("raw,clean", [
    ("(주)스타벅스코리아", "스타벅스코리아"), ("주식회사 카카오", "카카오"), ("Anthropic, PBC", "Anthropic"),
    ("Acme Inc.", "Acme"), ("개인 택시", "개인택시"), ("카카오T", "카카오택시"), ("카카오모빌리티", "카카오택시"),
    ("123-456", ""),
])
def test_clean_merchant(raw, clean):
    assert clean_merchant(raw) == clean


def test_vat_excluded():
    d = ReceiptData(amount=160000, currency="KRW", category="숙박")
    assert net_amount(d) == 145455
    d = ReceiptData(amount=188100, currency="KRW", category="음식점")
    assert net_amount(d) == 171000
    d = ReceiptData(amount=160000, currency="KRW", category="숙박", supply_amount=145455)
    assert net_amount(d) == 145455
    d = ReceiptData(amount=22.0, currency="USD", category="음식점")
    assert net_amount(d) == 22.0


def test_format_amount():
    assert format_amount(45000, "KRW") == "₩45,000"
    assert format_amount(22, "USD") == "$22.00"
    assert format_amount(9.9, "CHF") == "CHF 9.90"
    assert format_amount(-3200, "KRW") == "-₩3,200"
    assert format_amount(45000, "KRW", "plain") == "45000"
    assert format_amount(1234.5, "USD", "comma") == "1,234.50"


def test_time_parsing():
    assert parse_time_input("오후 2:32") == "1432"
    assert parse_time_input("14:32") == "1432"
    assert parse_time_input("1432") == "1432"
    assert parse_time_input("2:32 PM") == "1432"
    assert parse_time_input("오전 12:05") == "0005"
    assert parse_time_input("25:00") is None
    assert format_time_display("1432") == "오후 2:32"


def test_amount_input():
    assert parse_amount_input("$22.00") == (22.0, "USD")
    assert parse_amount_input("22 달러") == (22.0, "USD")
    assert parse_amount_input("45,000") == (45000.0, "KRW")
    assert parse_amount_input("CHF 9.90") == (9.9, "CHF")


# ------------------------------------------------------------------ 파일명

def test_render_examples():
    d = ReceiptData(date="20261007", user="홍길동", amount=45000, currency="KRW", merchant="스타벅스")
    assert render(TPL, item_with(d)) == "20261007_홍길동_₩45,000_스타벅스"
    d = ReceiptData(date="20260904", user="김민배", amount=22.0, currency="USD", merchant="Anthropic")
    assert render(TPL, item_with(d, "a.pdf")) == "20260904_김민배_$22.00_Anthropic"
    d = ReceiptData(date="20261007")
    assert render(TPL, item_with(d)) == "20261007_미확인_미확인_미확인"


def test_sanitize():
    assert sanitize('a\\b/c:d*e?f"g<h>i|j') == "abcdefghij"
    assert sanitize("₩45,000 $1") == "₩45,000 $1"


def test_english_invoice_bill_to_and_brand_card():
    from receipt_renamer.rules import extract_from_text
    text = ("Receipt\nInvoice number\nTZ6KPJPD-0004\nDate paid\nDecember 17, 2026\n"
            "Anthropic, PBC\n548 Market Street\nBill to\n김민배\n서울특별시 은평구\n"
            "Total\n$22.00\nAmount paid\n$22.00\nPayment method\nVisa - 8452\n")
    d = extract_from_text(text)
    assert d.card_last4 == "8452"
    assert d.user == "김민배"
    assert "Anthropic" in d.merchant


def test_latin_name_matched_to_mapping():
    from pathlib import Path
    from receipt_renamer.config import MappingEntry
    from receipt_renamer.models import ReceiptItem
    from receipt_renamer.normalize import resolve_user
    from receipt_renamer.rules import extract_from_text
    text = ("Agoda Company Pte, Ltd.\n결제일\n2026년 12월 16일\n영수증\n고객 이름 및 주소\n이름\nMINBAE KIM\n"
            "이메일 주소\nx@example.com\n총 금액\nKRW 419,000 (USD 311.96)\n")
    mapping = [MappingEntry("2580", "김민배", "last"), MappingEntry("1234", "김미미", "last")]
    for maps, want in ((mapping, "김민배"), ([], "MINBAE KIM")):
        it = ReceiptItem(Path("r.pdf"), data=extract_from_text(text))
        resolve_user(it, maps)
        assert it.data.user == want
        assert it.data.user_source == "receipt"


def test_ocr_garbled_personal_taxi():
    from receipt_renamer.normalize import clean_merchant
    assert clean_merchant("ㄱH인택Al") == "개인택시"
    assert clean_merchant("7H인택시") == "개인택시"
    assert clean_merchant("법인택시") == "법인택시"


def test_ocr_garbled_personal_taxi_any_jamo():
    from receipt_renamer.normalize import clean_merchant
    assert clean_merchant("ㅋH인택Al") == "개인택시"
    assert clean_merchant("\u110fH인택Äl") == "개인택시"
    assert clean_merchant("신인택배") == "신인택배"


def test_biz_number_label_line_is_not_merchant():
    from receipt_renamer.rules import extract_from_text
    t = "영 수 증\n쿠우쿠우 일산호수점 458-81-03511\n받을금액 75,800\n사업자 번호 : 458-81-03511\n"
    assert extract_from_text(t).merchant == "쿠우쿠우 일산호수점"
    t = "영 수 증\n받을금액 75,800\n사업자 번호 : 458-81-03511\n"
    assert "번호" not in extract_from_text(t).merchant


def test_merchant_from_business_number(tmp_path, monkeypatch):
    from pathlib import Path
    from receipt_renamer import config
    from receipt_renamer.extractor import finish
    from receipt_renamer.models import ReceiptItem
    from receipt_renamer.rules import extract_from_text
    monkeypatch.setattr(config, "app_dir", lambda: tmp_path)
    # 상호 줄이 깨져 읽히고, 아래 '사업자 번호' 줄만 읽힌 OCR 글(한 판독은 번호를 한 자리 틀림)
    text = ("영 수 증\nal 323% 일산호수절/ 458-81-03511\n받을금액 75,800\n승인일시 : 2026-12-19 12:41\n"
            "A 자 번호 : 458-81-03511 / 하나카드\nA 자 번호 : 450-81-03511\n")
    it = ReceiptItem(Path("r.jpg"), data=extract_from_text(text, 0.6))
    finish(it, [])
    assert it.data.merchant == "쿠우쿠우 일산호수점"
    assert it.data.biz_nos[0] == "4588103511"
    config.save_biz_name("4588103511", "쿠우쿠우 테스트점")  # 사용자가 고치면 다음부터 그 이름
    it2 = ReceiptItem(Path("r2.jpg"), data=extract_from_text(text, 0.6))
    finish(it2, [])
    assert it2.data.merchant == "쿠우쿠우 테스트점"


def test_dot_thousands_and_notice_line():
    from pathlib import Path
    from receipt_renamer.extractor import finish
    from receipt_renamer.models import ReceiptItem
    from receipt_renamer.rules import extract_from_text
    t = ("다슬기이야기\n128-12-31857\n하나기업카드 신용승인\n4289-0993-*%***-258※ 2026/12/20 23:56:39\n"
         "판매금액 51.819원\n부 가 세 5.181원\n합 계 57.000원\n가맹점명/주소가 실제와 다른경우 (02)2011-0777 포상금 10만원지급")
    it = ReceiptItem(Path("x.jpg"), data=extract_from_text(t, 0.6))
    finish(it, [], biz_map={})
    assert it.data.amount == 57000
    assert it.data.merchant == "다슬기이야기"
    assert it.data.card_last4 == "258*" and it.data.card_first4 == "4289"
    assert extract_from_text("Amount paid $22.00\nTotal $22.00").amount == 22.0


def test_restaurant_vat_excluded_by_biz_number_and_mapping_258star():
    from pathlib import Path
    from receipt_renamer.config import parse_mapping_text
    from receipt_renamer.extractor import finish
    from receipt_renamer.models import ReceiptItem
    from receipt_renamer.normalize import net_amount
    from receipt_renamer.rules import extract_from_text
    t = ("다슬기이야기\n128-12-31857\n하나기업카드 신용승인\n4289-0993-*%***-258※ 2026/12/20 23:56:39\n"
         "판매금액 51.819원\n부 가 세 5.181원\n합 계 57.000원")
    m, _ = parse_mapping_text("258*,김민배")
    it = ReceiptItem(Path("x.jpg"), data=extract_from_text(t, 0.6))
    finish(it, m, biz_map={}, biz_cat={"1281231857": "음식점"})
    d = it.data
    assert d.user == "김민배" and d.category == "음식점"
    assert d.amount == 57000 and net_amount(d) == 51819
    # 사업자번호 사전이 없어도 이름으로 음식점
    it2 = ReceiptItem(Path("y.jpg"), data=extract_from_text("쿠우쿠우 일산호수점\n합계 75,800원", 0.6))
    finish(it2, [], biz_map={}, biz_cat={})
    assert it2.data.category == "음식점" and net_amount(it2.data) == 75800 - round(75800 / 11)


def test_dot_amount_ocr_variants():
    """Windows OCR이 '57.000원'을 여러 모양으로 읽어도 합계 57,000원(공급가 51,819원)."""
    from pathlib import Path
    from receipt_renamer.extractor import finish
    from receipt_renamer.models import ReceiptItem
    from receipt_renamer.normalize import net_amount
    from receipt_renamer.rules import extract_from_text
    head = ("다슬기이야기\n128-12-31857\n경기 고양시 일산서구 주화로 210 우리프라자105.10 6호\n하나기업카드 신용승인\n"
            "4289-0993-****-258* 2026/12/20 23:56:39\n승인번호 29105703 일시불\n")
    variants = [
        "판매금액 51. 819원\n부 가 세 5. 181원\n합 계 57. 000원",
        "판매금액\n부 가 세\n합 계\n51 . 819원\n5 . 181원\n57 . 000원",
        "판매금액 51.819웜\n부 가 세 5.181원\n합 계 57.000윈",
        "판매금액 51.819\n부 가 세 5.181원\n합 계 57.000",
        "판매금액\n부 가 세\n합 계\n51.819원\n5.181원\n57.000원",
        "판매금액 51.819%\n부 가 세 5.181읨\n합 계 57.00O원",
    ]
    for v in variants:
        it = ReceiptItem(Path("x.jpg"), data=extract_from_text(head + v, 0.6))
        finish(it, [], biz_map={}, biz_cat={})
        assert it.data.amount == 57000, v
        assert net_amount(it.data) == 51819, v


def test_windows_ocr_garbled_dot_amounts():
    """실제 Windows OCR 결과: 점 글씨 금액이 잡티와 함께 읽힘('51* ` 819년l', '5 “ 181원', '57 [갠00원1')."""
    from pathlib import Path
    from receipt_renamer.extractor import finish
    from receipt_renamer.models import ReceiptItem
    from receipt_renamer.normalize import net_amount
    from receipt_renamer.rules import extract_from_text
    reads = [
        "128-12-31857\n하나기업카드“\n띈?매금액\n부가세\n묘스OI\n2026/12/20 23:56:`39\n263544280200 (0029)\n"
        "51* ` 819년l\n5 “ 181원\n57 [갠00원1\n",
        "128-12-31857\n띈?매금액 51* 819년l\n`\n부가세 5 181원\n“\n57 [갠00원1\n",
        "128-12-31857\n2026/12/20 23:56:•39\n263544280200 (0029)\n51* . 819尋1\n5 “ 181년\n57 000휜1\n",
    ]
    for t in reads:
        it = ReceiptItem(Path("x.jpg"), data=extract_from_text(t, 0.6))
        finish(it, [], biz_map={}, biz_cat={"1281231857": "음식점"})
        assert it.data.amount == 57000, t
        assert net_amount(it.data) == 51819, t
    # 주소·전화번호 숫자는 금액으로 바꾸지 않는다
    it = ReceiptItem(Path("y.jpg"), data=extract_from_text("주화로 210 우리프라자105,10\n0319190057\n합계 12,000원", 0.6))
    assert it.data.amount == 12000


def test_taxi_never_vat_excluded():
    from pathlib import Path
    from receipt_renamer.extractor import finish
    from receipt_renamer.models import ReceiptItem
    from receipt_renamer.normalize import net_amount
    from receipt_renamer.rules import extract_from_text
    t = "카카오T\n카카오택시\n운행 요금 26,300원\n결제금액 26,300원\n쭈꾸미 국수 메뉴 아구 고기\n2026.12.21 18:20"
    it = ReceiptItem(Path("k.jpg"), data=extract_from_text(t, 0.6))
    finish(it, [], biz_map={}, biz_cat={})
    assert it.data.category == "기타"
    assert net_amount(it.data) == it.data.amount


def test_kakao_taxi_alias_card_next_line_and_no_vat():
    """카카오T 화면(실제 OCR): '결제 수단 신용/체크카드' 다음 줄 '나래법인 4289', 도착지가 국밥집이어도 택시."""
    from pathlib import Path
    from receipt_renamer.config import parse_mapping_text
    from receipt_renamer.extractor import finish
    from receipt_renamer.models import ReceiptItem
    from receipt_renamer.normalize import net_amount
    from receipt_renamer.rules import extract_from_text
    t = ("택시 이용 상세\n요금 정보\n26,122원\n웰빙콩나물국밥\n서울 은평구 통일로78가길 27\n2209 - 2248\n"
         "운행 요금(미터기요금)\n결제 금액\n결제 수단\n결제 일시\n박남수\n캡시\n26,300원\n26,300원\n"
         "신용/체크카드\n나래법인 4289\n26.12.21 2248\n")
    it = ReceiptItem(Path("k.jpg"), data=extract_from_text(t, 0.6))
    finish(it, parse_mapping_text("258*,김민배\n4289****,김민배")[0], biz_map={}, biz_cat={})
    d = it.data
    assert d.card_first4 == "4289" and d.user == "김민배"
    assert d.amount == 26300 and net_amount(d) == 26300 and d.category == "기타"


def test_bracket_store_label_and_e_signature_notice():
    """'[매장명] 우미스시' 가맹점, 'NOTICE: 전자서명전표'·'전표 매입사'는 결재자 이름이 아님."""
    from pathlib import Path
    from receipt_renamer.config import parse_mapping_text
    from receipt_renamer.extractor import finish
    from receipt_renamer.models import ReceiptItem
    from receipt_renamer.rules import extract_from_text
    t = ("[영수증]\n[매장명] 우미스시\n[사업자] 128-33-33559\n[대표자] 양창환 [TEL] 031-919-4009\n"
         "[매출일] 2026-12-21 21:56:23 01-양창환\n합 계 금 액 133,000\n부가세 과세물품가액 120,910\n부 가 세 12,090\n"
         "카 드 번 호: 4289-09**-****-2583\n전표 매입사: 하나\n승 인 금 액: 133,000\nNOTICE: 전자서명전표\n")
    it = ReceiptItem(Path("u.jpg"), data=extract_from_text(t, 0.6))
    finish(it, parse_mapping_text("258*,김민배")[0], biz_map={}, biz_cat={})
    assert it.data.merchant == "우미스시" and it.data.approver_name == ""
    assert it.data.user == "김민배" and it.data.amount == 133000


def test_supply_from_vat_line_when_supply_label_garbled():
    from pathlib import Path
    from receipt_renamer.extractor import finish
    from receipt_renamer.models import ReceiptItem
    from receipt_renamer.normalize import net_amount
    from receipt_renamer.rules import extract_from_text
    t = "[매장명] 우미스시\n합 계 금 액 133,000\n부가세 과세뭄픔가액 12O,91O\n부 가 세 12,090\n받을 금액 133,000\n"
    it = ReceiptItem(Path("u.jpg"), data=extract_from_text(t, 0.6))
    finish(it, [], biz_map={}, biz_cat={"x": "음식점"})
    it.data.category = "음식점"
    assert it.data.amount == 133000 and net_amount(it.data) == 120910
