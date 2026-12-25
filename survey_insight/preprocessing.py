from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, replace
from functools import lru_cache
from importlib.metadata import PackageNotFoundError, version
from threading import RLock
from typing import Any

from .models import TextDocument, new_id

NO_OPINION_VALUES = {
    "",
    ".",
    "-",
    "--",
    "없음",
    "없습니다",
    "없다",
    "무",
    "해당없음",
    "해당 없음",
    "특이사항 없음",
    "의견 없음",
    "n/a",
    "na",
    "none",
    "no",
}

STOPWORDS = {
    "그리고",
    "하지만",
    "그러나",
    "대한",
    "위한",
    "관련",
    "사항",
    "기타",
    "의견",
    "건의",
    "개선",
    "있습니다",
    "합니다",
    "하면",
    "하는",
    "되어",
    "해서",
    "너무",
    "정말",
    # 짧은 메신저 대화에서 주제를 가리지 못하는 지시어·맞장구 표현
    "이거",
    "그거",
    "저거",
    "이것",
    "그것",
    "저것",
    "이게",
    "그게",
    "저게",
    "저도",
    "저희",
    "근데",
    "필요", "요청", "부분", "경우", "생각", "정도", "때문", "이번", "현재",
    "만족", "불만", "불만족", "불편", "부족", "친절", "유익", "유용",
    "도움", "문제", "아쉬움", "감사", "실망",
}

_TOKENIZER_BACKEND: Any | None = None
_TOKENIZER_SOURCE = ""
_TOKENIZER_LOCK = RLock()
_URL = re.compile(r"https?://\S+|www\.\S+", re.I)
_SINGLE_NOUNS = {"앱", "일", "밥", "돈", "집", "몸", "차", "책", "법", "병", "휴"}


@dataclass(frozen=True)
class Morpheme:
    form: str
    tag: str
    start: int
    end: int
    sentence: int = 0

# 한글은 \\b에서 글자로 취급돼 "010-1234-5678로"처럼 조사가 붙으면 경계가 생기지 않는다.
# 그래서 앞뒤에 같은 종류의 글자(숫자·영문)가 있는지만 본다.
_SEP = r"[-–./\s)·]{0,3}"
_PART = r"\s?[-–./]?\s?"  # 번호를 나눠 쓴 기호 하나와 그 둘레 빈칸
_NOT_DATE = r"(?!(?:19|20)\d{2}\s?[-./년\s]\s?\d{1,2}(?!\d))"
_BANKS = r"(?:국민|신한|우리|하나|농협|기업|수협|새마을금고|신협|우체국|카카오뱅크|토스뱅크|케이뱅크|SC제일|대구|부산|광주|전북|경남|제주)(?:은행)?"
_BANK_NAMES = r"(?:[가-힣A-Z]{2,4}은행|농협|수협|새마을금고|신협|우체국|카카오뱅크|토스뱅크|케이뱅크)"
_DIGIT_WORDS = "공영일이삼사오육륙칠팔구"
# 길 이름과 번호. "회사로 30분", "강남대로 12번 출구"는 주소가 아니다.
_REGION = r"(?:[가-힣]{1,8}(?:특별자치시|특별자치도|특별시|광역시|시|도|군|구|읍|면|동|리)\s+)"
_ROAD = r"[가-힣0-9]{1,12}(?:로|길)\s?\d{1,4}(?:번길\s?\d{1,4})?(?:-\d{1,4})?"
_LOT = r"[가-힣]{1,6}(?:동|리)\s?\d{1,4}-\d{1,4}"
_UNIT = r"(?:\s?[,/]?\s?\d{1,4}동)?\s?[,/]?\s?\d{1,5}호"
_NOT_COUNT = r"(?!\d|-\d|\s?(?:분|시간|시|번\s?출구|번째|회|일|주|월|년|명|개|곳|군데|대|건|만|천|원|%|km|미터|차선))"
PII_PATTERNS: list[tuple[str, re.Pattern[str], str]] = [
    (
        "email",
        re.compile(r"(?<![A-Za-z0-9._%+-])[A-Za-z0-9._%+-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)*\.[A-Za-z]{2,}(?![A-Za-z0-9])"),
        "[EMAIL]",
    ),
    (
        "resident_id",
        re.compile(r"(?<!\d)\d{2}(?:0[1-9]|1[0-2])(?:0[1-9]|[12]\d|3[01])\s?[-–]?\s?[1-8](?:\d{6}|[*xX●]{6})(?!\d)"
                   # 번호라고 적었으면 날짜가 맞지 않거나 다른 기호로 나눴어도 가린다.
                   rf"|((?:주민|외국인)\s?(?:등록)?\s?번호[^\d\n]{{0,10}})\d{{6}}{_PART}\d(?:\d{{6}}|[*xX●]{{6}})(?!\d)"),
        r"\1[RESIDENT_ID]",
    ),
    (
        "employee_id",
        re.compile(
            r"(?<![A-Za-z0-9])(?:사번|직번|사원\s?번호|직원\s?번호|employee\s*id)(?:은|는|이|가|[:#\s-])*"
            rf"{_NOT_DATE}(?!\d{{4}}년)(?:[A-Za-z]{{1,6}}[\s/._-]{{1,2}}\d{{3,}}|[A-Za-z0-9][A-Za-z0-9-]{{3,}})(?![A-Za-z0-9-])",
            re.I,
        ),
        "[EMPLOYEE_ID]",
    ),
    (
        "account",
        re.compile(rf"(?:((?:계좌|통장)(?:\s?번호)?[^\d\n]{{0,15}})(?<!\d){_NOT_DATE}\d(?:{_PART}\d){{9,15}}"
                   rf"|({_BANKS}\s?(?:계좌)?\s?[:]?\s?)(?<!\d)\d(?:-?\d){{9,15}}"
                   rf"|({_BANK_NAMES}\s?)(?<!\d){_NOT_DATE}\d(?:\s?\d){{9,15}})(?!\d)"),
        r"\1\2\3[ACCOUNT]",
    ),
    (
        "phone",
        re.compile(rf"(?<!\d)(?:\+82{_SEP}\(?0?|\(?0)1[016789]{_SEP}\d{{3,4}}{_SEP}\d{{4}}(?!\d)"
                   rf"|(?:공일공|영일영){_SEP}[\d{_DIGIT_WORDS}]{{3,4}}{_SEP}[\d{_DIGIT_WORDS}]{{4}}(?!\d)"
                   r"|(?<![\d+])\+(?!82)[1-9]\d{0,2}(?:[-.\s()]{0,2}\d){7,12}(?!\d)"),
        "[PHONE]",
    ),
    (
        # 유선·인터넷 전화는 구분 기호가 두 번 있을 때만 가린다. 예산·날짜 숫자를 지우지 않기 위해서다.
        "phone",
        re.compile(r"(?<![\d.-])(?:\+82[-.\s]?\(?0?|\(?0)(?:2|3[1-3]|4[1-4]|5[1-5]|6[1-4]|70|50\d)[-.\s)]{1,2}\d{3,4}[-.\s]\d{4}(?!\d)"),
        "[PHONE]",
    ),
    (
        "phone",
        re.compile(r"((?:연락처|전화(?:\s?번호)?|휴대폰|핸드폰|팩스|tel|fax)[^\d\n]{0,10})(?<!\d)0\d{8,10}(?!\d)", re.I),
        r"\1[PHONE]",
    ),
    (
        "passport",
        re.compile(r"(여권(?:\s?번호)?[^A-Za-z0-9\n]{0,6})[A-Za-z]\s?-?\s?(?:\d{4}\s?\d{4}|\d{3}[A-Za-z]\d{4})(?![A-Za-z0-9])"),
        r"\1[PASSPORT]",
    ),
    (
        "driver_license",
        re.compile(r"(?<![\d-])\d{2}-\d{2}-\d{6}-\d{2}(?![\d-])|(?<=면허번호)[^\d\n]{0,4}\d{12}(?!\d)"),
        "[DRIVER_LICENSE]",
    ),
    (
        "card",
        re.compile(r"(?<![\d-])\d{4}([- ./])\d{4}\1\d{4}\1\d{4}(?![\d-])|(?<=카드번호)[^\d\n]{0,4}\d{15,16}(?!\d)"),
        "[CARD]",
    ),
    (
        "vehicle",
        re.compile(
            r"(?<!\d)\d{2,3}[가나다라마바사아자거너더러머버서어저고노도로모보소오조구누두루무부수우주하허호배]\d{4}(?![\d년월원명건개])"
            r"|(?<=차량번호)[^\d\n]{0,4}\d{2,3}[가-힣]\s?\d{4}(?!\d)"
            r"|((?:차량|자동차|승용차|번호판|오토바이|(?<![가-힣])차)[^\d\n]{0,12})(?<!\d)\d{2,3}"
            r"[가나다라마바사아자거너더러머버서어저고노도로모보소오조구누두루무부수우주하허호배]\s?-?\s?\d{4}(?!\d|\s?[년월원명건개대호])"
        ),
        r"\1[VEHICLE]",
    ),
    (
        "address",
        re.compile(
            rf"((?:주소|거주지|자택|본가|(?<![가-힣])집)[^\d\n]{{0,10}}?){_REGION}{{1,4}}(?:{_ROAD}|{_LOT})(?:{_UNIT})?{_NOT_COUNT}"
            rf"|(주소\s?[:：]\s?){_ROAD}(?:{_UNIT})?{_NOT_COUNT}"
            rf"|{_REGION}{{0,4}}{_ROAD}\s?[,/]?\s?\d{{1,4}}동\s?\d{{1,5}}호"
        ),
        r"\1\2[ADDRESS]",
    ),
    (
        "birth_date",
        re.compile(
            r"(생년월일[^\d\n]{0,5})(?:\d{4}|\d{2})[-./년\s]{0,3}\d{1,2}[-./월\s]{0,3}\d{1,2}일?(?!\d)"
            r"|(?<!\d)(?:\d{4}|\d{2})년\s?\d{1,2}월\s?\d{1,2}일\s?(?=생(?!산|활|성|각|기|방|일))"
        ),
        r"\1[BIRTH_DATE]",
    ),
    (
        "messenger_id",
        re.compile(r"((?:카톡|카카오톡|텔레그램|인스타(?:그램)?|라인)\s?(?:아이디|ID)[은는이가:\s]{0,4})[A-Za-z0-9][A-Za-z0-9_.-]{3,}", re.I),
        r"\1[MESSENGER_ID]",
    ),
]

PRIVACY_REVIEW_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    ("explicit_name_context", re.compile(r"(?:이름|성명)\s*[:：]")),
    ("explicit_address_context", re.compile(r"(?:주소|거주지)\s*[:：]")),
    ("national_id_context", re.compile(r"(?:주민등록번호|주민번호)")),
    ("financial_account_context", re.compile(r"(?:계좌번호|통장번호)")),
]


# 가림 표시([CARD], [VEHICLE] 등)가 주제 낱말이 되지 않게 토큰을 나누기 전에 지운다.
_PLACEHOLDER = re.compile("|".join(sorted({re.escape(mark) for _, _, replacement in PII_PATTERNS
                                           for mark in re.findall(r"\[[A-Z_]+\]", replacement)})), re.I)


def normalize_text(value: Any) -> str:
    text = "" if value is None else str(value)
    if isinstance(value, float) and value != value:
        return ""
    text = unicodedata.normalize("NFKC", text)
    text = re.sub(r"[\u200b\u200c\u200d\ufeff]", "", text)
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


# 내용이 없는 응답만 고른다. "회의실이 없음"처럼 무엇이 없는지 말한 응답은 의견으로 남긴다.
_NO_OPINION_PHRASE = re.compile(
    r"(?:(?:딱히|특별히|특별한|별다른|별도(?:의|로)?|별로|기타|추가|다른|아직(?:은|까지는?)?|현재(?:는|로서는)?|지금은|그냥|전혀|별)\s*)*"
    r"(?:(?:(?:의견|건의|특이|해당|요청|문의|전달|추가|할\s*말|하고\s*싶은\s*말|(?:건의|요청|전달|말씀)(?:할|드릴)|드릴|생각나는|떠오르는|바라는)\s*(?:의견|사항|점|내용|말씀|말|것|거|게|건)?|개선\s*(?:의견|사항|할\s*점|점))\s*(?:은|는|이|도)?\s*)?"
    r"없(?:음|습니다|읍니다|어요|다|네요|슴|음요|(?:는|은)\s*(?:것|거|듯)\s*(?:같습니다|같아요|같음|합니다|해요|함)?)"
)
_CLOSING = re.compile(r"(?:늘|항상|모두|정말|다들)?\s*(?:감사(?:합니다|해요|드립니다|드려요)|고맙습니다|수고(?:하세요|하십시오|하셨습니다|\s*많으(?:십니다|셨습니다))|"
                      r"고생(?:하셨습니다|하십니다|\s*많으(?:십니다|셨습니다))|이상입니다|여기까지(?:요|입니다|예요)?)")
# 답을 건너뛴다는 말("빈칸으로 둘게요", "이 문항은 패스합니다")과 영어 답
_SKIP_PHRASE = re.compile(
    r"(?:(?:이|그|이번|해당)?\s*(?:문항|항목|질문|칸|란|답변|응답|의견|주관식|기재|작성)\s*(?:은|는|을|를)?\s*)*(?:그냥\s*)?"
    r"(?:빈\s?칸|공란|무응답|미응답|생략|스킵|skip|패스|패쓰|pass|노\s?코멘트|no\s?comment)\s*(?:으로|로)?\s*(?:처리)?\s*"
    r"(?:할게요?|하겠습니다|둘게요?|두겠습니다|남기겠습니다|합니다|해\s?주세요|부탁드립니다|부탁드려요|이요|요|임|함|입니다)?"
    r"|(?:no|nope|not applicable|no (?:opinion|idea|answer|suggestions?|comments?)|nothing (?:to add|special|in particular)"
    r"|(?:i )?don'?t know|idk|not sure|i'?d rather not (?:answer|say))"
)
_SYMBOLS_ONLY = re.compile(r"[-./,·ㆍ~!?*_=+\s\u2026]+")
_NO_OPINION_TOKENS = {"x", "xx", "ㅡ", "\u1173", "패스", "pass", "노코멘트", "null", "nan", "#n/a", "nil", "모름", "모르겠습니다", "잘 모르겠습니다", "잘 모르겠어요",
                      "무응답", "응답 거부", "응답하지 않음", "생략", "nothing", "딱히", "딱히요", "글쎄", "음", "흠", "그냥",
                      "ㄴㄴ", "\u1102\u1102", "ㅁㄹ", "\u1106\u1105"}


# 답할 내용이 없다는 말에 쓰이는 낱말. 이 밖의 내용어("회의실", "답변해 줄 사람")가 하나라도 있으면 의견이다.
_ANSWER_NOUNS = {"의견", "건의", "제안", "제언", "요청", "문의", "질문", "말", "말씀", "얘기", "이야기", "답변", "응답", "답", "내용", "코멘트",
                 "소견", "특이", "특기", "의사", "해당", "생각"}
_ANSWER_ACTIONS = {"기재", "작성", "제출", "제시", "전달", "언급", "기입", "서술", "첨언", "정리", "기억"}
_ANSWER_VERBS = {"적", "쓰", "남기", "덧붙이", "보태", "드리", "전하", "떠오르", "바라", "꺼내", "올리"}
_HOLLOW_WORDS = {"사항", "것", "점", "바", "건", "듯", "추가", "기타", "별도", "따로", "별", "별다르", "달리", "딱", "딱히", "특별", "아직", "현재",
                 "지금", "이번", "번", "이", "그", "저", "나", "내", "제", "아무", "더", "더이상", "이상", "이외", "외", "전혀", "그냥", "그다지", "굳이",
                 "솔직히", "일단", "오늘", "당장", "문항", "항목", "주관식", "설문", "본인", "개인", "하", "되", "두", "있", "싶", "같", "잘", "칸", "란",
                 "처리", "부분", "오르", "뜨", "비우", "거", "이거", "이것", "그것", "보", "주", "원", "대하"}
_BARE_TRIGGERS = {"별", "딱", "딱히", "그다지", "특별", "아직", "현재", "지금", "그냥", "달리", "저", "나", "아무", "따로", "별도", "추가", "이상"}
_WILL_NOT = re.compile(r"겠|[을할갈둘낼쓸릴뛸울]\s?(?:게|께|래)|싶지\s?않|원(?:하지|치)\s?않")
_SKIPPED_TAGS = {"VCP", "SF", "SP", "SS", "SSO", "SSC", "SE", "SO", "SW", "XPN", "XSN", "XSV", "XSA", "XSM"}


def _declines_to_answer(text: str) -> bool:
    """"따로 적지 않겠습니다", "쓸 내용이 없어요"처럼 답할 것이 없다는 말뿐인지 형태소로 본다.

    내용어가 모두 위 목록에 있고 '없다', 생략, 넘어가겠다, 않겠다 가운데 하나로 끝날 때만 무응답으로 센다.
    "건의해도 답이 없다"처럼 절이 이어지거나 "문의에 응답하지 않는다"처럼 남의 일을 말하면 의견이다.
    """
    if len(text) > 40 or not tokenizer_source().startswith("kiwi"):
        return False
    tokens = analyze_morphemes(text)
    words: set[str] = set()
    known = _ANSWER_NOUNS | _ANSWER_ACTIONS | _HOLLOW_WORDS
    for index, token in enumerate(tokens):
        if token.tag == "EC" and token.form not in {"지", "어", "아", "고", "이", "게"}:
            return False
        if token.tag.startswith(("J", "E")) or token.tag in _SKIPPED_TAGS or (token.tag == "IC" and token.form != "글쎄"):
            continue
        if token.form == "적" and token.tag == "NNB" and "생각" in words:
            continue  # "생각해 본 적 없다"
        if token.form == "바라" and index + 1 < len(tokens) and tokens[index + 1].form == "\u11af":
            return False  # "더 바랄 것이 없다"는 만족한다는 뜻이다.
        predicate = token.form in {"없", "않", "안", "모르", "넘", "가", "건너뛰", "패스", "글쎄", "생략", "거부", "공란", "빈칸", "나"}
        verb = token.form in _ANSWER_VERBS and token.tag.startswith("V")
        if not (predicate or verb or token.form in known):
            return False
        words.add(token.form)
    past = any(token.form == "었" and token.tag == "EP" for token in tokens)
    # "내 의견에 응답하지 않는다", "문의에 답이 없다"는 답을 받지 못했다는 불만이다.
    asked = bool(words & {"문의", "질문", "요청", "건의", "제안"}) or any(
        token.form == "에" and token.tag == "JKB" and tokens[index - 1].form in _ANSWER_NOUNS
        for index, token in enumerate(tokens) if index)
    will_not = _WILL_NOT.search(text) is not None
    if "모르" in words:
        return not words & (_ANSWER_NOUNS | _ANSWER_ACTIONS)
    if "주" in words and not words & {"건너뛰", "넘"}:
        return False
    if "글쎄" in words:
        return len(words) == 1 or words <= {"글쎄", "잘", "딱히", "딱"}
    if words & {"생략", "거부", "공란", "빈칸"} or "무응답" in text:
        return not words & {"없", "않", "안"} and not past and not asked
    if words & {"건너뛰", "패스", "비우"} or {"넘", "가"} <= words:
        return will_not or "패스" in words or not past and "비우" not in words
    if "없" in words:
        if words & {"않", "안"}:
            return False
        if words & {"답", "답변", "응답"}:
            # "답변 없음"은 물어도 답을 못 받았다는 불만일 수 있다. "답변할 내용 없음"만 무응답이다.
            return bool(words & {"내용", "것", "말", "의견", "사항"})
        if words & (_ANSWER_NOUNS | _ANSWER_ACTIONS | _ANSWER_VERBS):
            return True
        return bool(words & _BARE_TRIGGERS)
    if words & {"않", "안"}:
        if "해당" in words or (words & {"떠오르", "오르", "생각", "기억"} and words & {"떠오르", "오르", "나"}):
            return True
        if {"생각", "안", "보"} <= words:
            return True
        refuses = will_not or (bool(words & {"제출", "기재", "작성", "응답"}) and not asked and not past)
        return refuses and bool(words & (_ANSWER_NOUNS | _ANSWER_ACTIONS | _ANSWER_VERBS))
    return False


def is_no_opinion(value: Any) -> bool:
    text = normalize_text(value).lower()
    # "없음\n해당 없음", "없습니다. 감사합니다."처럼 여러 토막이어도 내용이 없으면 무응답이다.
    pieces = [piece.strip() for piece in re.split(r"[\n.!?;,()]+", text) if piece.strip()]
    answers = [piece for piece in pieces if not _CLOSING.fullmatch(piece)]
    if answers and (len(pieces) > 1 or text.startswith("(")):
        return all(_is_empty_answer(piece) for piece in answers)
    return _is_empty_answer(text)


def _is_empty_answer(text: str) -> bool:
    text = re.sub(r"\s+", " ", text)
    text = text.strip(" .!?~。！")
    if " " in text and all(len(part) == 1 for part in text.split(" ")):
        text = text.replace(" ", "")  # "의 견 없 음"
    text = re.sub(r"업(?=[슴음어네습읍])", "없", text)
    text = re.sub(r"몰(?=[겠겟])", "모르", text).replace("모르겟", "모르겠")
    text = re.sub(r"^없(?:어용|어여|어염|슴다|슴돠|음요|당|지요|죠|는데요?)$", "없어요", text)
    return (
        text in NO_OPINION_VALUES
        or text in _NO_OPINION_TOKENS
        or text == "0"
        or _SYMBOLS_ONLY.fullmatch(text) is not None
        or _NO_OPINION_PHRASE.fullmatch(text) is not None
        or _SKIP_PHRASE.fullmatch(text) is not None
        or _declines_to_answer(text)
    )


def mask_pii(text: str) -> tuple[str, list[str]]:
    found: list[str] = []
    masked = text
    for name, pattern, replacement in PII_PATTERNS:
        if pattern.search(masked):
            if name not in found:
                found.append(name)
            masked = pattern.sub(replacement, masked)
    return masked, found


def _mask_value(value: Any) -> Any:
    # 엑셀에서 숫자로 저장된 주민번호·전화번호도 검사한다. 걸리지 않으면 원래 값을 그대로 둔다.
    if value is None or isinstance(value, bool):
        return value
    text = f"{value:.0f}" if isinstance(value, float) and value.is_integer() else str(value)
    masked, found = mask_pii(text)
    return masked if found else value


def detect_privacy_review_flags(text: str) -> list[str]:
    """Flag explicit high-risk contexts without broadly masking normal prose."""

    return [name for name, pattern in PRIVACY_REVIEW_PATTERNS if pattern.search(text)]


def preprocess_documents(
    rows: list[dict[str, Any]],
    text_column: str,
    metadata_columns: list[str] | None = None,
    source_rows: list[int] | None = None,
) -> list[TextDocument]:
    metadata_columns = metadata_columns or []
    documents: list[TextDocument] = []
    for idx, row in enumerate(rows, start=1):
        original = normalize_text(row.get(text_column))
        no_opinion = is_no_opinion(original)
        redacted, pii_found = mask_pii(original)
        privacy_review_flags = detect_privacy_review_flags(original)
        metadata = {col: _mask_value(row.get(col)) for col in metadata_columns if col in row}
        if original == "" and not no_opinion:
            no_opinion = True
        documents.append(
            TextDocument(
                id=new_id("doc"),
                row_index=idx,
                text_column=text_column,
                original_text=original,
                redacted_text=redacted,
                metadata=metadata,
                is_no_opinion=no_opinion,
                pii_found=pii_found,
                privacy_review_flags=privacy_review_flags,
                source_row=source_rows[idx - 1] if source_rows and idx <= len(source_rows) else None,
            )
        )
    return documents


def valid_documents(documents: list[TextDocument]) -> list[TextDocument]:
    return [doc for doc in documents if not doc.is_no_opinion and doc.redacted_text]


def tokenize_keywords(text: str) -> list[str]:
    return list(_topic_words(text))


def forget_texts() -> None:
    """메모리에 남은 응답 문장을 지운다. 원본이나 분석을 지울 때 함께 부른다."""
    _topic_words.cache_clear()
    analyze_morphemes.cache_clear()


@lru_cache(maxsize=32768)
def _topic_words(text: str) -> tuple[str, ...]:
    """주제 낱말. 벡터화, 단어 수 세기, 진단이 같은 응답을 다시 부르므로 낱말만 따로 기억한다.

    형태소 전체를 담는 analyze_morphemes는 4,096건만 기억해, 응답이 그보다 많으면 부를 때마다 다시 분석했다.
    """
    # Topic vocabulary describes subjects. Sentiment uses the full POS stream
    # separately so adjectives and negation do not disappear from its input.
    cleaned_text = _URL.sub(" ", _PLACEHOLDER.sub(" ", normalize_text(text)))
    tokens = [token.form for token in analyze_morphemes(cleaned_text)
              if token.tag in {"NNG", "NNP", "SL", "XR", "UNKNOWN"}]
    cleaned: list[str] = []
    for token in tokens:
        normalized = normalize_text(token).lower()
        if normalized in STOPWORDS:
            continue
        if normalized.isdigit():
            continue
        if len(normalized) < 2 and normalized not in _SINGLE_NOUNS:
            continue
        cleaned.append(normalized)
    return tuple(cleaned)


def tokenizer_source() -> str:
    return _get_tokenizer_backend()[0]


def _get_tokenizer_backend() -> tuple[str, Any | None]:
    with _TOKENIZER_LOCK:
        return _initialize_tokenizer()


def _initialize_tokenizer() -> tuple[str, Any | None]:
    global _TOKENIZER_BACKEND, _TOKENIZER_SOURCE
    if _TOKENIZER_SOURCE:
        return _TOKENIZER_SOURCE, _TOKENIZER_BACKEND
    try:
        from kiwipiepy import Kiwi  # type: ignore

        _TOKENIZER_BACKEND = Kiwi(num_workers=2)
        _TOKENIZER_SOURCE = "kiwi_noun_extractor"
        return _TOKENIZER_SOURCE, _TOKENIZER_BACKEND
    except Exception:
        pass
    try:
        from konlpy.tag import Okt  # type: ignore

        _TOKENIZER_BACKEND = Okt()
        _TOKENIZER_SOURCE = "konlpy_okt_noun_extractor"
        return _TOKENIZER_SOURCE, _TOKENIZER_BACKEND
    except Exception:
        _TOKENIZER_BACKEND = None
        _TOKENIZER_SOURCE = "regex_keyword_fallback"
        return _TOKENIZER_SOURCE, _TOKENIZER_BACKEND


# '찾기 편해요'의 '편해'를 명사로 푸는 모델이 있다. 어간과 끝말로 되돌린다.
_NOUN_LIKE_PREDICATES = {"편해": ("편", "어"), "편하네": ("편", "네"), "심해": ("심", "어")}


def _settle_kiwi(tokens: list[Morpheme]) -> list[Morpheme]:
    """형태소 모델의 버전마다 다르게 푸는 네 가지를 한 모양으로 맞춘다. 감정 사전과 응답에 똑같이 적용한다."""
    settled: list[Morpheme] = []
    for index, token in enumerate(tokens):
        before = settled[-1] if settled else None
        after = tokens[index + 1] if index + 1 < len(tokens) else None
        attached = before is not None and before.end >= token.start and before.sentence == token.sentence
        if token.tag == "EC" and token.form in {"음", "ᆷ"}:  # "어려움 없이"
            token = replace(token, tag="ETN")
        elif attached and token.tag == "XSA" and token.form == "롭" and before.tag == "XR":  # "번거롭지만"
            token = replace(settled.pop(), form=before.form + "롭", tag="VA", end=token.end)
        elif (attached and token.tag == "NNB" and token.form == "데" and before.tag == "ETM" and before.form in {"ᆫ", "은", "는"}
              and not (after is not None and after.tag.startswith("J"))):  # "빠른데 불친절해요"
            token = replace(settled.pop(), form=before.form + "데", tag="EC", end=token.end)
        elif (token.tag in {"NNG", "NNP"} and token.form in _NOUN_LIKE_PREDICATES
              and after is not None and after.form in {"요", "이"} and after.start <= token.end):
            stem, ending = _NOUN_LIKE_PREDICATES[token.form]
            middle = token.start + len(stem)
            settled += [replace(token, form=stem, tag="XR", end=middle), replace(token, form="하", tag="XSA", start=middle)]
            token = replace(token, form=ending, tag="EF", start=middle)
        settled.append(token)
    return settled


@lru_cache(maxsize=4096)
def analyze_morphemes(text: str) -> tuple[Morpheme, ...]:
    """Immutable POS/lemma stream; offsets refer to the normalized input.

    A bounded in-process cache shares expensive Korean parsing across model
    candidates. No raw text or cache is written to disk.
    """
    text = normalize_text(text)
    source, backend = _get_tokenizer_backend()
    if source.startswith("kiwi"):
        return tuple(_settle_kiwi([Morpheme(str(t.form).lower(), str(t.tag).split("-")[0],
                                            int(t.start), int(t.start + t.len), int(t.sent_position))
                                   for t in backend.tokenize(text, normalize_coda=True, split_complex=True)]))
    if source.startswith("konlpy_okt"):
        # Okt does not provide reliable character spans; use the conservative
        # lexical fallback for sentiment and preserve its noun extraction.
        nouns = set(backend.nouns(text))
    else:
        nouns = set()
    return tuple(Morpheme(m.group().lower(), "NNG" if m.group() in nouns else "UNKNOWN",
                          m.start(), m.end())
                 for m in re.finditer(r"[가-힣A-Za-z]+|[.!?;\n]", text))


def preprocessing_diagnostics(documents: list[TextDocument]) -> dict[str, Any]:
    valid = valid_documents(documents)
    counts = [len(tokenize_keywords(doc.redacted_text)) for doc in valid]
    versions = {}
    for package in ("kiwipiepy", "kiwipiepy_model", "scikit-learn", "numpy"):
        try:
            versions[package] = version(package)
        except PackageNotFoundError:
            versions[package] = "unavailable"
    return {
        "library_versions": versions,
        "tokenizer": tokenizer_source(),
        "normalization": "NFKC, zero-width removal, whitespace, Kiwi normalize_coda + split_complex",
        "topic_pos": ["NNG", "NNP", "SL", "XR"],
        "sentiment_pos": "full morphology with negation and clause boundaries",
        "input_count": len(documents),
        "no_opinion_count": len(documents) - len(valid),
        "empty_topic_vocabulary_count": sum(count == 0 for count in counts),
        "duplicate_response_count": len(valid) - len({doc.redacted_text for doc in valid}),
        "topic_token_count": sum(counts),
        "degraded": not tokenizer_source().startswith("kiwi"),
    }
def _kiwi_nouns(kiwi: Any, text: str) -> list[str]:
    nouns: list[str] = []
    for token in kiwi.tokenize(normalize_text(text)):
        if str(getattr(token, "tag", "")).startswith("N"):
            nouns.append(str(getattr(token, "form", "")))
    return nouns


def _okt_nouns(okt: Any, text: str) -> list[str]:
    return [str(noun) for noun in okt.nouns(normalize_text(text))]
