from __future__ import annotations

import json
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any, Mapping

from .chat_preprocessing import is_kakao_chat_table, prepare_kakao_chat_rows
from .ingestion import load_table, load_table_bytes
from .models import AnalysisPackage, InputError, TableData, to_jsonable
from .preprocessing import preprocess_documents, preprocessing_diagnostics, tokenize_keywords, valid_documents
from .sentiment import (
    aggregate_document_sentiment, analyze_text_sentiment, only_lacks_evidence, sentiment_lexicon_info, sentiment_payload,
)
from .profiling import profile_table
from .topics import recommend_topics


def analyze_file(
    path: str | Path,
    project_name: str = "Survey Insight Project",
    sheet_name: str | None = None,
    text_column: str | None = None,
    group_columns: list[str] | None = None,
    embedding_provider: str | None = None,
    embedding_api_key: str | None = None,
    embedding_base_url: str | None = None,
    embedding_model: str | None = None,
    azure_api_version: str | None = None,
    seed: int = 42,
    local_embeddings: bool = False,
) -> AnalysisPackage:
    table = load_table(path, sheet_name=sheet_name)
    return analyze_table(
        table,
        project_name=project_name,
        text_column=text_column,
        group_columns=group_columns,
        embedding_provider=embedding_provider,
        embedding_api_key=embedding_api_key,
        embedding_base_url=embedding_base_url,
        embedding_model=embedding_model,
        azure_api_version=azure_api_version,
        seed=seed,
        local_embeddings=local_embeddings,
    )


def analyze_file_bytes(
    data: bytes,
    filename: str,
    project_name: str = "Survey Insight Project",
    sheet_name: str | None = None,
    text_column: str | None = None,
    group_columns: list[str] | None = None,
    embedding_provider: str | None = None,
    embedding_api_key: str | None = None,
    embedding_base_url: str | None = None,
    embedding_model: str | None = None,
    azure_api_version: str | None = None,
    seed: int = 42,
    local_embeddings: bool = False,
) -> AnalysisPackage:
    table = load_table_bytes(data, filename, sheet_name=sheet_name)
    return analyze_table(
        table,
        project_name=project_name,
        text_column=text_column,
        group_columns=group_columns,
        embedding_provider=embedding_provider,
        embedding_api_key=embedding_api_key,
        embedding_base_url=embedding_base_url,
        embedding_model=embedding_model,
        azure_api_version=azure_api_version,
        seed=seed,
        local_embeddings=local_embeddings,
    )


def analyze_table(
    table: TableData,
    project_name: str = "Survey Insight Project",
    text_column: str | None = None,
    group_columns: list[str] | None = None,
    dataset_id: str | None = None,
    embedding_provider: str | None = None,
    embedding_api_key: str | None = None,
    embedding_base_url: str | None = None,
    embedding_model: str | None = None,
    azure_api_version: str | None = None,
    seed: int = 42,
    local_embeddings: bool = False,
) -> AnalysisPackage:
    dataset_profile = profile_table(table, dataset_id=dataset_id)
    selected_text_column = text_column or _default_text_column(dataset_profile)
    selected_group_columns = group_columns if group_columns is not None else _default_group_columns(dataset_profile)
    if selected_text_column not in table.headers:
        raise InputError(_missing_column_message([selected_text_column], table.headers))
    missing_groups = [column for column in selected_group_columns if column not in table.headers]
    if missing_groups:
        raise InputError(_missing_column_message(missing_groups, table.headers))
    # 분석할 열을 그룹으로도 고르면 응답 문장이 집단 이름으로 보고서에 나온다.
    selected_group_columns = [column for column in selected_group_columns if column != selected_text_column]
    analysis_rows = table.rows
    chat_preprocessing: dict[str, int] | None = None
    is_kakao_chat = is_kakao_chat_table(table) and selected_text_column == "메시지"
    if is_kakao_chat:
        analysis_rows, chat_preprocessing = prepare_kakao_chat_rows(table.rows)
        # A context may contain several authors and timestamps. Counting it as
        # one member of an author group would fabricate a respondent-level unit.
        selected_group_columns = []
        dataset_profile.warnings.append(
            "카카오톡 대화는 시스템·봇·명시적 반응을 제외하고 연속 메시지를 맥락 구간으로 묶어 분석합니다. "
            "맥락 구간에는 여러 발화자가 포함될 수 있어 집단별 교차표는 생성하지 않습니다."
        )
    documents = preprocess_documents(
        analysis_rows,
        selected_text_column,
        metadata_columns=selected_group_columns,
        source_rows=None if is_kakao_chat else table.source_rows,
    )
    if is_kakao_chat:
        for document, row in zip(documents, analysis_rows):
            document.metadata["_source_row_indices"] = row["_source_row_indices"]
            document.metadata["_source_message_count"] = row["원문메시지수"]
    for document in valid_documents(documents):
        document.topic_tokens = tokenize_keywords(document.redacted_text)
        document.sentiment = sentiment_payload(analyze_text_sentiment(document.redacted_text))
        if not document.topic_tokens:
            document.topic_exclusion_reason = "no_topic_terms"
    recommendation = recommend_topics(
        documents,
        seed=seed,
        embedding_provider=embedding_provider,
        embedding_api_key=embedding_api_key,
        embedding_base_url=embedding_base_url,
        embedding_model=embedding_model,
        azure_api_version=azure_api_version,
        enable_bertopic=is_kakao_chat,
        local_embeddings=local_embeddings,
    )
    if chat_preprocessing is not None:
        chat_warning = (
            f"카카오톡 원문 {chat_preprocessing['source_rows']}행 중 잡음을 제외한 "
            f"{chat_preprocessing['retained_messages']}개 메시지를 "
            f"{chat_preprocessing['context_segments']}개 맥락 구간으로 묶어 분석했습니다."
            " 토픽·감정의 건수는 맥락 구간 수이며, 사람 수나 개별 발화 수가 아닙니다. "
            "혼합 감정에는 서로 다른 발화자의 의견이 함께 포함될 수 있습니다."
        )
        recommendation.warnings.insert(0, chat_warning)
        recommendation.quality_warnings = list(
            dict.fromkeys([chat_warning, *recommendation.quality_warnings])
        )
    selected = recommendation.recommended
    sentiment = aggregate_document_sentiment(valid_documents(documents))
    recommendation.sentiment_summary = {
        "analyzed_count": sentiment.count,
        "label_counts": sentiment.label_counts,
        "average_score": sentiment.average_polarity_score,
        "evidence_coverage": sentiment.evidence_coverage,
        "no_evidence_count": sum(doc.sentiment.get("evidence_status") == "no_match" for doc in documents),
        "needs_review_count": sum(bool(doc.sentiment.get("needs_review")) for doc in documents),
        "context_review_count": sum(bool(doc.sentiment.get("needs_review")) and not only_lacks_evidence(doc.sentiment) for doc in documents),
        "review_reason_counts": dict(Counter(
            reason for doc in documents for reason in doc.sentiment.get("review_reasons", [])
        )),
        "lexicon": sentiment_lexicon_info(),
        "analysis_unit": "context_segment" if is_kakao_chat else "response",
        "source_message_count": chat_preprocessing["retained_messages"] if chat_preprocessing else None,
    }
    recommendation.analysis_diagnostics.update(preprocessing_diagnostics(documents))
    cross = build_cross_analysis(valid_documents(documents), selected.assignments, selected.topics, selected_group_columns)
    privacy_review_flag_count = sum(bool(document.privacy_review_flags) for document in documents)
    return AnalysisPackage(
        project={
            "name": project_name,
            "source_name": table.source_name,
            "analysis_seed": seed,
            "privacy_review_flag_count": privacy_review_flag_count,
            "chat_preprocessing": chat_preprocessing,
            "analysis_version": "0.2.1",
        },
        dataset_profile=dataset_profile,
        text_column=selected_text_column,
        group_columns=selected_group_columns,
        documents=documents,
        recommendation=recommendation,
        selected_candidate_id=selected.candidate_id,
        selected_topics=selected.topics,
        assignments=selected.assignments,
        cross_analysis=cross,
    )


def build_cross_analysis(
    documents: list[Any],
    assignments: list[Any],
    topics: list[Any],
    group_columns: list[str],
    suppress_threshold: int = 5,
) -> list[dict[str, Any]]:
    topic_labels = {topic.topic_id: topic.label for topic in topics}
    assigned_topic = {
        assignment.document_id: assignment.topic_id for assignment in assignments
        if not assignment.is_outlier and assignment.topic_id in topic_labels
    }
    group_labels = small_group_labels(documents, group_columns, suppress_threshold)
    counts: dict[tuple[str, str, str], int] = defaultdict(int)
    totals: dict[tuple[str, str], int] = defaultdict(int)
    sentiment_counts: dict[tuple[str, str, str], dict[str, int]] = defaultdict(
        lambda: {label: 0 for label in ("positive", "neutral", "negative", "mixed")})
    for doc in documents:
        topic_id = assigned_topic.get(doc.id)
        if not topic_id:
            continue
        for column in group_columns:
            value = group_labels[(column, _clean_group_value(doc.metadata.get(column)))]
            key = (column, value, topic_id)
            counts[key] += 1
            totals[(column, value)] += 1
            label = doc.sentiment.get("polarity_label")
            if label in sentiment_counts[key]:
                sentiment_counts[key][label] += 1
    rows: list[dict[str, Any]] = []
    topic_totals: Counter[str] = Counter(assigned_topic[doc.id] for doc in documents if assigned_topic.get(doc.id))
    for (column, value, topic_id), count in sorted(counts.items()):
        total = totals[(column, value)]
        suppressed = count < suppress_threshold
        rows.append(
            {
                "group_column": column,
                "group_value": value,
                "topic_id": topic_id,
                "topic_label": topic_labels.get(topic_id, topic_id),
                "count": None if suppressed else count,
                "share": None if suppressed else round(count / max(1, total), 4),
                "display_count": None if suppressed else count,
                "suppressed": suppressed,
                "sentiment_counts": (
                    None if suppressed or sum(sentiment_counts[(column, value, topic_id)].values()) != count
                    else sentiment_counts[(column, value, topic_id)]
                ),
            }
        )
    hide_derivable_cells(rows, topic_totals, suppress_threshold)
    return rows


def hide_derivable_cells(rows: list[dict[str, Any]], topic_totals: Mapping[str, int], suppress_threshold: int = 5) -> None:
    """숨긴 건수를 토픽 합계나 비율에서 거꾸로 셈할 수 없게 하고, 5건 미만인 감정 칸을 숨긴다.

    보고서에는 토픽 합계도 나온다. 한 토픽에서 한 집단만 숨기면 합계에서 나머지를 빼 그 건수를 알 수 있어
    다음으로 작은 집단도 숨긴다. 숨긴 칸이 여럿이어도 남은 건수가 칸 수와 같으면 모두 1건이라 같게 다룬다.
    """
    cells: dict[tuple[Any, Any], list[dict[str, Any]]] = defaultdict(list)
    for row in rows:
        cells[(row.get("group_column"), row.get("topic_id"))].append(row)
    for (_, topic_id), line in cells.items():
        shown = sorted((row for row in line if not row.get("suppressed")), key=lambda row: -(row.get("count") or 0))
        hidden = len(line) - len(shown)
        rest = topic_totals.get(topic_id, 0) - sum(row.get("count") or 0 for row in shown)
        while hidden and shown and (hidden == 1 or rest <= hidden):
            row = shown.pop()
            rest += row.get("count") or 0
            hidden += 1
            row.update(count=None, display_count=None, share=None, sentiment_counts=None, suppressed=True)
    closed = {(row.get("group_column"), row.get("group_value")) for row in rows if row.get("suppressed")}
    for row in rows:
        if (row.get("group_column"), row.get("group_value")) in closed:
            row["share"] = None
        # "부정 1건"은 누구의 답인지 짐작할 수 있다. 하나만 지우면 건수에서 빼 알 수 있어 네 칸을 모두 비우고 부정의 대략 비중만 남긴다.
        sentiments = row.get("sentiment_counts")
        if row.get("suppressed"):
            row.update(sentiment_counts=None, negative_band=None)
        elif sentiments:
            row["negative_band"] = _negative_band(sentiments.get("negative", 0), sum(sentiments.values()))
            if any(0 < count < suppress_threshold for count in sentiments.values()):
                row["sentiment_counts"] = None


def _negative_band(negative: int, count: int) -> str:
    """10건 미만을 4분의 1로 나누면 건수가 하나로 정해지기도 해서(5건 가운데 2건) 절반만 견준다."""
    if negative * 2 >= count:
        return "절반 이상"
    if count < 10:
        return "절반 미만"
    return "4분의 1 이상 절반 미만" if negative * 4 >= count else "4분의 1 미만"


SMALL_GROUP_LABEL = "소수 집단(5건 미만)"


def small_group_labels(
    documents: list[Any], group_columns: list[str], threshold: int = 5
) -> dict[tuple[str, str], str]:
    """응답이 적은 집단은 이름만으로 누구인지 알 수 있어 한 이름으로 묶는다."""
    sizes = Counter(
        (column, _clean_group_value(doc.metadata.get(column)))
        for doc in documents if not doc.is_no_opinion for column in group_columns
    )
    every = {(column, _clean_group_value(doc.metadata.get(column))) for doc in documents for column in group_columns}
    return {key: key[1] if sizes[key] >= threshold else SMALL_GROUP_LABEL for key in every}


def row_group_values(
    documents: list[Any], group_columns: list[str], threshold: int = 5
) -> dict[str, list[str]]:
    """응답 한 줄마다 함께 보여 줄 그룹 값.

    부서와 직급이 각각 5건 이상이어도 둘을 합치면 한 명일 수 있다. 조합이 5건 미만인 줄은 모두 가린다.
    """
    labels = small_group_labels(documents, group_columns, threshold)
    rows = {
        doc.id: [labels[(column, _clean_group_value(doc.metadata.get(column)))] for column in group_columns]
        for doc in documents
    }
    sizes = Counter(tuple(rows[doc.id]) for doc in documents if not doc.is_no_opinion)
    return {
        key: values if sizes[tuple(values)] >= threshold else [SMALL_GROUP_LABEL] * len(values)
        for key, values in rows.items()
    }


def write_analysis_package(package: AnalysisPackage, path: str | Path) -> None:
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(to_jsonable(package), ensure_ascii=False, indent=2), encoding="utf-8")


def _missing_column_message(missing: list[str], headers: list[str]) -> str:
    shown = ", ".join(headers[:10]) + (" 등" if len(headers) > 10 else "")
    return f"고른 열이 파일에 없습니다: {', '.join(missing)}. 파일에 있는 열: {shown}"


def _default_text_column(dataset_profile: Any) -> str:
    if dataset_profile.recommended_text_columns:
        return dataset_profile.recommended_text_columns[0].column_name
    for column in dataset_profile.columns:
        if column.detected_type in {"Free-text Response", "Free-text Candidate"}:
            return column.column_name
    raise InputError(
        "서술형 응답이 든 열을 찾지 못했습니다. 자유응답 컬럼을 직접 고르거나, 주관식 응답이 들어 있는 시트인지 확인해 주세요."
    )


def _default_group_columns(dataset_profile: Any) -> list[str]:
    groups = [
        column.column_name
        for column in dataset_profile.columns
        if column.detected_type == "Categorical Metadata" and column.missing_rate < 0.8
        and (column.unique_rate <= 0.5 or dataset_profile.row_count < 20)
    ]
    return groups[:5]


def _clean_group_value(value: Any) -> str:
    text = "" if value is None else str(value).strip()
    return text or "(blank)"
