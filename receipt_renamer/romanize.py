"""영문으로 적힌 한국 이름(MINBAE KIM)을 매핑표의 한글 이름(김민배)과 맞춰 본다."""
from __future__ import annotations

import itertools
import re
from typing import Iterable

_INI = [["g", "k"], ["kk", "gg"], ["n"], ["d", "t"], ["tt"], ["r", "l"], ["m"], ["b", "p"], ["pp"],
        ["s", "sh"], ["ss"], [""], ["j", "ch"], ["jj"], ["ch"], ["k"], ["t"], ["p"], ["h"]]
_VOW = [["a"], ["ae", "e"], ["ya"], ["yae"], ["eo", "u", "o"], ["e", "ae"], ["yeo", "yu", "yo"], ["ye"],
        ["o", "oh"], ["wa"], ["wae"], ["oe", "wi"], ["yo"], ["u", "oo", "woo"], ["wo"], ["we"], ["wi"],
        ["yu", "you"], ["eu", "u"], ["ui", "eui"], ["i", "ee", "y"]]
_FIN = [[""], ["k", "g"], ["kk"], ["k"], ["n"], ["n"], ["n"], ["t", "d"], ["l"], ["k"], ["m"], ["l"], ["l"],
        ["l"], ["p"], ["l"], ["m"], ["p", "b"], ["p"], ["t", "s"], ["t"], ["ng"], ["t", "j"], ["t"], ["k"],
        ["t"], ["p"], ["t"]]
_SURNAME = {
    "김": ["kim", "gim"], "이": ["lee", "yi", "rhee", "i", "rhie", "ri"], "박": ["park", "pak", "bak"],
    "최": ["choi", "choe", "choy"], "정": ["jung", "jeong", "chung", "jong"], "강": ["kang", "gang"],
    "조": ["cho", "jo"], "윤": ["yoon", "yun"], "장": ["jang", "chang"], "임": ["lim", "im", "rim"],
    "한": ["han"], "오": ["oh", "o"], "서": ["seo", "suh", "so"], "신": ["shin", "sin"], "권": ["kwon", "gwon"],
    "황": ["hwang"], "안": ["ahn", "an"], "송": ["song"], "류": ["ryu", "yoo", "yu", "ryoo"],
    "유": ["yoo", "yu", "you"], "홍": ["hong"], "전": ["jeon", "jun", "chun"], "고": ["ko", "go"],
    "문": ["moon", "mun"], "손": ["son", "sohn"], "양": ["yang"], "배": ["bae", "bai"],
    "백": ["baek", "paik", "back", "baik"], "허": ["heo", "huh", "hur"], "남": ["nam"], "노": ["noh", "no", "roh"],
    "하": ["ha"], "곽": ["kwak", "gwak"], "성": ["sung", "seong"], "차": ["cha"], "주": ["joo", "ju", "chu"],
    "우": ["woo", "u"], "구": ["koo", "gu", "ku"], "민": ["min"], "나": ["na", "ra"], "진": ["jin", "chin"],
    "지": ["ji", "chi"], "엄": ["eom", "um"], "채": ["chae"], "원": ["won"], "천": ["cheon", "chun"],
    "방": ["bang", "pang"], "공": ["kong", "gong"], "현": ["hyun", "hyeon"], "함": ["ham"], "변": ["byun", "byeon"],
    "염": ["yeom", "yum"], "여": ["yeo", "yuh"], "추": ["chu", "choo"], "도": ["do", "doh"], "소": ["so"],
    "석": ["seok", "suk"], "선": ["sun", "seon"], "설": ["seol", "sul"], "마": ["ma"], "길": ["gil", "kil"],
    "연": ["yeon", "yun"], "위": ["wi", "wee"], "표": ["pyo"], "명": ["myung", "myeong"], "기": ["ki", "gi"],
    "반": ["ban"], "왕": ["wang"], "금": ["keum", "geum"], "옥": ["ok"], "육": ["yook", "yuk"], "인": ["in"],
    "맹": ["maeng"], "제": ["je"], "모": ["mo"], "탁": ["tak"], "국": ["kook", "guk"], "어": ["eo"],
    "은": ["eun"], "편": ["pyun", "pyeon"], "용": ["yong"], "예": ["ye"], "경": ["kyung", "gyeong"],
    "봉": ["bong"], "사": ["sa"], "부": ["boo", "bu"], "황보": ["hwangbo"], "남궁": ["namgung", "namkung"],
    "선우": ["sunwoo", "seonu"], "제갈": ["jegal"], "독고": ["dokgo"],
}


def _syllable(ch: str) -> list[str]:
    code = ord(ch) - 0xAC00
    if not 0 <= code < 11172:
        return []
    i, v, f = code // 588, (code % 588) // 28, code % 28
    return [a + b + c for a in _INI[i] for b in _VOW[v] for c in _FIN[f]]


def _given_variants(given: str, limit: int = 4000) -> set[str]:
    parts = [_syllable(c) for c in given]
    if not parts or any(not p for p in parts):
        return set()
    out = set()
    for combo in itertools.product(*parts):
        out.add("".join(combo))
        if len(out) >= limit:
            break
    return out


def _splits(name: str):
    for n in (2, 1):  # 두 글자 성(황보·남궁)을 먼저
        sur = name[:n]
        if sur in _SURNAME and len(name) > n:
            yield sur, name[n:]
    yield name[0], name[1:]


def matches(latin: str, korean: str) -> bool:
    """'MINBAE KIM', 'Kim Min-bae', 'KIM/MINBAE' 와 '김민배'가 같은 이름인지."""
    if not re.fullmatch(r"[가-힣]{2,5}", korean or ""):
        return False
    toks = [t for t in re.split(r"[^a-z]+", (latin or "").lower()) if t]
    if len(toks) < 2:
        return False
    for sur, given in _splits(korean):
        surs = set(_SURNAME.get(sur, [])) | _given_variants(sur)
        givens = _given_variants(given)
        for k in range(len(toks)):
            if toks[k] in surs and "".join(toks[:k] + toks[k + 1:]) in givens:
                return True
    return False


def to_korean(latin: str, names: Iterable[str]) -> str:
    """후보 중 한 사람과만 맞으면 그 한글 이름, 아니면 ""."""
    hit = {n for n in set(names) if matches(latin, n)}
    return hit.pop() if len(hit) == 1 else ""
