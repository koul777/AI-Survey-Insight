"""낱말 하나로는 감정이 정해지지 않는 문형 규칙.

"인력이 줄었다"와 "야근이 줄었다"는 같은 서술어인데 뜻이 반대다. "의견이 반영되지 않는다"에는 감정 낱말이 없다.
이런 문장은 무엇이 어떻게 됐는지를 함께 봐야 하므로 사전(sentiment_ko.tsv)과 따로 규칙으로 둔다.
가정, 요청, 질문, 남의 말, 앞으로의 일은 평가로 세지 않는다.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Sequence

from .preprocessing import Morpheme

_WILL = {"\u11af", "을"}  # 관형형 어미 ㄹ, 을("줄어들 것", "받을 수")
_DID = {"\u11ab", "은", "는", "던"}  # 관형형 어미 ㄴ, 은, 는

# 많아지면 힘들어지는 것
BURDENS = {
    "야근", "초과근무", "특근", "잔업", "당직", "숙직", "업무", "업무량", "일", "일거리", "일감", "잡무", "회의", "보고", "보고서",
    "서류", "공문", "결재", "단계", "절차", "양식", "입력", "민원", "호출", "대기", "출장", "이직", "이직률", "퇴사", "퇴사자", "사고",
    "지출", "비용", "강도", "건수", "연락", "행사", "잔무", "행정", "수작업", "대기자", "공석", "결원", "차이", "격차", "편차",
}
# 줄거나 없으면 힘들어지는 것
RESOURCES = {
    "인력", "인원", "사람", "직원", "담당자", "충원", "정원", "예산", "급여", "임금", "연봉", "월급", "보수", "봉급", "수당", "성과급",
    "상여금", "지원", "지원금", "복지", "혜택", "포인트", "휴가", "연차", "휴식", "휴게", "기회", "교육", "공간", "좌석", "자리", "시간",
    "기간", "여유", "틈", "장비", "시설", "권한", "자율성", "소통", "피드백", "설명", "안내", "협조", "참여", "의욕", "사기", "만족도",
    "신뢰도", "몰입도", "선택지", "보상", "기준", "원칙", "대책", "매뉴얼", "창구", "답변", "공지", "협의", "상의", "예고", "체계",
    "비전", "희망", "의지", "결론", "일관성", "형평성", "전문성", "휴게실", "회의실", "주차장", "체력단련실", "수유실", "샤워실",
    "식당", "냉난방", "조치", "후속", "교류", "정보", "책임", "동기", "보람", "소속감", "처우", "인센티브", "대체", "인수인계",
    "곳", "손", "일손", "대안", "지침", "규정", "제도", "시스템", "가이드라인", "근거", "이유", "사유", "통보", "동의", "답", "응답", "반응",
    "효과", "의미", "실효성", "소용", "재미", "변화", "발전", "미래", "진전", "진척", "방법", "간격", "기한", "배려", "존중", "관심", "칭찬",
    "재택근무", "재택", "유연근무", "유연근무제", "육아휴직", "포상", "포상휴가", "동호회", "간식", "셔틀버스", "통근버스", "기숙사", "사택",
    "어린이집", "자존감", "의사소통",
}
# 앞 낱말에 따라 뜻이 갈리는 양("회의 시간", "휴식 시간", "호출 횟수")
_SIZED = {"차이", "격차", "편차", "강도", "효과", "비용", "혜택", "지원"}
_AMOUNTS = {"시간", "기간", "횟수", "건수", "양", "수", "빈도", "비율"}
_REST = {"휴식", "휴게", "점심", "식사", "여유", "개인", "자유", "수면", "면담", "상담", "준비", "연구", "육아"}
_PLACES = {"곳", "데", "틈", "새", "겨를", "길"}
# '없다'가 좋은 뜻인 것
_FINE_WITHOUT = {"제약", "제한", "장애", "하자", "흠", "단점", "걱정", "고민", "무리", "지장", "애로", "빈틈", "손색", "거리낌", "잡음",
                 "군더더기", "텃세", "실수", "격차", "사각지대", "지연", "끊김", "막힘", "불이익", "고충", "통증", "잔소리", "강제"}
# '없다'가 평가가 아닌 것
_NEUTRAL_WITHOUT = {"차이", "관계", "상관", "변동", "이견", "이상", "해당", "사항", "의견", "말", "말씀", "내용", "것", "이의", "예외",
                    "계획", "예정", "필요", "문의", "질문", "건의", "요청", "제안", "생각", "기억", "경험", "이력", "실적", "신청", "대상",
                    "특이", "추가", "기타", "사실", "문항", "답", "일정", "수업", "근무", "약속", "감정", "불만족", "개선", "구분", "남녀",
                    "이용", "사용", "참여", "참석", "방문", "소속", "직접", "가족", "자녀", "제출", "접수", "변경", "차별", "문제", "더"}
# 답한 사람의 형편. 없다고 해도 불만이 아니다.
_PERSONAL_FACTS = {"배우자", "남편", "아내", "부모", "부모님", "형제", "아이", "애인", "친구", "종교", "전공", "자격증", "면허", "자가용", "경력", "병력",
                   "지병", "학위", "주택", "집", "차량", "취미", "부양가족", "출산", "결혼", "미혼"}
# 많다는 말만으로도 좋은 뜻인 것
WELCOME_WHEN_MANY = {"기회", "혜택", "지원", "복지", "휴가", "여유", "선택지", "급여", "연봉", "보상"}
# 없다는 말이 좋은 뜻인지 정할 수 없는 것
UNCLEAR_WHEN_NONE = {"차이", "일", "업무", "업무량", "행정", "보고", "보고서", "서류", "양식", "단계", "절차", "비용", "건수", "입력", "행사", "공문", "결재"}
# "대기 시간"처럼 앞 낱말에 따라 부담이 되는 시간
BURDEN_TIME_HEADS = {"대기", "근무", "회의", "통근", "출퇴근", "처리", "야간", "이동", "초과", "응대", "기다리"}
_LONG_IS_BURDEN = {"회의", "절차", "대기", "단계", "보고", "결재", "대기자"}

# "인상되었다", "폐지됐다"처럼 되다·하다가 붙어야 실제로 일어난 일이다. "급여 인상"만 쓰면 바람일 수 있다.
_LESS_NOUNS = {"감소", "축소", "삭감", "인하", "하락", "단축", "폐지", "감원", "감축", "감액", "중단", "철회", "급감"}
_MORE_NOUNS = {"증가", "확대", "인상", "상승", "증원", "연장", "증액", "급증", "신설"}
_LESS = {"줄": "줄어듦", "줄이": "줄임", "적": "적음", "낮": "낮음", "모자라": "모자람", "떨어지": "떨어짐", "사라지": "사라짐", "깎이": "깎임", "약하": "약함", "짧": "짧음", "끊기": "끊김", "빠듯": "빠듯함"}
_MORE = {"늘": "늘어남", "늘리": "늘림", "많": "많음", "오르": "오름", "높": "높음", "길": "긺", "쌓이": "쌓임", "잦": "잦음",
         "생기": "생김", "크": "큼", "커지": "커짐", "넘치": "넘침", "늘어나": "늘어남"}
_ARRIVE = {"오", "나오", "들어오", "생기"}
_TIME_WORDS = {"올해", "작년", "지난해", "최근", "요즘", "해마다", "매년", "매달", "매번", "갈수록", "이번", "예전", "이전", "전", "지금", "현재"}

# 되어야 마땅한 일. 안 되었다고 할 때만 불만으로 센다.
EXPECTED_NOUNS = {
    "반영", "답변", "회신", "공유", "공개", "보장", "전달", "적용", "인정", "이행", "준수", "시행", "개선", "해결", "해소", "교체", "수리",
    "충원", "보상", "지급", "협의", "소통", "작동", "운영", "관리", "안내", "설명", "조치", "처리", "지원", "교육", "대응", "이해", "납득",
    "실행", "활용", "휴식", "퇴근", "식사", "연결", "정리", "접속", "협조", "협력", "확보", "검토", "배려", "교대", "승인", "환기", "냉방",
    "난방", "냉난방", "존중", "증원", "회복", "향상", "완화", "활성화", "해결책", "분장", "정비", "수용", "지원금", "예약", "청소", "개방", "배치", "배분", "분담", "기록", "전산화", "공지", "조율", "합의", "구분",
}
_GOOD_WHEN_DONE = {"개선", "해결", "해소", "보장", "충원", "인정", "반영", "확보", "보상", "존중", "배려", "증원", "회복", "향상", "완화", "활성화"}
_EXPECTED_VERBS = {"바뀌", "달라지", "변하", "이루어지", "맞", "통하", "돌아가", "고치", "지키", "들어주"}
_CHANGE_WORDS = {"개선", "변화", "바뀌", "다르", "달라지", "변하", "낫", "나아지", "좋아지", "고치"}
_SIGNS = {"기미", "조짐", "가능성", "여지", "의지", "생각", "노력", "움직임", "계획", "낌새"}
_THINGS = {"것", "거", "점", "바", "데"}
_PAST = {"예전", "이전", "전", "작년", "과거", "종전", "지난해"}
_WELL = {"잘", "제때", "제시간", "원만히", "꼼꼼히"}
_IDIOMATIC = {"잊", "빼놓", "말하", "더하", "비하", "비교", "헤아리", "이루"}
_QUESTION_ENDINGS = {"나요", "나", "는가요", "\u11ab가요", "은가요", "\u11af까요", "을까요", "는지", "\u11ab지", "냐", "니", "\u11b8니까", "습니까"}
_UNREALIZED = {"면", "으면", "다면", "라면", "겠", "어야", "아야", "여야", "려고", "으려고", "고자", "도록", "다는", "\u11ab다는", "는다는", "라는",
               "어도", "아도", "더라도", "길", "기를", "\u11ab다더니", "는다더니",
               "다고", "\u11ab다고", "는다고", "라고", "다는데", "라는데", "다며", "다면서", "다더니"}


@dataclass(frozen=True)
class PhraseHit:
    term: str
    start: int  # 첫 형태소 자리
    end: int  # 마지막 형태소 다음 자리
    next: int  # 이어서 볼 자리
    weight: float
    negated: bool
    modifier: str


def clause_end(token: Morpheme) -> bool:
    return token.tag in {"SF", "SP", "SSO", "SSC", "EF"} or (
        token.tag == "EC" and token.form not in {"지", "어", "아", "게"}
    )


def is_request(tokens: Sequence[Morpheme]) -> bool:
    forms = [token.form for token in tokens]
    return (any(form in {"바라", "원하", "희망", "요청", "부탁"} for form in forms)
            or any(forms[index:index + 2] == ["원", "하"] for index in range(len(forms) - 1))
            or ("주" in forms and any(token.tag == "EF" and token.form in
                                      {"세요", "십시오", "셔요", "라", "어라"} for token in tokens)))


def clause_after(tokens: Sequence[Morpheme], index: int, limit: int = 14) -> list[Morpheme]:
    """index 다음부터 절이 끝나는 곳까지."""
    found: list[Morpheme] = []
    for token in tokens[index + 1:index + 1 + limit]:
        if token.sentence != tokens[index].sentence:
            break
        found.append(token)
        if clause_end(token):
            break
    return found


def unrealized(tokens: Sequence[Morpheme], index: int) -> bool:
    """가정, 의무, 계획, 질문, 남의 말처럼 실제로 겪은 일이 아닌 서술인지."""
    rest = clause_after(tokens, index)
    if any(token.form in _UNREALIZED for token in rest) or is_request(rest):
        return True
    if any(token.tag == "EF" and token.form in _QUESTION_ENDINGS for token in rest):
        return True
    if any(token.form == "?" for token in tokens[index:index + 16] if token.sentence == tokens[index].sentence):
        return True
    # "줄어들 것", "늘 예정"은 앞으로의 일이다.
    ending = next((position for position, token in enumerate(rest) if token.tag == "ETM"), None)
    return ending is not None and ending <= 3 and rest[ending].form in _WILL


def denied_after(tokens: Sequence[Morpheme], index: int) -> int | None:
    """서술어에 바로 붙은 '-지 않다/못하다'가 끝나는 자리.

    "예약이 정리돼 실험이 끊기지 않는다"의 '않다'는 뒤 절의 것이므로 다른 내용어가 나오면 멈춘다.
    """
    position = index + 1
    while position < min(len(tokens), index + 9):
        token = tokens[position]
        if token.form == "지" and token.tag == "EC":
            position += 1
            while position < len(tokens) and tokens[position].tag == "JX":
                position += 1
            if position < len(tokens) and tokens[position].form in {"않", "못하", "못"}:
                return position + 1
            return None
        if token.tag not in {"VX", "XSV", "XSA", "EP"} and not (token.tag == "EC" and token.form in {"어", "아", "게"}):
            return None
        position += 1
    return None


def _noun_at(tokens: Sequence[Morpheme], index: int) -> tuple[str, int]:
    """'형평/성', '이직/률'처럼 나뉜 낱말을 이은 이름과 마지막 자리. '량'은 모델에 따라 명사로도 풀린다."""
    after = tokens[index + 1] if index + 1 < len(tokens) else None
    if after is not None and (after.tag == "XSN" and after.form in {"성", "률", "율", "도", "량", "감"}
                              or after.tag == "NNG" and after.form == "량" and after.start == tokens[index].end):
        return tokens[index].form + tokens[index + 1].form, index + 1
    return tokens[index].form, index


def _predicate(tokens: Sequence[Morpheme], index: int) -> tuple[int, bool] | None:
    """명사 뒤의 조사, 부사, 비교 표현을 건너뛴 서술어 자리와 '안'이 있었는지."""
    sentence = tokens[index].sentence
    position, denied = index + 1, False
    stop = min(len(tokens), index + 14)
    while position < stop and tokens[position].sentence == sentence:
        token = tokens[position]
        following = tokens[position + 1] if position + 1 < len(tokens) else None
        if token.tag in {"JKS", "JX", "JKO", "JKC", "XSN"}:
            # "회의를 많이 한다"의 '많이'는 회의가 많다는 말이지만 "보고서를 늘 낸다"처럼 다른 서술어면 아래에서 멈춘다.
            position += 1
        elif token.tag == "MAG":
            denied = denied or token.form in {"안", "못"}
            position += 1
        elif token.form == "많" and following is not None and following.form == "이":
            position += 2
        elif token.tag == "VA" and following is not None and following.form == "게" and following.tag == "EC":
            position += 2
        elif (token.tag == "XR" and position + 2 < len(tokens)
              and tokens[position + 1].form == "하" and tokens[position + 2].form == "게"):
            position += 3
        elif token.form in _LESS_NOUNS | _MORE_NOUNS:
            happened = following is not None and following.form in {"되", "하", "시키"} and following.tag in {"XSV", "VV"}
            return (position, denied) if happened else None
        elif token.tag in {"NNG", "NNP", "NNB", "MM", "SN", "NR", "JKG", "JC"}:
            compared = next((later for later in range(position, min(stop, position + 6))
                             if tokens[later].form in {"보다", "비하"}
                             or tokens[later].tag in {"JKS", "JKO", "VV", "VA"}), None)
            if compared is not None and tokens[compared].form in {"보다", "비하"}:
                position = compared + (2 if tokens[compared].form == "비하" else 1)
            elif token.form in _TIME_WORDS:
                position += 2 if following is not None and following.tag == "JKB" else 1
            else:
                return None
        elif token.tag in {"VV", "VA", "XR"}:
            return position, denied
        else:
            return None
    return None


def _direction(tokens: Sequence[Morpheme], position: int) -> tuple[str, str, int] | None:
    """서술어가 뜻하는 변화(줄어듦, 늘어남, 없음), 보여 줄 이름, 서술어 끝 자리."""
    form = tokens[position].form
    becoming = (position + 2 < len(tokens) and tokens[position + 1].form == "어"
                and tokens[position + 2].form in {"지", "들", "나"})
    end = position + (3 if becoming else 1)
    if form == "없":
        return ("less", "없어짐", end) if becoming else ("none", "없음", end)
    if form in {"떨", "벌"}:
        return ("less" if form == "떨" else "more", form + "어짐", end) if becoming else None
    if form in _LESS_NOUNS | _MORE_NOUNS:
        return "less" if form in _LESS_NOUNS else "more", form, position + 2
    if form in {"줄이", "늘리"} and becoming:
        return None
    if form in _LESS:
        return "less", _LESS[form], end
    if form in _MORE:
        return "more", _MORE[form], end
    return None


def quantity_after(tokens: Sequence[Morpheme], index: int) -> tuple[str, bool, int] | None:
    """감정 낱말 뒤에서 그 감정이 줄었는지 늘었는지. (변화, 부정 여부, 끝 자리)

    "불편한 점이 줄었다", "불필요한 보고가 사라졌다"처럼 꾸미는 말 뒤의 명사 하나까지는 이어서 본다.
    """
    position = index
    if position + 1 < len(tokens) and tokens[position + 1].tag in {"XSA", "XSV", "VCP"}:
        position += 1
    if position + 1 < len(tokens) and tokens[position + 1].tag == "ETM":
        if tokens[position + 1].form in _WILL:
            return None
        position += 1
        nouns = 0
        while position + 1 < len(tokens) and tokens[position + 1].tag in {"NNG", "NNB"} and nouns < 2:
            position += 1
            nouns += 1
        if not nouns:
            return None
    elif position != index:
        return None
    found = _predicate(tokens, position)
    if found is None:
        return None
    predicate, denied = found
    change = _direction(tokens, predicate)
    if change is None or change[0] == "none":
        return None
    ending = denied_after(tokens, change[2] - 1)
    return change[0], denied or ending is not None, ending or change[2]


def _quantity(tokens: Sequence[Morpheme], index: int) -> PhraseHit | None:
    if tokens[index].tag not in {"NNG", "NNP", "NNB"}:
        return None
    noun, last = _noun_at(tokens, index)
    before = tokens[index - 1] if index and tokens[index - 1].sentence == tokens[index].sentence else None
    # "불친절한 직원이 없다"처럼 꾸미는 말이 있으면 명사만으로 좋고 나쁨을 정할 수 없다.
    if before is not None and before.tag == "ETM" and before.form in _DID:
        return None
    if before is not None and before.tag == "ETM" and index >= 2 and tokens[index - 2].form in {"나무라", "흠잡"}:
        found = _predicate(tokens, last)
        if found is not None and tokens[found[0]].form == "없":
            return PhraseHit("나무랄 데 없음", index - 2, found[0] + 1, found[0] + 1, 0.6, False, "absence")
        return None
    kind = _kind_of(noun, before, tokens[index].tag)
    found = _predicate(tokens, last)
    if found is None:
        return None
    predicate, denied = found
    if kind is None:
        return _absent(tokens, index, noun, predicate)
    burden = kind == "burden"
    if tokens[predicate].form in _ARRIVE and (denied or denied_after(tokens, predicate)):
        if burden or unrealized(tokens, predicate):
            return None
        return PhraseHit(f"{noun} 없음", index, denied_after(tokens, predicate) or predicate + 1, predicate + 1, -0.45, True, "quantity")
    change = _direction(tokens, predicate)
    if change is None or unrealized(tokens, change[2] - 1):
        return None
    direction, name, end = change
    form = tokens[predicate].form
    # "인원을 늘려 줘요"는 부탁일 수 있다. 실제로 해 줬는지는 _benefit이 본다.
    if predicate + 2 < len(tokens) and tokens[predicate + 1].tag == "EC" and tokens[predicate + 2].form == "주":
        return None
    ending = denied_after(tokens, end - 1)
    negated = denied or ending is not None
    if form == "길" and not (noun in _LONG_IS_BURDEN or (noun in _AMOUNTS and burden)):
        return None
    if form == "짧" and noun in {"사람", "직원", "인력", "교육", "설명", "안내"}:
        return None
    if form == "높" and noun not in {"강도", "이직률", "만족도", "신뢰도", "몰입도", "급여", "연봉", "임금", "보수", "비용", "사기"}:
        return None
    if form == "크" and noun not in _SIZED:
        return None
    if form in {"생기", "오", "나오"} and noun in {"사람", "직원", "답변", "안내", "공지", "시간", "일", "업무", "연락"}:
        return None
    if form == "많" and not burden and not negated and noun not in WELCOME_WHEN_MANY:
        return None
    if direction == "none":
        if negated or (burden and noun in UNCLEAR_WHEN_NONE):
            return None
        weight = 0.4 if burden else -0.45
    else:
        good = (direction == "less") == burden
        if negated:
            good = not good
        weight = 0.45 if good else -0.5
        if good and negated:
            weight = 0.3
    label = f"{noun} {name}" if not negated else f"{noun} 안 {name}"
    return PhraseHit(label, index, ending or end, ending or end, weight, negated, "quantity")


def _kind_of(noun: str, before: Morpheme | None, tag: str) -> str | None:
    """많으면 힘든 것(burden)인지, 적으면 힘든 것(resource)인지. 정할 수 없으면 None."""
    head = before.form if before is not None and before.tag in {"NNG", "NNP", "VV"} else ""
    if noun in _AMOUNTS and tag != "NNB":
        # "회의 시간", "호출 횟수"는 앞 낱말이 정한다. "정리 시간"처럼 알 수 없는 것은 판단하지 않는다.
        if head in BURDENS or head in BURDEN_TIME_HEADS:
            return "burden"
        if head in RESOURCES or head in _REST or (before is not None and before.form in _WILL):
            return "resource"
        return "burden" if noun == "건수" else None
    if tag == "NNB":
        return "resource" if noun in _PLACES and before is not None and before.form in _WILL else None
    if noun in BURDENS:
        return "burden"
    return "resource" if noun in RESOURCES else None


def _absent(tokens: Sequence[Morpheme], index: int, noun: str, predicate: int) -> PhraseHit | None:
    """목록에 없는 명사가 '없다'고 할 때. 설문에서는 대개 모자란 것을 말하지만 '지장이 없다'처럼 좋은 뜻도 있다."""
    if tokens[predicate].form != "없" or tokens[index].tag not in {"NNG", "NNB"} or unrealized(tokens, predicate):
        return None
    ending = denied_after(tokens, predicate)
    if noun in _FINE_WITHOUT:
        if ending is not None:
            return PhraseHit(f"{noun} 있음", index, ending, ending, -0.3, True, "absence")
        return PhraseHit(f"{noun} 없음", index, predicate + 1, predicate + 1, 0.4, True, "absence")
    if noun in _NEUTRAL_WITHOUT | _PERSONAL_FACTS or tokens[index].tag == "NNB" or ending is not None:
        return None
    return PhraseHit(f"{noun} 없음", index, predicate + 1, predicate + 1, -0.35, True, "absence")


def _failed_expectation(tokens: Sequence[Morpheme], index: int) -> PhraseHit | None:
    """되어야 할 일이 되지 않았다는 말."""
    token = tokens[index]
    count = len(tokens)
    if token.form in _CHANGE_WORDS:
        # "개선될 기미가 없다", "바뀌는 게 없다"
        position = index + 1
        while position < count and tokens[position].form in {"되", "하", "어", "지"} and tokens[position].tag != "ETM":
            position += 1
        if token.form == "다르" and position < index + 3:
            position = count  # "다른 것이 없다"는 바뀌지 않았다는 말이 아니다.
        if position + 1 < count and tokens[position].tag == "ETM":
            head = tokens[position + 1].form
            wanted = _SIGNS if tokens[position].form in _WILL else _THINGS | _SIGNS
            if head in wanted:
                found = _predicate(tokens, position + 1)
                if found is not None:
                    predicate, denied = found
                    ending = denied_after(tokens, predicate)
                    absent = tokens[predicate].form == "없" or (
                        tokens[predicate].form == "보이" and (denied or ending is not None))
                    if absent and not unrealized(tokens, predicate):
                        end = ending or predicate + 1
                        return PhraseHit(f"{_citation(token)} 없음", index, end, end, -0.5, True, "not_happening")
    is_noun = token.tag in {"NNG", "NNP"} and token.form in EXPECTED_NOUNS
    if not is_noun and token.form not in _EXPECTED_VERBS:
        return _not_working(tokens, index)
    if not is_noun:
        before = tokens[index - 1] if index else None
        direct = before is not None and before.tag == "MAG" and before.form in {"안", "못"}
        ending = denied_after(tokens, index)
        if token.form in {"지키", "고치"} and not (index + 2 < count and tokens[index + 2].form == "지"):
            return None
        if not direct and ending is None:
            return None
        end = ending or index + 1
        if unrealized(tokens, end - 1):
            return None
        if _denied_again(tokens, end):
            return None
        return PhraseHit(f"안 {_citation(token)}", index - 1 if direct else index, end, end, -0.5, True, "not_happening")
    position = index + 1
    while position < count and tokens[position].tag in {"JKS", "JKO", "JKC", "JX"}:
        position += 1
    if position >= count or tokens[position].sentence != token.sentence:
        return None
    follower = tokens[position]
    end = None
    if follower.form in {"제때", "잘", "제대로", "전혀", "아직", "거의"} and position + 1 < count:
        position += 1
        follower = tokens[position]
    if follower.tag == "MAG" and follower.form in {"안", "못"} and position + 1 < count:
        end = position + 2
    elif follower.form in {"되", "하", "받", "이루", "이루어지", "오", "나오", "있", "가"}:
        end = denied_after(tokens, position)
        if end is None:
            return _achieved(tokens, index, position)
    elif follower.form == "없":
        end = position + 1
    if end is None or unrealized(tokens, end - 1) or _denied_again(tokens, end):
        return None
    # "신청하지 않았다", "제출하지 않았다"처럼 답한 사람이 하지 않은 일은 넣지 않는다(EXPECTED_NOUNS 참고).
    return PhraseHit(f"{token.form} 안 됨", index, end, end, -0.5, True, "not_happening")


def _achieved(tokens: Sequence[Morpheme], index: int, verb: int) -> PhraseHit | None:
    """"의견이 반영되었다", "충원이 이루어졌다"처럼 바라던 일이 된 것."""
    if tokens[index].form not in _GOOD_WHEN_DONE or tokens[verb].form not in {"되", "받", "이루", "이루어지"}:
        return None
    rest = clause_after(tokens, verb, 6)
    if any(token.tag in {"ETM", "ETN"} for token in rest) or unrealized(tokens, verb):
        return None
    return PhraseHit(f"{tokens[index].form}됨", index, verb + 1, verb + 1, 0.4, False, "achieved")


def _not_working(tokens: Sequence[Morpheme], index: int) -> PhraseHit | None:
    """"방음이 안 된다", "주차가 안 돼요". "1년이 안 됐다", "대상이 되지 않는다"는 평가가 아니다."""
    token = tokens[index]
    if token.tag != "NNG" or token.form in _FINE_WITHOUT | _NEUTRAL_WITHOUT | {"경우", "얼마", "부담", "방해"}:
        return None
    position = index + 1
    while position < len(tokens) and tokens[position].tag in {"JKS", "JKC", "JX"}:
        position += 1
    if position == index + 1 or position >= len(tokens):
        return None
    if tokens[position].form == "잘" and position + 1 < len(tokens):
        position += 1
    if tokens[position].form == "안" and position + 1 < len(tokens) and tokens[position + 1].form == "되":
        end = position + 2
    elif tokens[position].form == "되" and tokens[position].tag == "VV":
        end = denied_after(tokens, position) or 0
    else:
        return None
    if not end or unrealized(tokens, end - 1) or _denied_again(tokens, end):
        return None
    return PhraseHit(f"{token.form} 안 됨", index, end, end, -0.4, True, "not_happening")


def _denied_again(tokens: Sequence[Morpheme], end: int) -> bool:
    """"인정받지 못하는 곳은 아니다", "반영되지 않는 것은 아니다"처럼 다시 부정했는지."""
    if end >= len(tokens) or tokens[end].tag != "ETM":
        return False
    return any(token.form == "아니" and token.tag == "VCN" for token in clause_after(tokens, end - 1, 8))


def _citation(token: Morpheme) -> str:
    return {"바뀌": "바뀜", "다르": "달라짐", "달라지": "달라짐", "변하": "변함", "이루어지": "이루어짐", "맞": "맞음", "통하": "통함", "돌아가": "돌아감",
            "고치": "고쳐짐", "지키": "지켜짐", "들어주": "들어줌", "낫": "나아짐", "나아지": "나아짐", "좋아지": "좋아짐"}.get(token.form, token.form)


def _unable(tokens: Sequence[Morpheme], index: int) -> PhraseHit | None:
    """'-지 못한다', '못 쉰다', '-ㄹ 수 없다'."""
    token = tokens[index]
    before = tokens[index - 1] if index else None
    count = len(tokens)
    end = None
    if token.form == "지" and token.tag == "EC":
        position = index + 1
        while position < count and tokens[position].tag == "JX":
            position += 1
        if position < count and tokens[position].form in {"못하", "못"}:
            end = position + 1
    elif token.form == "못" and token.tag == "MAG" and index + 1 < count and tokens[index + 1].tag in {"VV", "VX"}:
        end = index + 2
    elif token.tag == "ETM" and token.form in _WILL and index + 1 < count and tokens[index + 1].form == "수":
        position = index + 2
        while position < count and tokens[position].tag in {"JKS", "JX"}:
            position += 1
        if position < count and tokens[position].form == "없":
            # "비교할 수 없이 좋다"
            if position + 1 < count and tokens[position + 1].form == "이":
                return None
            end = position + 1
    if end is None or (before is not None and before.form in _IDIOMATIC):
        return None
    after = tokens[end] if end < count else None
    if (after is not None and after.tag == "ETM") or unrealized(tokens, end - 1):
        return None
    return PhraseHit("하지 못함", index, end, end, -0.4, True, "unable")


def _manner(tokens: Sequence[Morpheme], index: int, negative_nearby: bool) -> PhraseHit | None:
    """'잘 들어 준다'와 '잘 안 된다', '자유롭게 쓴다'."""
    token = tokens[index]
    end = index + 1
    if token.form in {"여유", "자유"} and index + 1 < len(tokens) and tokens[index + 1].form == "롭":
        end = index + 2
    elif token.form not in _WELL or token.tag not in {"MAG", "NNG"}:
        return None
    rest = clause_after(tokens, end - 1)
    forms = {item.form for item in rest}
    verb = next((position for position, item in enumerate(rest) if item.tag in {"VV", "VA", "NNG", "XR"}), None)
    if verb is None and end == index + 1:
        return None
    if forms & {"모르", "부탁", "알"} or unrealized(tokens, end - 1):
        return None
    before = tokens[index - 1] if index else None
    if negative_nearby or (before is not None and before.form == "화"):
        return None
    denied = any(item.form in {"안", "못"} and item.tag == "MAG" for item in rest) or denied_after(tokens, end - 1) is not None
    last = next((position for position, item in enumerate(rest) if item.form in {"않", "못하", "못", "안"}), verb if verb is not None else -1)
    name = {"여유": "여유로움", "자유": "자유로움"}.get(token.form, token.form)
    return PhraseHit(f"{name} 안 됨" if denied else name, index, end + last + 1 if last >= 0 else end, end,
                     -0.5 if denied else 0.45, denied, "manner")


def _benefit(tokens: Sequence[Morpheme], index: int) -> PhraseHit | None:
    """"들어 줍니다", "인정해 준다"는 도움을 받았다는 말이고 "안 들어 준다"는 그 반대다. 부탁은 세지 않는다."""
    token = tokens[index]
    count = len(tokens)
    if token.tag not in {"VV", "XSV", "VX"} or index + 2 >= count or tokens[index + 1].tag != "EC" or tokens[index + 1].form not in {"어", "아"}:
        return None
    if tokens[index + 2].form != "주" or tokens[index + 2].tag != "VX" or token.form in {"보이", "말하", "넘기", "나누"}:
        return None
    start = index - 1 if token.tag == "XSV" and index else index
    before = tokens[start - 1] if start else None
    refused = before is not None and before.tag == "MAG" and before.form in {"안", "못"}
    ending = denied_after(tokens, index + 2)
    end = ending or index + 3
    rest = clause_after(tokens, index + 2, 6)
    happened = any(item.tag == "EP" and item.form == "었" for item in rest)
    closing = next((item for item in rest if item.tag in {"EF", "EC", "ETM", "ETN"} and item.form != "지"), None)
    if closing is None or closing.tag in {"ETM", "ETN"} or is_request([tokens[index + 2], *rest]):
        return None
    if unrealized(tokens, index + 2) or unrealized(tokens, end - 1):
        return None
    # "늘려 줘요"는 부탁일 수도 있어 "줬어요"나 "줍니다"처럼 분명할 때만 센다.
    if closing.form in {"어", "라", "어라", "지"} and not happened and ending is None:
        return None
    if refused or ending is not None:
        return PhraseHit("해 주지 않음", start, end, end, -0.5, True, "benefit")
    return PhraseHit("해 줌", start, end, end, 0.4, False, "benefit")


def _single_cues(tokens: Sequence[Morpheme], index: int) -> PhraseHit | None:
    token = tokens[index]
    count = len(tokens)
    # "예전만 못하다", "예전보다 낫다", "예전이 낫다"
    if token.form in _PAST and token.tag in {"NNG", "NNB"} and index + 2 < count:
        particle = tokens[index + 1]
        verb = index + 2
        while verb < count and tokens[verb].form in {"훨씬", "더", "더욱", "차라리", "오히려", "좀", "조금"}:
            verb += 1
        if verb < count and not unrealized(tokens, verb):
            worse = tokens[verb].form in {"못하", "못"} and (tokens[verb].form == "못하" or (verb + 1 < count and tokens[verb + 1].form == "하"))
            better = tokens[verb].form == "낫" and denied_after(tokens, verb) is None
            end = verb + (2 if tokens[verb].form == "못" else 1)
            if particle.form in {"만", "보다"} and worse:
                return PhraseHit(f"{token.form}만 못함", index, end, end, -0.5, False, "cue")
            if particle.form == "보다" and better:
                return PhraseHit(f"{token.form}보다 나음", index, end, end, 0.5, False, "cue")
            if particle.form in {"이", "가"} and better:
                return PhraseHit(f"{token.form}이 나음", index, end, end, -0.4, False, "cue")
    if token.form == "자꾸" and token.tag == "MAG" and not unrealized(tokens, index):
        return PhraseHit("자꾸", index, index + 1, index + 1, -0.35, False, "cue")
    # "매번 바뀐다", "수시로 변경된다"
    if token.form in {"매번", "수시", "자주", "번번이", "계속"} and token.tag in {"MAG", "NNG"}:
        verb = index + 2 if token.form == "수시" and index + 1 < count and tokens[index + 1].form == "로" else index + 1
        changed = verb < count and (tokens[verb].form in {"바뀌", "변경", "번복"}
                                    or (tokens[verb].form in {"다르", "달라지"} and tokens[verb].tag in {"VA", "VV"}))
        if changed and denied_after(tokens, verb) is None and not unrealized(tokens, verb):
            return PhraseHit(f"{token.form} 바뀜", index, verb + 1, verb + 1, -0.45, False, "cue")
    # "없애 버렸다", "옮겨 버림"
    if token.form == "버리" and token.tag == "VX" and index >= 2 and tokens[index - 1].form in {"어", "아"} and not unrealized(tokens, index):
        return PhraseHit("해 버림", index - 1, index + 1, index + 1, -0.35, False, "cue")
    if token.form == "혼자":
        rest = clause_after(tokens, index, 8)
        alone = any(item.form in {"하", "맡", "처리", "담당", "감당", "떠맡", "도맡", "책임지"} for item in rest)
        if alone and not any(item.form in {"않", "못하", "안", "수"} for item in rest) and not unrealized(tokens, index):
            return PhraseHit("혼자 맡음", index, index + 1, index + 1, -0.35, False, "cue")
    if token.form == "아직" and index + 1 < count and tokens[index + 1].form == "도" and not unrealized(tokens, index):
        return PhraseHit("아직도", index, index + 2, index + 2, -0.3, False, "cue")
    following = tokens[index + 1] if index + 1 < len(tokens) else None
    if token.tag == "JX" and token.form in {"조차", "마저"}:
        if any(item.form in {"없", "않", "못하", "못", "안"} for item in clause_after(tokens, index)):
            return PhraseHit(token.form, index, index + 1, index + 1, -0.45, True, "cue")
    if token.form == "그대로" and token.tag == "MAG" and following is not None and following.tag in {"VCP", "EF"}:
        return PhraseHit("그대로임", index, index + 1, index + 1, -0.35, False, "cue")
    if token.form in {"덕분", "덕"} and token.tag == "NNG" and following is not None and following.tag in {"JKB", "VCP"}:
        return PhraseHit("덕분", index, index + 1, index + 1, 0.4, False, "cue")
    return None


def match_phrase(tokens: Sequence[Morpheme], index: int, covered_until: int = -1, negative_nearby: bool = False) -> PhraseHit | None:
    """이 자리에서 시작하는 문형 하나. covered_until은 앞 근거가 이미 덮은 글자 끝이다."""
    if tokens[index].end <= covered_until:
        return None
    return (_quantity(tokens, index) or _failed_expectation(tokens, index) or _benefit(tokens, index)
            or _unable(tokens, index) or _manner(tokens, index, negative_nearby) or _single_cues(tokens, index))
