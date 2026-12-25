from __future__ import annotations

from dataclasses import dataclass, field, fields, is_dataclass
from datetime import datetime, timezone
from typing import Any
from uuid import uuid4


def new_id(prefix: str) -> str:
    return f"{prefix}_{uuid4().hex[:12]}"


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


class InputError(ValueError):
    """담당자가 고칠 수 있는 입력 문제. 문구를 그대로 화면에 보여 주므로 원인과 할 일을 한국어로 적는다."""


@dataclass
class TableData:
    headers: list[str]
    rows: list[dict[str, Any]]
    sheet_name: str | None = None
    header_row_index: int = 0
    source_name: str | None = None
    # 원본 파일에서 각 행이 있던 위치(1부터). 제목행과 빈 행을 포함해 센다.
    source_rows: list[int] = field(default_factory=list)
    sheet_names: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)


@dataclass
class ColumnProfile:
    column_name: str
    detected_type: str
    confidence: float
    missing_rate: float
    unique_rate: float
    text_score: float
    reasons: list[str] = field(default_factory=list)
    signals: dict[str, float] = field(default_factory=dict)
    sample_values: list[str] = field(default_factory=list)


@dataclass
class DatasetProfile:
    dataset_id: str
    sheet_name: str | None
    row_count: int
    column_count: int
    header_row_index: int
    columns: list[ColumnProfile]
    recommended_text_columns: list[ColumnProfile]
    warnings: list[str] = field(default_factory=list)
    sheet_names: list[str] = field(default_factory=list)


@dataclass
class TextDocument:
    id: str
    row_index: int
    text_column: str
    original_text: str
    redacted_text: str
    metadata: dict[str, Any]
    is_no_opinion: bool = False
    pii_found: list[str] = field(default_factory=list)
    privacy_review_flags: list[str] = field(default_factory=list)
    topic_tokens: list[str] = field(default_factory=list)
    sentiment: dict[str, Any] = field(default_factory=dict)
    topic_exclusion_reason: str | None = None
    source_row: int | None = None


@dataclass
class Topic:
    topic_id: str
    label: str
    summary: str
    count: int
    share: float
    keywords: list[str]
    representative_responses: list[str]
    sentiment_label: str = "neutral"
    sentiment_score: float = 0.0
    urgency_score: float = 0.0
    sentiment_evidence: list[str] = field(default_factory=list)
    sentiment_method: str = "rule_lexicon_fallback"
    plain_language_summary: str = ""
    suggested_action: str = ""
    sentiment_plain_language: str = ""
    interpretation_source: str = "local_plain_language"
    parent_topic_id: str | None = None
    sentiment_distribution: dict[str, int] = field(default_factory=dict)
    sentiment_evidence_coverage: float = 0.0
    sentiment_distribution_method: str = "document_lexicon"
    sentiment_review_count: int = 0
    # 위 건수 가운데 감정 낱말이 없다는 것 말고는 다시 볼 까닭이 없는 응답. 문맥을 다시 볼 응답과 나눠 알린다.
    sentiment_no_evidence_count: int = 0
    # 분포의 중립 가운데 감정 낱말이 없어 가르지 못한 응답. '판단 못함'으로 따로 적는다. None은 나눠 세지 않은 옛 결과다.
    sentiment_unknown_count: int | None = None
    # 토픽을 빼거나 합친 뒤 남은 배정만으로 비율을 다시 계산했는지.
    share_after_edit: bool = False


@dataclass
class TopicAssignment:
    document_id: str
    topic_id: str
    probability: float
    is_outlier: bool
    assignment_source: str
    membership_scores: dict[str, float] = field(default_factory=dict)
    score_method: str = "unspecified"
    needs_review: bool = False


@dataclass
class CandidateSolution:
    candidate_id: str
    topic_count: int
    params: dict[str, Any]
    metrics: dict[str, float]
    score: float
    rank: int = 0
    warnings: list[str] = field(default_factory=list)
    topics: list[Topic] = field(default_factory=list)
    assignments: list[TopicAssignment] = field(default_factory=list)


@dataclass
class Recommendation:
    run_id: str
    mode: str
    valid_response_count: int
    allowed_topic_range: tuple[int, int]
    minimum_topic_size: int
    recommended: CandidateSolution
    wider: CandidateSolution | None
    detailed: CandidateSolution | None
    candidates: list[CandidateSolution]
    warnings: list[str] = field(default_factory=list)
    plain_language_summary: str = ""
    topic_count_explanation: str = ""
    methodology_plain_language: str = ""
    quality_warnings: list[str] = field(default_factory=list)
    analysis_diagnostics: dict[str, Any] = field(default_factory=dict)
    sentiment_summary: dict[str, Any] = field(default_factory=dict)


@dataclass
class UserEdit:
    edit_type: str
    before: dict[str, Any]
    after: dict[str, Any]
    user_id: str
    timestamp: str = field(default_factory=utc_now)


@dataclass
class AnalysisPackage:
    project: dict[str, Any]
    dataset_profile: DatasetProfile
    text_column: str
    group_columns: list[str]
    documents: list[TextDocument]
    recommendation: Recommendation
    selected_candidate_id: str
    selected_topics: list[Topic]
    assignments: list[TopicAssignment]
    cross_analysis: list[dict[str, Any]]
    user_edits: list[UserEdit] = field(default_factory=list)
    methodology_note: str = (
        "분석 결과는 자유응답 기반 탐색 후보이며, 최종 해석과 배포 전 개인정보는 담당자가 검토해야 합니다."
    )
    created_at: str = field(default_factory=utc_now)


_PLAIN_TYPES = {str, int, float, bool}


def to_jsonable(value: Any) -> Any:
    if value is None or type(value) in _PLAIN_TYPES:
        return value
    if is_dataclass(value):
        # asdict는 전체를 한 번 더 깊은 복사한다. 필드를 바로 훑으면 같은 결과가 나온다.
        return {field.name: to_jsonable(getattr(value, field.name)) for field in fields(value)}
    if isinstance(value, dict):
        return {str(k): to_jsonable(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [to_jsonable(v) for v in value]
    if hasattr(value, "item"):
        try:
            return value.item()
        except Exception:
            pass
    return value
