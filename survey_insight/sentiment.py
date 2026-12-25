from __future__ import annotations

import csv
import hashlib
import math
import re
from collections import Counter
from dataclasses import asdict, dataclass
from functools import lru_cache
from importlib.resources import files
from typing import Any, Iterable, Mapping, Sequence

from .preprocessing import Morpheme, analyze_morphemes, normalize_text, tokenizer_source
from .models import TextDocument
from .sentiment_phrases import (
    clause_end as _clause_end, is_request as _is_request, match_phrase, quantity_after, unrealized,
)

POLARITY_LABELS = ("positive", "neutral", "negative", "mixed")
LEXICON_VERSION = "1.1.0"
RULES_VERSION = "1.2.0"
SENTIMENT_METHOD = "korean_morph_lexicon_v1"


@dataclass(frozen=True)
class SentimentEvidence:
    term: str
    text: str
    start: int
    end: int
    weight: float
    negated: bool
    kind: str
    modifiers: tuple[str, ...] = ()


@dataclass(frozen=True)
class SentimentResult:
    text: str
    polarity_label: str
    polarity_score: float
    urgency_score: float
    evidence_terms: tuple[str, ...]
    source: str = SENTIMENT_METHOD
    evidence_spans: tuple[SentimentEvidence, ...] = ()
    evidence_status: str = "no_match"
    lexicon_version: str = LEXICON_VERSION
    needs_review: bool = False
    review_reasons: tuple[str, ...] = ()
    rules_version: str = RULES_VERSION


@dataclass(frozen=True)
class TopicSentimentAggregate:
    count: int
    average_polarity_score: float
    average_urgency_score: float
    dominant_label: str
    label_counts: dict[str, int]
    evidence_terms: tuple[str, ...]
    source: str = SENTIMENT_METHOD
    evidence_coverage: float = 0.0
    review_count: int = 0
    no_evidence_count: int = 0
    unknown_count: int = 0


@dataclass(frozen=True)
class LexiconEntry:
    term: str
    polarity: float
    urgency: float
    kind: str
    aliases: tuple[str, ...]


@lru_cache(maxsize=1)
def load_sentiment_lexicon() -> tuple[LexiconEntry, ...]:
    """Load the bundled dictionary; malformed data fails explicitly."""
    path = files("survey_insight").joinpath("data/sentiment_ko.tsv")
    with path.open("r", encoding="utf-8") as handle:
        rows = list(csv.DictReader(handle, delimiter="\t"))
    entries: list[LexiconEntry] = []
    seen: set[str] = set()
    for row in rows:
        term = row["term"].strip()
        polarity, urgency = float(row["polarity"]), float(row["urgency"])
        if not term or term in seen or not -1 <= polarity <= 1 or not 0 <= urgency <= 1:
            raise ValueError("Invalid bundled sentiment dictionary entry")
        if row["kind"] not in {"polarity", "urgency", "request"}:
            raise ValueError("Invalid sentiment dictionary kind")
        seen.add(term)
        entries.append(LexiconEntry(term, polarity, urgency, row["kind"],
                                    tuple(filter(None, row["aliases"].split("|")))))
    return tuple(entries)


def sentiment_lexicon_info() -> dict[str, Any]:
    content = files("survey_insight").joinpath("data/sentiment_ko.tsv").read_bytes()
    return {
        "name": "Survey Insight Korean survey lexicon", "version": LEXICON_VERSION,
        "rules_version": RULES_VERSION,
        "entry_count": len(load_sentiment_lexicon()),
        "sha256": hashlib.sha256(content).hexdigest(), "source": "project_authored",
        "method": SENTIMENT_METHOD if tokenizer_source().startswith("kiwi") else "korean_surface_lexicon_fallback",
        "score_type": "rule_weight_not_probability",
    }


@lru_cache(maxsize=4)
def _compiled_lexicon(backend_source: str) -> dict[str, list[tuple[tuple[str, ...], LexiconEntry]]]:
    index: dict[str, list[tuple[tuple[str, ...], LexiconEntry]]] = {}
    for entry in load_sentiment_lexicon():
        phrases = {entry.term, *entry.aliases}
        if len(entry.term) >= 2 and not entry.term.endswith("다"):
            phrases.add(entry.term + "하다")
        sequences: set[tuple[str, ...]] = set()
        for phrase in sorted(phrases):
            tokens = list(analyze_morphemes(phrase))
            # Citation-form 다 may be tagged EC or EF depending on context
            # and Kiwi model version. Both must reduce to the same stem.
            while tokens and tokens[-1].tag in {"EF", "EC", "EP", "XSA", "XSV", "VCP"}:
                tokens.pop()
            # 표제어만 따로 풀면 "과다"가 '과'+'이다', "세심"이 '세 시'로 쪼개져 "작년과", "세 시에"까지 걸린다.
            # 관형사·의존명사·조사로 시작하는 풀이와 한 글자 명사는 버린다.
            if not tokens or tokens[0].tag in {"MM", "NNB", "NP", "NR"} or tokens[0].tag.startswith(("J", "E")):
                continue
            if len(tokens) == 1 and len(tokens[0].form) == 1 and tokens[0].tag not in {"VA", "VV", "VX", "XR", "UNKNOWN"}:
                continue
            # 새 형태소 모델은 "세심"을 '세'로 줄이기도 한다. 표제어보다 짧아진 한 글자는 딴 낱말이다.
            if len(tokens) == 1 and len(tokens[0].form) == 1 and len(re.sub(r"하?다$|하$", "", phrase)) > 1:
                continue
            # "원만"이 '원'+'만'으로 풀리면 "5천 원만"까지 걸린다.
            if " " not in phrase and any(token.tag.startswith("J") for token in tokens):
                continue
            signature = tuple(token.form for token in tokens)
            if signature not in sequences:
                sequences.add(signature)
                index.setdefault(signature[0], []).append((signature, entry))
    for options in index.values():
        options.sort(key=lambda item: (-len(item[0]), -len(item[1].term), item[1].term))
    return index


def _following_clause(tokens: Sequence[Morpheme], start: int, end: int) -> list[Morpheme]:
    """A bounded clause window, including complements but never a new sentence.

    다고 is traversed only for the sentiment's reported proposition. Other
    coordinating/contrastive endings continue to close the window.
    """
    following: list[Morpheme] = []
    relative_clause = False
    for token in tokens[end:min(len(tokens), end + 24)]:
        if token.sentence != tokens[start].sentence:
            break
        following.append(token)
        relative_clause = relative_clause or token.tag == "ETM"
        if relative_clause and token.tag == "JKB":
            break
        if _clause_end(token) and token.form not in {"다고", "라고"}:
            break
    return following


def _is_wish(tokens: Sequence[Morpheme], start: int, end: int, following: Sequence[Morpheme]) -> bool:
    """"공정한 평가가 필요하다", "안전한 환경을 만들어야 한다"는 겪은 일이 아니라 바라는 일이다."""
    if any(token.tag == "EC" and token.form in {"어야", "아야", "여야", "야"} for token in following):
        return True
    needed = next((index for index, token in enumerate(following) if token.form == "필요"), None)
    if needed is None:
        return False
    # "필요한 때 열렸다"처럼 다른 말을 꾸미면 바람이 아니다. "도움이 필요한 직원"은 도움을 받은 일이 아니다.
    describes = any(token.tag == "ETM" for token in following[needed + 1:needed + 3])
    return not describes or needed <= 1


# "스트레스 관리 프로그램", "괴롭힘 예방 교육"은 겪은 일이 아니라 제도 이름이다.
_PROGRAM_WORDS = {"예방", "관리", "대응", "교육", "상담", "신고", "방지", "진단", "조정", "대처", "센터", "심의", "검사", "측정"}
_PROGRAM_TERMS = {"스트레스", "괴롭힘", "갑질", "폭언", "성희롱", "욕설", "갈등", "차별", "위험", "피해", "피로", "소음", "과로", "번아웃", "소진"}


def _neutral_mention(entry: LexiconEntry, before: Sequence[Morpheme], after: Sequence[Morpheme], tail: str) -> bool:
    """Exclude unambiguous subject names, without treating all nouns as neutral."""
    first = after[0].form if after else ""
    first_tag = after[0].tag if after else ""
    previous = before[-1].form if before else ""
    if entry.term == "안전" and first_tag == "NNG":
        return True
    if entry.term in _PROGRAM_TERMS and first in _PROGRAM_WORDS:
        return True
    if entry.term == "위험" and first == "성" and len(after) > 1 and after[1].form == "평가":
        return True
    # "감사 부서", "종합감사를 받다"의 감사는 고마움이 아니라 검사다.
    if entry.term == "감사" and (first in {"자료", "결과", "보고서", "보고", "일정", "계획", "대상", "담당", "담당자", "부서", "지적", "준비",
                                        "기간", "대비", "기관", "업무", "의견", "실", "관", "때문", "위원", "위원회", "사항", "처분"}
                                  or previous in {"내부", "외부", "종합", "국정", "자체", "특정", "정기", "회계", "일상", "복무"}):
        return True
    if entry.term == "추천" and (first_tag == "NNG" or previous in {"승진", "부서장", "기관장", "포상", "표창", "후보"}):
        return True
    if entry.term == "유연" and first in {"근무", "근로", "출퇴근"}:
        return True
    if entry.term == "노후" and first in {"준비", "대비", "보장", "생활", "자금", "설계", "연금", "소득"}:
        return True
    # "빠른 시일 안에"는 처리 속도를 칭찬하는 말이 아니다.
    if entry.term == "빠르" and first_tag == "ETM" and len(after) > 1 and after[1].form in {"시일", "시간", "시기", "편", "분"}:
        return True
    if entry.term == "문제" and first in {"풀이", "정답", "출제", "유형", "번호"}:
        return True
    return bool(re.match(r"\s*(?:사항|여부|정도|도|사례|요인)\s*(?:을|를|에|의)?\s*"
                         r"(?:조사|확인|설문|측정|분석)", tail))


def _context(tokens: Sequence[Morpheme], start: int, end: int) -> tuple[list[Morpheme], list[Morpheme]]:
    before: list[Morpheme] = []
    for token in reversed(tokens[max(0, start - 4):start]):
        if _clause_end(token) or token.sentence != tokens[start].sentence:
            break
        before.insert(0, token)
    after: list[Morpheme] = []
    relative_clause = False
    reported_clause = False
    relative_subject_closed = False
    for token in tokens[end:min(len(tokens), end + 18)]:
        if token.sentence != tokens[start].sentence:
            break
        after.append(token)
        relative_clause = relative_clause or token.tag == "ETM"
        reported_clause = reported_clause or token.form in {"다고", "라고"}
        if relative_clause and not reported_clause:
            if relative_subject_closed and (
                (token.tag in {"NNG", "NNP"} and token.form not in {"해결", "해소"})
                or (token.tag in {"VA", "VV"} and token.form not in {"없", "아니", "있", "않", "못하", "못"})
            ):
                break
            relative_subject_closed = relative_subject_closed or token.tag in {"JKS", "JX"}
        if relative_clause and token.tag == "JKB":
            break
        if _clause_end(token) and token.form not in {"다고", "라고"}:
            break
        if (token.tag in {"NNG", "NNP"} and token.form not in {"해결", "해소"}
                and not relative_clause and not (reported_clause and token.form in {"생각", "판단", "평가", "말", "단정"})):
            break
    return before, after


def _best_possible(tokens: Sequence[Morpheme], start: int, end: int) -> bool:
    """"이보다 더 좋을 수 없다"는 좋다는 말을 부정하지 않는다."""
    if not any(token.form == "보다" and token.tag == "JKB" and token.sentence == tokens[start].sentence
               for token in tokens[max(0, start - 4):start]):
        return False
    rest = [token.form for token in tokens[end:end + 6] if not token.tag.startswith("J")]
    if rest[:1] == ["하"]:
        rest = rest[1:]
    return len(rest) >= 3 and rest[0] in {"\u11af", "을"} and rest[1:3] == ["수", "없"]


def _adjust_match(text: str, tokens: Sequence[Morpheme], start: int, end: int,
                  entry: LexiconEntry) -> tuple[SentimentEvidence, float] | None:
    before, after = _context(tokens, start, end)
    following = _following_clause(tokens, start, end)
    # 별로 is a polarity term in "별로예요", but an adverb modifying
    # the following predicate in "별로 좋지 않다". Do not count both.
    if entry.term == "별로" and tokens[start].tag == "MAG" and any(
        token.tag in {"VA", "VV", "XR", "NNG"} for token in after
    ):
        return None
    # Do not count 만족 inside 불만족 as a separate positive observation.
    if start and tokens[start - 1].tag == "XPN" and tokens[start - 1].end == tokens[start].start:
        return None
    tail = text[tokens[end - 1].end:tokens[end - 1].end + 32]
    if _neutral_mention(entry, before, following, tail):
        return None
    # 지침 (guideline) is a noun homograph of the nominalized verb 지치다.
    if entry.term == "지치다" and tokens[start].form == "지침" and tokens[start].tag == "NNG":
        return None
    pre_negations = [t for index, t in enumerate(before)
                     if t.form in {"안", "못"} and t.tag in {"MAG", "VX"}
                     and all(later.tag == "MAG" for later in before[index + 1:])
                     # "말도 안 되게 유익한": 기계에 따라 '되게'가 부사로 풀리지만 '안 되게'는 부정이 아니다.
                     and not (index + 1 < len(before) and before[index + 1].form == "되게")]
    post_negations = [t for t in after if (t.form in {"안", "않", "못하", "못"} and t.tag in {"VX", "VV", "MAG"})
                      or (t.form == "아니" and t.tag == "VCN") or (t.form == "없" and t.tag == "VA")
                      or (t.form == "없이" and t.tag == "MAG")]
    negations = pre_negations + post_negations
    best_possible = _best_possible(tokens, start, end)
    if best_possible:
        negations = []
    resolution = [t for t in after if t.form in {"해결", "해소"}]
    # "불편한 점이 줄었다", "도움이 적었다"는 그 감정이 줄었다는 말이라 뜻이 뒤집힌다.
    quantity = quantity_after(tokens, end - 1)
    if quantity is not None and unrealized(tokens, quantity[2] - 1):
        quantity = None
    if quantity is not None:
        covered = tokens[quantity[2] - 1].end
        negations = [t for t in negations if t.start < tokens[start].start or t.end > covered]
    # A requested resolution is not an accomplished positive experience.
    if entry.polarity < 0 and resolution and not _is_request(following):
        resolution_start = next(i for i, token in enumerate(following) if token.form in {"해결", "해소"})
        resolution_tail = following[resolution_start + 1:]
        if (resolution_tail and resolution_tail[0].form in {"하", "되"}
                and resolution_tail[0].tag in {"VV", "XSV"}
                and not any(t.form in {"필요", "겠", "예정", "계획", "어야", "아야", "여야"} for t in resolution_tail)):
            negations += resolution
    modifiers: list[str] = []
    indirect_denial: list[Morpheme] = []
    weight, urgency = entry.polarity, entry.urgency
    if negations:
        weight *= (-0.75) ** len(negations)
        urgency = 0.0
        modifiers.append("negation" if len(negations) == 1 else "double_negation")
    if quantity is not None and (quantity[0] == "less") != quantity[1]:
        weight *= -0.75
        urgency = 0.0
        modifiers.append("decrease" if quantity[0] == "less" else "negation")
    # "좋기는커녕", "도움은커녕"
    if any(t.form.endswith("커녕") for t in tokens[end:end + 3]):
        weight *= -0.75
        modifiers.append("far_from")
    if any(t.form in {"다고", "라고"} for t in after):
        modifiers.append("reported_proposition")
        # '좋다고 보기 어렵다' denies the judgment; 어렵다 remains its own
        # negative evidence rather than being counted as a positive judgment.
        if any(t.form == "어렵" for t in after) and not negations:
            weight *= -0.75
            indirect_denial = [token for token in after if token.form == "어렵"]
            modifiers.append("indirect_negation")
    intensity = [t.form for t in before if t.tag == "MAG"]
    if best_possible or any(form in {"매우", "정말", "너무", "아주", "전혀", "정말로"} for form in intensity):
        weight *= 1.25
        modifiers.append("intensifier")
    elif any(form in {"조금", "다소", "약간"} for form in intensity):
        weight *= 0.65
        modifiers.append("diminisher")
    if any(t.form in {"으면", "면", "다면", "겠"} for t in after):
        weight = 0.0
        urgency = 0.0
        modifiers.append("hypothetical")
    if entry.polarity > 0 and (_is_request(following) or _is_wish(tokens, start, end, following)):
        weight = 0.0
        urgency = 0.0
        modifiers.append("desired_state")
    span_start = min([tokens[start].start, *[t.start for t in pre_negations]])
    if best_possible:
        indirect_denial = [t for t in after if t.form == "없"][:1]
    span_end = max([tokens[end - 1].end, *[t.end for t in negations + indirect_denial],
                    *([tokens[quantity[2] - 1].end] if quantity is not None else [])])
    return SentimentEvidence(entry.term, text[span_start:span_end], span_start, span_end,
                             round(max(-1.0, min(1.0, weight)), 3), bool(negations),
                             entry.kind, tuple(modifiers)), urgency


def _morph_matches(text: str) -> list[tuple[SentimentEvidence, float]]:
    tokens = analyze_morphemes(text)
    index = _compiled_lexicon(tokenizer_source())
    forms = tuple(t.form for t in tokens)
    matches: list[tuple[SentimentEvidence, float]] = []
    position = 0
    while position < len(tokens):
        last = matches[-1][0] if matches else None
        phrase = match_phrase(tokens, position, last.end if last else -1, _follows_negative(tokens, position, last))
        for signature, entry in index.get(forms[position], []):
            end = position + len(signature)
            if forms[position:end] != signature:
                continue
            # "개선이 안 된다"는 '개선' 요청이 아니라 안 되고 있다는 불만이다.
            if entry.kind == "request" and phrase is not None:
                continue
            # In '나쁘다고 보기 어렵다', 어렵다 negates the reported
            # judgment; it is not a second independent negative experience.
            if (entry.term == "어렵" and matches
                    and "indirect_negation" in matches[-1][0].modifiers
                    and matches[-1][0].end >= tokens[position].end):
                position = end
                break
            adjusted = _adjust_match(text, tokens, position, end, entry)
            if adjusted is not None:
                matches.append(adjusted)
            position = end
            break
        else:
            if phrase is None:
                position += 1
                continue
            start, end = tokens[phrase.start].start, tokens[phrase.end - 1].end
            matches.append((SentimentEvidence(phrase.term, text[start:end], start, end, phrase.weight,
                                              phrase.negated, "polarity", (phrase.modifier,)),
                            0.1 if phrase.weight < 0 else 0.0))
            position = max(phrase.next, position + 1)
    return matches


def _follows_negative(tokens: Sequence[Morpheme], position: int, last: SentimentEvidence | None) -> bool:
    """같은 절에서 바로 앞에 부정 감정이 나왔는지. "불편을 잘 참는다"의 '잘'은 칭찬이 아니다."""
    if last is None or last.weight >= 0:
        return False
    return not any(_clause_end(token) or token.sentence != tokens[position].sentence
                   for token in tokens[:position] if token.start >= last.end)


def _surface_matches(text: str) -> list[tuple[SentimentEvidence, float]]:
    """Conservative degraded path, explicitly labelled and requiring review."""
    found: list[tuple[int, int, LexiconEntry]] = []
    for entry in load_sentiment_lexicon():
        for phrase in {entry.term, *entry.aliases}:
            for match in re.finditer(r"(?<![가-힣A-Za-z])" + re.escape(phrase.removesuffix("다")), text):
                found.append((match.start(), match.end(), entry))
    selected: list[tuple[SentimentEvidence, float]] = []
    last_end = -1
    for start, end, entry in sorted(found, key=lambda x: (x[0], -(x[1] - x[0]))):
        if start < last_end:
            continue
        last_end = end
        tail = re.split(r"[.!?;,\n]|지만|는데|하고|이고", text[end:end + 18])[0]
        negated = bool(re.search(r"(?:지\s*않|지\s*못|없|아니)", tail)
                       or re.search(r"(?:안|못)\s*$", text[max(0, start - 4):start]))
        selected.append((SentimentEvidence(entry.term, text[start:end], start, end,
                                            entry.polarity * (-0.75 if negated else 1),
                                            negated, entry.kind, ("surface_fallback",)),
                         0.0 if negated else entry.urgency))
    return selected


def _has_possible_irony(text: str, spans: Sequence[SentimentEvidence]) -> bool:
    """Flag a negative experience followed by an ironic positive cue locally."""
    for cue in re.finditer(r"(?:참|정말|아주)\s*(?:좋|감사)", text):
        sentence_start = max(text.rfind(mark, 0, cue.start()) for mark in ".!?。！？") + 1
        for evidence in spans:
            if evidence.weight >= 0 or not sentence_start <= evidence.start < cue.start():
                continue
            if not re.search(r"지만|반면|다만", text[evidence.end:cue.start()]):
                return True
    return False


@lru_cache(maxsize=4096)
def analyze_text_sentiment(text: str) -> SentimentResult:
    """Explainable Korean polarity rules; scores are not confidence estimates."""
    normalized = normalize_text(text)
    degraded = not tokenizer_source().startswith("kiwi")
    matches = _surface_matches(normalized) if degraded else _morph_matches(normalized)
    positive = sum(e.weight for e, _ in matches if e.weight > 0)
    negative = -sum(e.weight for e, _ in matches if e.weight < 0)
    score = round(math.tanh((positive - negative) / 1.5), 3)
    if positive >= 0.15 and negative >= 0.15:
        label = "mixed"
    elif score >= 0.10:
        label = "positive"
    elif score <= -0.10:
        label = "negative"
    else:
        label = "neutral"
    spans = tuple(e for e, _ in matches)
    status = "matched" if positive or negative else ("request_only" if matches else "no_match")
    quoted_judgment = bool(re.search(r"(?:다는|라는)\s*(?:말|의견|평가|주장)|(?:다고|라고)\s*(?:하|말)|[\"“”'‘’]", normalized))
    uncertain_judgment = bool(re.search(r"모르겠|[?？]", normalized))
    # Contradictory polarity in a clause containing an irony cue deserves a
    # human check; the dictionary cannot establish sarcasm from tone alone.
    possible_irony = positive > 0 and negative > 0 and _has_possible_irony(normalized, spans)
    review_reasons = tuple(reason for reason, applies in (
        ("degraded_tokenizer", degraded), ("quoted_judgment", quoted_judgment),
        ("uncertain_or_question", uncertain_judgment), ("possible_irony", possible_irony),
        ("no_dictionary_evidence", status == "no_match"),
        ("hypothetical", any("hypothetical" in evidence.modifiers for evidence in spans)),
        ("desired_state", any("desired_state" in evidence.modifiers for evidence in spans)),
        ("reported_proposition", any("reported_proposition" in evidence.modifiers for evidence in spans)),
    ) if applies)
    return SentimentResult(
        text=text, polarity_label=label, polarity_score=score,
        urgency_score=_combined_urgency(u for _, u in matches),
        evidence_terms=tuple(dict.fromkeys(e.term for e in spans)),
        source="korean_surface_lexicon_fallback" if degraded else SENTIMENT_METHOD,
        evidence_spans=spans, evidence_status=status,
        needs_review=bool(review_reasons), review_reasons=review_reasons,
    )


def analyze_sentiment(text: str) -> SentimentResult:
    return analyze_text_sentiment(text)


def sentiment_payload(result: SentimentResult) -> dict[str, Any]:
    payload = asdict(result)
    payload.pop("text")
    return payload


def aggregate_topic_sentiment(texts: Sequence[str]) -> TopicSentimentAggregate:
    return _aggregate_payloads([sentiment_payload(analyze_text_sentiment(text)) for text in texts])


def aggregate_document_sentiment(documents: Sequence[TextDocument]) -> TopicSentimentAggregate:
    """Reuse each response's persisted analysis across candidates and edits."""
    for document in documents:
        if not document.sentiment:
            document.sentiment = sentiment_payload(analyze_text_sentiment(document.redacted_text))
    return _aggregate_payloads([document.sentiment for document in documents])


# 감정을 다시 볼 까닭. 화면과 보고서에서 같은 이름을 쓴다.
REVIEW_REASON_KO = {
    "degraded_tokenizer": "형태소 대체 분석", "quoted_judgment": "인용된 평가", "uncertain_or_question": "의문·판단 유보",
    "possible_irony": "반어 가능성", "no_dictionary_evidence": "감정 낱말 없음", "hypothetical": "가정·조건 표현",
    "desired_state": "희망·요청 상태", "reported_proposition": "간접화법 평가",
}


def only_lacks_evidence(payload: Mapping[str, Any]) -> bool:
    """감정 낱말이 없다는 것 말고는 다시 볼 까닭이 없는 응답. "교육 과정을 늘려 주세요"가 그렇다."""
    return list(payload.get("review_reasons") or ()) == ["no_dictionary_evidence"]


def is_unknown(payload: Mapping[str, Any]) -> bool:
    """감정 낱말이 없어 긍정·부정을 가르지 못한 응답. 불만이 없다는 뜻이 아니라서 중립과 나눠 보인다."""
    return payload.get("evidence_status") == "no_match"


def shown_label(payload: Mapping[str, Any]) -> str | None:
    """화면과 보고서에 보일 감정 갈래. 감정 낱말이 없는 응답은 중립이 아니라 unknown이다."""
    return "unknown" if is_unknown(payload) else payload.get("polarity_label")


def topic_sentiment_fields(documents: Sequence[TextDocument]) -> dict[str, Any]:
    """토픽에 실을 감정 값. 토픽을 만들 때와 담당자가 고친 뒤에 같은 방법으로 셈한다."""
    result = aggregate_document_sentiment(documents)
    return {
        "sentiment_label": result.dominant_label, "sentiment_score": result.average_polarity_score,
        "urgency_score": result.average_urgency_score, "sentiment_evidence": list(result.evidence_terms),
        "sentiment_method": result.source, "sentiment_distribution": result.label_counts,
        "sentiment_evidence_coverage": result.evidence_coverage, "sentiment_review_count": result.review_count,
        "sentiment_no_evidence_count": result.no_evidence_count, "sentiment_unknown_count": result.unknown_count,
    }


@lru_cache(maxsize=1)
def _dictionary_forms() -> dict[str, str]:
    return {entry.term: f"{entry.term}다" for entry in load_sentiment_lexicon() if f"{entry.term}다" in entry.aliases}


def evidence_label(term: str) -> str:
    """보고서에 보일 근거 낱말. 사전의 줄기("늦", "비싸")는 기본형("늦다", "비싸다")으로 바꾼다."""
    return _dictionary_forms().get(term, term)


def _aggregate_payloads(results: Sequence[dict[str, Any]]) -> TopicSentimentAggregate:
    count = len(results)
    counts = Counter(result["polarity_label"] for result in results)
    average = round(sum(r["polarity_score"] for r in results) / max(1, count), 3)
    sources = {r.get("source", SENTIMENT_METHOD) for r in results}
    source = next(iter(sources)) if len(sources) == 1 else (SENTIMENT_METHOD if not sources else "mixed_sentiment_methods")
    return TopicSentimentAggregate(
        count=count, average_polarity_score=average,
        average_urgency_score=round(sum(r["urgency_score"] for r in results) / max(1, count), 3),
        dominant_label=_dominant_label(counts, average) if count else "neutral",
        label_counts={label: counts.get(label, 0) for label in POLARITY_LABELS},
        evidence_terms=tuple(dict.fromkeys(evidence_label(term) for r in results for term in r["evidence_terms"])),
        source=source,
        evidence_coverage=round(sum(r.get("evidence_status") == "matched" for r in results) / max(1, count), 4),
        review_count=sum(bool(result.get("needs_review")) for result in results),
        no_evidence_count=sum(only_lacks_evidence(result) for result in results),
        unknown_count=sum(is_unknown(result) for result in results),
    )


def _combined_urgency(weights: Iterable[float]) -> float:
    remaining = 1.0
    for weight in weights:
        remaining *= 1.0 - max(0.0, min(1.0, weight))
    return round(1.0 - remaining, 3)


def _dominant_label(label_counts: Counter[str], average_polarity: float) -> str:
    top_count = max(label_counts.values())
    top_labels = {label for label, count in label_counts.items() if count == top_count}
    if len(top_labels) == 1:
        return next(iter(top_labels))
    if "mixed" in top_labels or {"positive", "negative"}.issubset(top_labels):
        return "mixed"
    if average_polarity >= 0.1 and "positive" in top_labels:
        return "positive"
    if average_polarity <= -0.1 and "negative" in top_labels:
        return "negative"
    return "neutral" if "neutral" in top_labels else sorted(top_labels)[0]
