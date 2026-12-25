from __future__ import annotations

from collections import Counter
from copy import deepcopy
from typing import Any

from .explanations import apply_topic_explanation, methodology_explanation
from .models import AnalysisPackage, TextDocument, Topic, TopicAssignment, UserEdit, utc_now
from .preprocessing import mask_pii, normalize_text
from .sentiment import topic_sentiment_fields


WRITTEN_BY_EDITOR = "(담당자 작성)"
RESTRUCTURE_WARNING = (
    "토픽을 합치거나 빼거나 응답을 옮긴 뒤의 구성은 모델이 다시 계산하지 않았습니다. 모델 점수와 진단은 편집 전 후보의 것입니다."
)


def apply_edit(package: AnalysisPackage, edit_type: str, payload: dict[str, Any], user_id: str = "system") -> UserEdit:
    before = _snapshot(package)
    detail: dict[str, Any] = {}
    if edit_type == "record_review":
        _record_review(package, payload, user_id)
    elif edit_type == "rename_topic":
        _rename_topic(package, payload["topic_id"], payload["label"], payload.get("summary"))
    elif edit_type == "replace_representative":
        _replace_representative(package, payload["topic_id"], payload["response"])
    elif edit_type == "exclude_topic":
        _exclude_topic(package, payload["topic_id"])
    elif edit_type == "select_candidate":
        _select_candidate(package, payload["candidate_id"])
    elif edit_type == "merge_topics":
        _merge_topics(package, payload["source_topic_ids"], payload["target_label"])
    elif edit_type == "move_responses":
        detail["moved"] = _move_responses(package, payload.get("document_ids"), payload.get("topic_id"), payload.get("new_label"))
    else:
        raise ValueError(f"할 수 없는 고치기입니다: {edit_type}")
    if edit_type != "record_review":
        _mark_review_pending(package)
    if edit_type in {"merge_topics", "exclude_topic", "select_candidate", "move_responses"}:
        from .pipeline import build_cross_analysis

        package.cross_analysis = build_cross_analysis(package.documents, package.assignments,
                                                      package.selected_topics, package.group_columns)
    if edit_type in {"merge_topics", "exclude_topic", "move_responses"}:
        _invalidate_model_diagnostics(package)
    _sync_selected_candidate(package)
    after = {**_snapshot(package), **detail}
    edit = UserEdit(edit_type=edit_type, before=before, after=after, user_id=user_id)
    package.user_edits.append(edit)
    return edit


def _rename_topic(package: AnalysisPackage, topic_id: str, label: str, summary: str | None) -> None:
    topic = _find_topic(package.selected_topics, topic_id)
    label = _clean_editor_text(label, "label")
    clean_summary = _clean_editor_text(summary, "summary", allow_empty=True) if summary is not None else None
    topic.label = label
    if summary is not None:
        topic.summary = clean_summary
    topic.interpretation_source = "user_edit_local"
    apply_topic_explanation(topic)
    for row in package.cross_analysis:
        if row.get("topic_id") == topic_id:
            row["topic_label"] = label


def _replace_representative(package: AnalysisPackage, topic_id: str, response: str) -> None:
    topic = _find_topic(package.selected_topics, topic_id)
    response = _clean_editor_text(response, "response")
    where = {a.document_id: a.topic_id for a in package.assignments if not a.is_outlier}
    owners = {where.get(doc.id) for doc in package.documents if normalize_text(doc.redacted_text) == response}
    if owners and topic_id not in owners:
        raise ValueError("이 응답은 이 토픽에 들어 있지 않습니다. 이 토픽의 응답에서 골라 주세요.")
    # 보고서에서는 응답자가 쓴 글로 읽히므로, 응답에 없는 문장은 담당자가 썼다고 밝힌다.
    if not owners and not response.startswith(WRITTEN_BY_EDITOR):
        response = f"{WRITTEN_BY_EDITOR} {response}"
    reps = [response] + [item for item in topic.representative_responses if item != response]
    topic.representative_responses = reps[:3]


def _select_candidate(package: AnalysisPackage, candidate_id: str) -> None:
    """담당자가 권장안 대신 다른 토픽 수를 고른다. 그 후보를 만들 때 잰 점수를 그대로 쓴다."""
    recommendation = package.recommendation
    candidate = next((item for item in recommendation.candidates if item.candidate_id == candidate_id), None)
    if candidate is None:
        raise ValueError("고른 대안을 찾을 수 없습니다. 분석을 다시 실행해 주세요.")
    if not candidate.topics or not candidate.assignments:
        raise ValueError("이 대안에는 응답 배정이 저장되어 있지 않습니다. 분석을 다시 실행해 주세요.")
    for topic in candidate.topics:
        apply_topic_explanation(topic)
    # 앞서 이 대안에서 토픽을 빼거나 응답을 옮겼다면 다시 골라도 그대로라 까닭도 그 대안의 것으로 맞춘다.
    edited = candidate.params.get("diagnostics_status") == "invalidated_by_user_edit"
    placed = {assignment.document_id: assignment for assignment in candidate.assignments}
    for document in package.documents:
        document.topic_exclusion_reason = _exclusion_reason(document, placed.get(document.id), edited)
    for messages in (recommendation.warnings, recommendation.quality_warnings):
        while RESTRUCTURE_WARNING in messages:
            messages.remove(RESTRUCTURE_WARNING)
        if edited:
            messages.append(RESTRUCTURE_WARNING)
    if not any(item.params.get("auto_recommended") for item in recommendation.candidates):
        for item in recommendation.candidates:
            if item.candidate_id == package.selected_candidate_id:
                item.params["auto_recommended"] = True
    automatic = bool(candidate.params.get("auto_recommended"))
    recommendation.recommended = candidate
    package.selected_candidate_id = candidate.candidate_id
    package.selected_topics = candidate.topics
    package.assignments = candidate.assignments
    candidate.params["selected_by_user"] = not automatic
    recommendation.methodology_plain_language = methodology_explanation(recommendation)
    from .topics import _select_alternative

    # 고른 뒤에도 더 적은 안, 더 많은 안(처음 권장안 포함)으로 다시 바꿀 수 있어야 한다.
    recommendation.wider = _select_alternative(recommendation.candidates, candidate.topic_count, direction=-1)
    recommendation.detailed = _select_alternative(recommendation.candidates, candidate.topic_count, direction=1)
    if edited:
        recommendation.plain_language_summary = (
            f"담당자가 앞서 고친 {candidate.topic_count}개 토픽 구성을 다시 골랐습니다. {RESTRUCTURE_WARNING}"
        )
        recommendation.topic_count_explanation = "현재 토픽 수는 자동 권장값이 아니라 사용자가 편집한 구성입니다."
    elif automatic:
        recommendation.plain_language_summary = (
            f"처음 자동으로 권장한 {candidate.topic_count}개 토픽 안입니다. 비율과 대표 응답은 이 안의 값입니다."
        )
        recommendation.topic_count_explanation = (
            "여러 토픽 수를 군집 분리도, 키워드 동시출현, 크기 균형 등으로 비교해 자동으로 고른 값입니다. "
            "통계적으로 검증된 최적값은 아닙니다."
        )
    else:
        recommendation.plain_language_summary = (
            f"담당자가 자동 권장안 대신 {candidate.topic_count}개 토픽 대안을 골랐습니다. "
            "비율과 대표 응답은 이 대안의 값입니다."
        )
        recommendation.topic_count_explanation = "현재 토픽 수는 자동 권장값이 아니라 담당자가 고른 대안입니다."


def _is_answer(document: TextDocument) -> bool:
    return not document.is_no_opinion and bool(document.redacted_text)


def _exclusion_reason(document: TextDocument, assignment: TopicAssignment | None, edited: bool) -> str | None:
    """토픽에 들지 않은 까닭. 자연 군집에서 남은 응답처럼 따로 적을 까닭이 없으면 None이다."""
    if assignment is None:
        return "user_excluded_topic" if edited and _is_answer(document) else None
    if not assignment.is_outlier:
        return None
    return {"no_topic_terms": "no_topic_terms", "user_edit": "user_unassigned"}.get(assignment.assignment_source)


def _move_responses(package: AnalysisPackage, document_ids: Any, topic_id: str | None, new_label: str | None) -> dict[str, Any]:
    """잘못 묶인 응답만 다른 토픽, 새 토픽, 미분류(OUTLIER)로 옮긴다."""
    wanted = set(document_ids) if isinstance(document_ids, list) else set()
    documents = [document for document in package.documents if document.id in wanted]
    if not wanted or len(documents) != len(wanted):
        raise ValueError("옮길 응답을 찾을 수 없습니다. 응답을 다시 불러와 골라 주세요.")
    if not all(_is_answer(document) for document in documents):
        raise ValueError("무응답은 토픽으로 옮길 수 없습니다. 고른 응답에서 빼 주세요.")
    placed = {assignment.document_id: assignment for assignment in package.assignments}
    if topic_id == "OUTLIER" and new_label is None and not any(
        assignment.document_id not in wanted and not assignment.is_outlier for assignment in package.assignments
    ):
        raise ValueError("이대로 옮기면 토픽이 하나도 남지 않습니다. 다른 토픽으로 옮기거나 새 토픽을 만들어 주세요.")
    if new_label is not None:
        label = _clean_editor_text(new_label, "label")
        topic_id = _unused_topic_id(package)
        words = Counter(word for document in documents for word in document.topic_tokens)
        package.selected_topics.append(Topic(
            topic_id=topic_id, label=label, summary=f"담당자가 따로 묶은 {label} 관련 의견입니다.", count=0, share=0.0,
            keywords=[word for word, _ in words.most_common(5)], representative_responses=[],
        ))
    elif topic_id != "OUTLIER":
        label = _find_topic(package.selected_topics, str(topic_id)).label
    else:
        label = "미분류"
    documents = [document for document in documents if document.id not in placed or placed[document.id].topic_id != topic_id]
    if not documents:
        raise ValueError("고른 응답은 이미 옮기려는 곳에 있습니다.")
    touched = {topic_id}
    for document in documents:
        assignment = placed.get(document.id)
        if assignment is None:
            assignment = placed[document.id] = TopicAssignment(document.id, "OUTLIER", 0.0, True, "user_edit")
        touched.add(assignment.topic_id)
        assignment.topic_id = str(topic_id)
        assignment.is_outlier = topic_id == "OUTLIER"
        assignment.assignment_source = "user_edit"
        assignment.score_method = "user_assigned"
        assignment.probability = assignment.membership_scores.get(str(topic_id), 0.0)
        assignment.needs_review = False
        document.topic_exclusion_reason = "user_unassigned" if assignment.is_outlier else None
    package.assignments = [placed[document.id] for document in package.documents if document.id in placed]
    for topic in package.selected_topics:
        if topic.topic_id in touched:
            _refresh_topic(package, topic, placed)
    package.selected_topics = [topic for topic in package.selected_topics if topic.count]
    _recalculate_topic_shares(package)
    return {"to": f"{topic_id} {label}" if topic_id != "OUTLIER" else label,
            "rows": [f"{document.source_row}행" if document.source_row else f"{document.row_index}번째" for document in documents]}


def _unused_topic_id(package: AnalysisPackage) -> str:
    """합치거나 뺀 토픽의 번호를 다시 쓰면 편집 이력에서 다른 토픽과 섞인다."""
    seen = {topic.topic_id for topic in package.selected_topics}
    seen.update(key for assignment in package.assignments for key in assignment.membership_scores)
    seen.update(topic["topic_id"] for edit in package.user_edits for state in (edit.before, edit.after) for topic in state.get("topics", []))
    numbers = [int(key[1:]) for key in seen if key[1:].isdigit()]
    return f"T{max(numbers, default=0) + 1:02d}"


def _refresh_topic(package: AnalysisPackage, topic: Topic, placed: dict[str, TopicAssignment]) -> None:
    """응답이 드나든 토픽의 건수, 감정, 대표 의견을 남은 응답으로 다시 만든다."""
    members = [document for document in package.documents
               if document.id in placed and placed[document.id].topic_id == topic.topic_id and not placed[document.id].is_outlier]
    topic.count = len(members)
    for name, value in topic_sentiment_fields(members).items():
        setattr(topic, name, value)
    texts = {normalize_text(document.redacted_text) for document in members}
    kept = [text for text in topic.representative_responses
            if normalize_text(text) in texts or text.startswith(WRITTEN_BY_EDITOR)]
    if not kept:
        ranked = sorted(members, key=lambda document: -placed[document.id].probability)
        kept = list(dict.fromkeys(document.redacted_text for document in ranked))[:3]
    topic.representative_responses = kept


def _exclude_topic(package: AnalysisPackage, topic_id: str) -> None:
    _find_topic(package.selected_topics, topic_id)
    excluded_ids = {item.document_id for item in package.assignments if item.topic_id == topic_id}
    for document in package.documents:
        if document.id in excluded_ids:
            document.topic_exclusion_reason = "user_excluded_topic"
    package.selected_topics = [topic for topic in package.selected_topics if topic.topic_id != topic_id]
    package.assignments = [assignment for assignment in package.assignments if assignment.topic_id != topic_id]
    for assignment in package.assignments:
        if topic_id not in assignment.membership_scores:
            continue
        assignment.membership_scores.pop(topic_id)
        total = sum(assignment.membership_scores.values())
        if total > 0:
            assignment.membership_scores = {
                key: round(value / total, 6) for key, value in assignment.membership_scores.items()
            }
            assignment.probability = assignment.membership_scores.get(assignment.topic_id, assignment.probability)
        if assignment.score_method == "user_assigned":
            continue  # 담당자가 직접 옮긴 응답은 다른 토픽을 뺐다고 다시 의심하지 않는다.
        assignment.score_method = "membership_conditional_on_retained_topics"
        assignment.needs_review = True
    package.cross_analysis = [row for row in package.cross_analysis if row.get("topic_id") != topic_id]
    _recalculate_topic_shares(package)


def _merge_topics(package: AnalysisPackage, source_topic_ids: list[str], target_label: str) -> None:
    if len(source_topic_ids) < 2:
        raise ValueError("합칠 토픽을 둘 이상 골라 주세요.")
    target_id = source_topic_ids[0]
    source_set = set(source_topic_ids)
    merged = [topic for topic in package.selected_topics if topic.topic_id in source_set]
    if len(source_set) != len(source_topic_ids) or len(merged) != len(source_set):
        raise ValueError("합칠 토픽 가운데 지금 결과에 없는 것이 있습니다. 화면을 새로 고친 뒤 다시 골라 주세요.")
    target_label = _clean_editor_text(target_label, "target_label")
    total = sum(topic.count for topic in merged)
    all_keywords: list[str] = []
    all_reps: list[str] = []
    for topic in merged:
        all_keywords.extend(topic.keywords)
    # Interleave source topics so one topic's first three examples do not erase
    # the other source topics from the merged explanation.
    for rank in range(max((len(topic.representative_responses) for topic in merged), default=0)):
        for topic in merged:
            if rank < len(topic.representative_responses):
                all_reps.append(mask_pii(topic.representative_responses[rank])[0])
    document_ids = {a.document_id for a in package.assignments if a.topic_id in source_set and not a.is_outlier}
    replacement = Topic(
        topic_id=target_id,
        label=target_label,
        summary=f"{target_label} 관련 의견을 병합한 토픽입니다.",
        count=total,
        share=round(total / max(1, len(package.assignments)), 4),
        keywords=list(dict.fromkeys(all_keywords))[:8],
        representative_responses=list(dict.fromkeys(all_reps))[:3],
        **topic_sentiment_fields([doc for doc in package.documents if doc.id in document_ids]),
    )
    apply_topic_explanation(replacement)
    package.selected_topics = [topic for topic in package.selected_topics if topic.topic_id not in source_set]
    package.selected_topics.append(replacement)
    package.selected_topics.sort(key=lambda topic: topic.topic_id)
    for assignment in package.assignments:
        had_membership = bool(assignment.membership_scores)
        combined_membership = sum(assignment.membership_scores.pop(source_id, 0.0) for source_id in source_set)
        if had_membership:
            assignment.membership_scores[target_id] = round(combined_membership, 6)
            if assignment.score_method != "user_assigned":
                assignment.score_method = "merged_model_membership"
                if combined_membership > assignment.probability:
                    assignment.needs_review = True
        if assignment.topic_id in source_set:
            assignment.topic_id = target_id
            assignment.assignment_source = "user_edit"
            assignment.probability = assignment.membership_scores.get(target_id, assignment.probability)
            assignment.score_method = "merged_model_membership"
            assignment.needs_review = True
    for row in package.cross_analysis:
        if row.get("topic_id") in source_set:
            row["topic_id"] = target_id
            row["topic_label"] = target_label
    _recalculate_topic_shares(package)


_FIELD_NAMES = {"label": "토픽 이름", "target_label": "합친 토픽의 이름", "summary": "설명", "response": "대표 의견 내용"}


def _clean_editor_text(value: str, field_name: str, allow_empty: bool = False) -> str:
    if not isinstance(value, str) or (not allow_empty and not normalize_text(value)):
        raise ValueError(f"{_FIELD_NAMES.get(field_name, '내용')}을 입력해 주세요. 빈칸으로 둘 수 없습니다.")
    return mask_pii(normalize_text(value))[0]


def _invalidate_model_diagnostics(package: AnalysisPackage) -> None:
    """Keep the fitted model evidence, explicitly scoped to its pre-edit state."""
    warning = RESTRUCTURE_WARNING
    candidates = [package.recommendation.recommended] + [
        candidate for candidate in package.recommendation.candidates
        if candidate.candidate_id == package.selected_candidate_id
    ]
    for candidate in candidates:
        if "original_model_diagnostics" not in candidate.params:
            candidate.params["original_model_diagnostics"] = {
                "topic_count": candidate.topic_count,
                "score": candidate.score,
                "metrics": deepcopy(candidate.metrics),
                "quality_gate_passed": candidate.params.get("quality_gate_passed"),
            }
        candidate.params["diagnostics_status"] = "invalidated_by_user_edit"
        candidate.params["quality_gate_passed"] = False
        candidate.params["result_quality_status"] = "review_required"
        if warning not in candidate.warnings:
            candidate.warnings.append(warning)
    recommendation = package.recommendation
    for messages in (recommendation.warnings, recommendation.quality_warnings):
        if warning not in messages:
            messages.append(warning)
    recommendation.plain_language_summary = (
        f"사용자 편집 후 {len(package.selected_topics)}개 토픽을 표시합니다. {warning}"
    )
    recommendation.topic_count_explanation = "현재 토픽 수는 자동 권장값이 아니라 사용자가 편집한 구성입니다."


def _find_topic(topics: list[Topic], topic_id: str) -> Topic:
    for topic in topics:
        if topic.topic_id == topic_id:
            return topic
    raise ValueError(f"'{topic_id}' 토픽이 지금 결과에 없습니다. 화면을 새로 고친 뒤 다시 골라 주세요.")


def _record_review(package: AnalysisPackage, payload: dict[str, Any], user_id: str) -> None:
    decision = str(payload.get("decision", "")).strip().casefold()
    if decision not in {"approved", "changes_requested"}:
        raise ValueError("검토 결과는 확인(approved)이나 수정 요청(changes_requested) 가운데 하나여야 합니다.")
    reviewer = str(user_id or "").strip()
    if reviewer in {"", "system", "api-user"}:
        raise ValueError("검토한 사람의 이름을 적어 주세요.")
    notes = str(payload.get("notes", "") or "").strip()
    if len(notes) > 2000:
        raise ValueError("검토 의견은 2,000자까지 적을 수 있습니다.")
    package.project["human_review"] = {
        "status": decision,
        "reviewer": reviewer,
        "notes": notes,
        "reviewed_at": utc_now(),
        "selected_candidate_id": package.selected_candidate_id,
        "topic_count": len(package.selected_topics),
        "edit_count_at_review": len(package.user_edits),
    }


def _mark_review_pending(package: AnalysisPackage) -> None:
    review = package.project.get("human_review")
    if not isinstance(review, dict) or review.get("status") != "approved":
        return
    package.project["human_review"] = {
        **review,
        "status": "changes_pending_review",
        "invalidated_reason": "analysis_changed_after_approval",
    }


def _snapshot(package: AnalysisPackage) -> dict[str, Any]:
    return {
        "human_review": deepcopy(package.project.get("human_review", {"status": "not_reviewed"})),
        "topics": [
            {
                "topic_id": topic.topic_id,
                "label": topic.label,
                "summary": topic.summary,
                "count": topic.count,
                "share": topic.share,
                "representative_responses": topic.representative_responses,
                "sentiment_distribution": topic.sentiment_distribution,
            }
            for topic in deepcopy(package.selected_topics)
        ]
    }


def _sync_selected_candidate(package: AnalysisPackage) -> None:
    package.recommendation.recommended.topics = package.selected_topics
    package.recommendation.recommended.assignments = package.assignments
    package.recommendation.recommended.topic_count = len(package.selected_topics)
    for candidate in package.recommendation.candidates:
        if candidate.candidate_id != package.selected_candidate_id:
            continue
        candidate.topics = package.selected_topics
        candidate.assignments = package.assignments
        candidate.topic_count = len(package.selected_topics)
        break


def _recalculate_topic_shares(package: AnalysisPackage) -> None:
    selected_ids = {topic.topic_id for topic in package.selected_topics}
    counts: dict[str, int] = {}
    for assignment in package.assignments:
        if assignment.is_outlier or assignment.topic_id not in selected_ids:
            continue
        counts[assignment.topic_id] = counts.get(assignment.topic_id, 0) + 1
    denominator = max(1, sum(counts.values()))
    for topic in package.selected_topics:
        topic.count = counts.get(topic.topic_id, 0)
        topic.share = round(topic.count / denominator, 4)
        topic.interpretation_source = "user_edit_local"
        topic.share_after_edit = True
        apply_topic_explanation(topic)
