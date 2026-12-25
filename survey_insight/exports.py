from __future__ import annotations

import html
import json
import re
import zipfile
from collections import Counter
from datetime import datetime
from pathlib import Path
from typing import Any

from openpyxl import Workbook
from openpyxl.cell import Cell
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter
from pptx import Presentation
from pptx.enum.text import PP_ALIGN
from pptx.util import Inches, Pt

from .explanations import ENGINE_LABELS, sentiment_breakdown
from .models import AnalysisPackage
from .pipeline import SMALL_GROUP_LABEL, hide_derivable_cells, row_group_values
from .preprocessing import mask_pii
from .provider_config import PROVIDER_CONFIGS
from .sentiment import REVIEW_REASON_KO, evidence_label, only_lacks_evidence, shown_label


METRIC_LABELS = {
    "stability": "군집 품질 종합점수(휴리스틱)",
    "coherence_smoothed": "토픽 해석 가능성 점수(보정)",
    "coherence": "토픽 해석 가능성 점수(UMass 방식)",
    "semantic_quality": "군집 분리도(cosine silhouette)",
    "coverage": "분석 포함률",
    "diversity": "토픽 키워드 다양성",
    "labelability": "라벨 해석 가능성",
    "keyword_document_support": "상위 키워드의 소속 응답 설명률",
    "balance": "토픽 크기 균형",
    "resampling_stability": "부분표본 일치도(진단)",
    "resampling_stability_p10": "부분표본 일치도 10백분위(진단)",
    "resampling_stability_p90": "부분표본 일치도 90백분위(진단)",
    "weight_acceptability": "가중치 시나리오 선정률(민감도)",
    "weight_acceptability_mcse": "가중치 시나리오 선정률 Monte Carlo 표준오차",
    "weight_score_p10": "가중치 시나리오 점수 10백분위",
    "weight_score_p90": "가중치 시나리오 점수 90백분위",
    "bootstrap_gate_pass_rate": "Bootstrap 구조 관문 통과율",
    "bootstrap_coverage_p025": "Bootstrap 분석 포함률 2.5백분위",
    "bootstrap_coverage_p975": "Bootstrap 분석 포함률 97.5백분위",
    "bootstrap_balance_p025": "Bootstrap 토픽 크기 균형 2.5백분위",
    "bootstrap_min_topic_share_p025": "Bootstrap 최소 토픽 비율 2.5백분위",
    "penalty": "품질 감점",
}



def methodology_notes(package: AnalysisPackage) -> list[str]:
    """보고서의 방법 설명. 이 결과에서 실제로 한 계산만 적는다."""
    rec = package.recommendation.recommended
    params, metrics = rec.params, rec.metrics
    if not package.recommendation.valid_response_count:
        return ["분석할 응답이 없어 토픽 후보를 비교하거나 진단하지 않았습니다."]
    notes = ["토픽 수 후보는 군집 분리도, 키워드 동시출현 기반 해석 가능성, 분석 포함률, 키워드 다양성, 라벨 해석 가능성, "
             "토픽 크기 균형을 결합한 휴리스틱 점수로 비교했습니다. 통계적으로 검증된 최적값이나 정확도가 아니므로 "
             "대표 응답과 함께 담당자가 검토해야 합니다."]
    if params.get("selected_by_user"):
        notes.append("이 결과의 토픽 수는 점수로 고른 권장안이 아니라 담당자가 고른 대안입니다.")
    if params.get("weight_sensitivity_scenarios"):
        notes.append(f"가중치 시나리오 선정률은 가중치를 정한 범위에서 바꾼 {params['weight_sensitivity_scenarios']}개 조합에서 "
                     "같은 후보가 선택된 비율이며 정확도 확률이 아닙니다.")
    if params.get("bootstrap_repeats") and "bootstrap_gate_pass_rate" in metrics:
        notes.append(f"Bootstrap 구조 관문 통과율은 현재 배정을 두고 {params['bootstrap_repeats']}회 다시 뽑은 진단이며 "
                     "모집단 타당성이나 검정력이 아닙니다.")
    if params.get("resampling_status") == "evaluated":
        notes.append(f"부분표본 일치도는 응답의 {params.get('resampling_fraction', 0.8):.0%}로 {params.get('resampling_successful_repeats')}회 "
                     "다시 적합해 견준 사후 진단이며 권장 점수에는 포함되지 않습니다.")
    skipped = [name for name, done in (("bootstrap", "bootstrap_gate_pass_rate" in metrics),
                                       ("부분표본 재적합", params.get("resampling_status") == "evaluated")) if not done]
    if skipped:
        notes.append(f"이 결과에는 {', '.join(skipped)} 진단을 하지 않았습니다.")
    return notes


def export_excel(package: AnalysisPackage, path: str | Path) -> Path:
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    workbook = Workbook()
    ws = workbook.active
    ws.title = "원자료_토픽배정"
    _write_overview(workbook.create_sheet("요약", 0), package)
    workbook.active = 0
    _write_assigned_rows(ws, package)
    _write_topic_summary(workbook.create_sheet("토픽요약"), package)
    _write_representatives(workbook.create_sheet("대표의견"), package)
    _write_cross_analysis(workbook.create_sheet("교차분석"), package)
    _write_model_settings(workbook.create_sheet("모델설정"), package)
    _write_user_edits(workbook.create_sheet("편집이력"), package)
    _write_sentiment_summary(workbook.create_sheet("감정분포"), package)
    for sheet in workbook.worksheets:
        _style_sheet(sheet)
    workbook.save(target)
    return target


def export_word(package: AnalysisPackage, path: str | Path) -> Path:
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    document_xml = _document_xml(package)
    with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("[Content_Types].xml", _content_types_xml())
        zf.writestr("_rels/.rels", _rels_xml())
        zf.writestr("word/document.xml", document_xml)
        zf.writestr("word/styles.xml", _styles_xml())
        zf.writestr("word/_rels/document.xml.rels", _document_rels_xml())
    return target


def export_powerpoint(package: AnalysisPackage, path: str | Path) -> Path:
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    prs = Presentation()
    prs.core_properties.title = f"{package.project.get('name', 'Survey Insight')} topic report"
    prs.core_properties.subject = "AI survey free-response topic modeling"
    prs.core_properties.comments = package.methodology_note
    _ppt_title_slide(prs, package)
    _ppt_summary_slide(prs, package)
    _ppt_topics_slide(prs, package)
    if any(topic.sentiment_distribution for topic in package.selected_topics):
        _ppt_sentiment_slide(prs, package)
    _ppt_representatives_slide(prs, package)
    _ppt_methodology_slide(prs, package)
    prs.save(target)
    return target


SENTIMENT_KO = {"positive": "긍정", "neutral": "중립", "negative": "부정", "mixed": "혼합", "excluded": "제외", "unknown": "판단 못함"}
REVIEW_KO = {"not_reviewed": "아직 검토하지 않음", "approved": "검토 완료", "reviewed": "검토 완료",
             "changes_pending_review": "검토 뒤 고쳐서 다시 검토 필요", "needs_changes": "수정 필요",
             "changes_requested": "수정 필요", "rejected": "사용하지 않기로 함"}
COLUMN_LABELS = {
    "row_index": "응답 순번", "redacted_text": "응답(개인정보 가림)", "privacy_review_flags": "개인정보 확인 필요",
    "topic_id": "토픽 번호", "topic_label": "토픽 이름", "topic_tokens": "분석에 쓴 단어",
    "topic_exclusion_reason": "분류하지 않은 까닭", "membership_score": "소속도", "score_method": "소속도 계산 방식",
    "needs_review": "검토 필요", "sentiment_label": "감정", "sentiment_score": "감정 점수",
    "sentiment_status": "감정 근거 상태", "sentiment_evidence": "감정 근거", "sentiment_method": "감정 분석 방식",
    "sentiment_needs_review": "감정 검토 필요", "review_reasons": "감정 검토 까닭",
    "source_row_indices": "원본 응답 순번", "source_message_count": "원본 메시지 수",
    "source_row_mapping_status": "원본 순번 기록", "label": "토픽 이름", "summary": "요약",
    "plain_language_summary": "쉽게 읽는 해석", "suggested_action": "대응 방안", "count": "건수", "share": "비율",
    "sentiment_plain_language": "감정 해석", "urgency_score": "처리 우선도", "keywords": "주요 단어",
    "positive_count": "긍정", "neutral_count": "중립", "unknown_count": "판단 못함", "negative_count": "부정", "mixed_count": "혼합",
    "neutral_or_unknown_count": "중립·판단 못함",
    "sentiment_evidence_coverage": "감정 근거 포함률", "sentiment_distribution_method": "감정 집계 방식",
    "scope": "범위", "positive": "긍정", "neutral": "중립", "negative": "부정", "mixed": "혼합",
    "evidence_coverage": "근거 포함률", "analyzed_count": "분석한 건수", "distribution_method": "집계 방식",
    "analysis_unit": "분석 단위", "needs_review_count": "감정 검토 필요 건수",
    "review_reason_counts": "감정 검토 까닭별 건수", "rank": "순서", "representative_response": "대표 응답",
    "group_column": "그룹", "group_value": "값", "display_count": "건수", "suppressed": "숨김",
    "negative_band": "부정 비중(대략)",
    "field": "항목", "value": "값", "timestamp": "시각", "user_id": "고친 사람", "edit_type": "고친 내용",
    "before": "고치기 전", "after": "고친 뒤",
}


CODE_KO = {
    "no_topic_terms": "주제 단어 없음", "user_excluded_topic": "담당자가 뺀 토픽", "user_unassigned": "담당자가 미분류로 옮김",
    "normalized_nmf_weight": "NMF 가중치 비율", "lda_posterior": "LDA 확률", "normalized_topic_weight": "토픽 가중치 비율",
    "relative_centroid_similarity": "토픽 중심과 가까운 정도", "membership_conditional_on_retained_topics": "남은 토픽 안에서 다시 계산",
    "merged_model_membership": "합친 토픽의 소속도 합", "user_assigned": "담당자가 옮김(값은 모델이 잰 소속도)", "not_assigned": "배정하지 않음",
    "matched": "감정 낱말 있음", "request_only": "요청·가정 표현만 있음", "no_match": "감정 낱말 없음", "not_analyzed": "분석하지 않음",
    "explicit_name_context": "이름 표시", "explicit_address_context": "주소 표시", "national_id_context": "주민등록번호 언급",
    "financial_account_context": "계좌번호 언급", "recorded": "있음", "not_recorded": "없음",
    "response": "응답", "context_segment": "대화 맥락", "document_lexicon": "응답별 감정사전 집계",
    "korean_morph_lexicon_v1": "형태소·감정사전·부정문 규칙", "korean_surface_lexicon_fallback": "감정사전 표면형 대조(대체 분석)", "not_available_in_stored_result": "저장 결과에 없음",
}
EDIT_KO = {"rename_topic": "토픽 이름 바꾸기", "move_responses": "응답 옮기기", "merge_topics": "토픽 합치기", "exclude_topic": "토픽 빼기",
           "select_candidate": "다른 토픽 수 고르기", "replace_representative": "대표 의견 바꾸기", "record_review": "담당자 검토 기록"}


def _code(value: Any) -> Any:
    return CODE_KO.get(value, value) if isinstance(value, str) else value


def _reasons_text(reasons: Any) -> str:
    """검토 까닭 목록이나 까닭별 건수를 읽을 수 있는 말로."""
    if isinstance(reasons, dict):
        return ", ".join(f"{REVIEW_REASON_KO.get(key, key)} {count}건" for key, count in reasons.items()) or "없음"
    return ", ".join(REVIEW_REASON_KO.get(reason, reason) for reason in reasons)


def _evidence_text(spans: list[dict[str, Any]]) -> str:
    parts = []
    for span in spans:
        weight = span.get("weight") or 0
        note = {"request": "요청", "urgency": "급함"}.get(span.get("kind")) or (f"{weight:+g}" if weight else "감정으로 세지 않음")
        parts.append(f"{evidence_label(span['term'])}({note}{', 부정 표현 반영' if span.get('negated') else ''})")
    return ", ".join(parts)


def local_time(value: Any) -> str:
    """저장한 시각은 세계시라 그대로 실으면 9시간 이르게 읽힌다. 이 PC의 시각으로 바꾼다."""
    try:
        moment = datetime.fromisoformat(str(value))
    except ValueError:
        return str(value or "")
    return (moment.astimezone() if moment.tzinfo else moment).strftime("%Y-%m-%d %H:%M")


def review_text(review: dict[str, Any]) -> str:
    """검토 상태에 누가 언제 검토했는지를 붙인다."""
    status = str(review.get("status") or "not_reviewed")
    who = ", ".join(part for part in (str(review.get("reviewer") or ""), local_time(review.get("reviewed_at"))) if part)
    before = "앞 검토: " if status == "changes_pending_review" else ""
    return REVIEW_KO.get(status, status) + (f"({before}{mask_pii(who)[0]})" if who else "")


def _external_ai_text(package: AnalysisPackage) -> str:
    provider = str(package.project.get("llm_provider") or "none")
    if provider == "none":
        return "쓰지 않음"
    config = PROVIDER_CONFIGS.get("openai_compatible" if provider == "custom" else provider)
    result = {"enhanced": "해석에 반영함", "missing_key": "키가 없어 보내지 않음",
              "local_fallback": "실패해 이 PC의 분석만 씀"}.get(str(package.project.get("llm_interpretation_status")), "결과 기록 없음")
    return f"{config.display_name if config else provider}에 개인정보를 가린 응답을 보내도록 설정함({result})"


def report_facts(package: AnalysisPackage) -> list[tuple[str, str]]:
    """결재 문서에서 확인할 사실. 적지 않은 조사 기간은 지어내지 않고 뺀다."""
    project = package.project
    source, sheet, column = (mask_pii(str(value or ""))[0] for value in (
        project.get("source_name"), package.dataset_profile.sheet_name, package.text_column))
    review = _human_review(package)
    facts = [
        ("조사 기간", str(project.get("survey_period") or "")),
        ("분석한 날", local_time(package.created_at)),
        ("분석한 파일", f"{source} ({sheet} 시트)" if source and sheet else source),
        ("분석한 열", column),
        ("분석 번호", package.recommendation.run_id or ""),
        ("외부 AI", _external_ai_text(package)),
        ("담당자 검토", review_text(review)),
        ("검토 의견", mask_pii(str(review.get("notes") or ""))[0]),
    ]
    return [(name, value) for name, value in facts if value]


def _project_name(package: AnalysisPackage) -> str:
    return mask_pii(str(package.project.get("name") or "설문 자유응답 분석"))[0]


def report_file_name(package: AnalysisPackage) -> str:
    """내려받은 폴더에서 바로 알아보게 프로젝트 이름과 분석한 날로 짓는다."""
    name = re.sub(r'[\\/:*?"<>|\x00-\x1f]+', " ", _project_name(package))
    name = re.sub(r"\s+", " ", name).strip(" .")[:60].strip(" .")
    return f"{name or '설문 자유응답 분석'}_{local_time(package.created_at)[:10].replace('-', '')}"


def _topic_brief(topic: dict[str, Any], quote: bool) -> str:
    text = f"{topic.get('topic_id')} {topic.get('label')}({topic.get('count')}건)"
    quotes = topic.get("representative_responses") or []
    return f'{text} "{quotes[0]}"' if quote and quotes else text


def edit_change(edit: Any) -> tuple[str, str]:
    """고치기 전과 뒤를 바뀐 토픽만 골라 적는다. 전체 기록은 분석 DB에 그대로 있다."""
    before, after = edit.before or {}, edit.after or {}
    if edit.edit_type == "record_review":
        old, new = before.get("human_review") or {}, after.get("human_review") or {}
        notes = f" 의견: {new['notes']}" if new.get("notes") else ""
        return review_text(old), review_text(new) + notes
    old_topics, new_topics = before.get("topics") or [], after.get("topics") or []
    if edit.edit_type == "select_candidate":
        return tuple(f"토픽 {len(topics)}개: " + ", ".join(_topic_brief(topic, False) for topic in topics)
                     for topics in (old_topics, new_topics))
    quote = edit.edit_type == "replace_representative"

    def changed(topics: list[dict[str, Any]], others: list[dict[str, Any]]) -> str:
        known = {topic.get("topic_id"): topic for topic in others}
        fields = ("label", "count", "summary", "representative_responses")
        return ", ".join(_topic_brief(topic, quote) for topic in topics
                         if any(topic.get(name) != known.get(topic.get("topic_id"), {}).get(name) for name in fields))

    removed = "결과에서 뺌(응답은 미분류로 셈)" if edit.edit_type == "exclude_topic" else ""
    moved = after.get("moved") or {}
    rows = moved.get("rows") or []
    note = (f"옮긴 응답: {', '.join(rows[:20])}{f' 외 {len(rows) - 20}건' if len(rows) > 20 else ''}. "
            f"옮긴 곳: {moved.get('to')}. ") if rows else ""
    return changed(old_topics, new_topics), note + (changed(new_topics, old_topics) or removed)


def _labels(*names: str) -> list[str]:
    return [COLUMN_LABELS[name] for name in names]


def sentiment_label_ko(label: str | None) -> str:
    return SENTIMENT_KO.get(str(label or "neutral").lower(), str(label))


def topic_sentiment_ko(topic: Any) -> str:
    """토픽의 대표 감정. 중립이 가장 많은 토픽은 대개 감정 낱말이 없는 응답이 많은 것이라 '중립'으로 적지 않는다."""
    return "뚜렷하지 않음" if topic.sentiment_label == "neutral" else sentiment_label_ko(topic.sentiment_label)


def _sentiment_columns(distribution: dict[str, int], unknown: int | None) -> list[Any]:
    """긍정, 중립, 판단 못함, 부정, 혼합. 나눠 세지 않은 옛 결과는 '판단 못함'을 비우고 중립에 합쳐 둔다."""
    counts = [count for _, count in sentiment_breakdown(distribution, unknown)]
    return counts if unknown is not None else [*counts[:2], None, *counts[2:]]


def report_topics(package: AnalysisPackage) -> list[Any]:
    """보고서 세 가지에서 같은 순서(건수 많은 순)로 싣는다."""
    return sorted(package.selected_topics, key=lambda topic: -topic.count)


def _shorten(text: Any, limit: int) -> str:
    value = " ".join(str(text).split())
    return value if len(value) <= limit else value[: limit - 1] + "\u2026"


def response_tally(package: AnalysisPackage) -> dict[str, int]:
    """전체 = 무응답 + 토픽 합계 + 미분류가 항상 맞는 건수표."""
    topic_ids = {topic.topic_id for topic in package.selected_topics}
    placed = {a.document_id for a in package.assignments if a.topic_id in topic_ids and not a.is_outlier}
    total = len(package.documents)
    no_opinion = sum(doc.is_no_opinion or not doc.redacted_text for doc in package.documents)
    return {"total": total, "no_opinion": no_opinion, "placed": len(placed),
            "unassigned": total - no_opinion - len(placed)}


def _tally_note(package: AnalysisPackage) -> str:
    tally = response_tally(package)
    unit = _analysis_unit_label(package)
    return (f"전체 {unit} {tally['total']}건 = 토픽 합계 {tally['placed']}건 + 미분류 {tally['unassigned']}건 "
            f"+ 무응답 {tally['no_opinion']}건. 토픽 비율은 {_share_basis(package)}건을 100%로 계산했습니다.")


def _share_basis(package: AnalysisPackage) -> int:
    """토픽 비율에서 100%로 본 건수. 자연 군집처럼 미분류를 남기는 안은 미분류까지 넣어 계산한다."""
    placed = response_tally(package)["placed"]
    for basis in (placed, package.recommendation.valid_response_count):
        if basis and all(abs(topic.share - topic.count / basis) < 0.0006 for topic in package.selected_topics):
            return basis
    return placed


def _write_overview(ws: Any, package: AnalysisPackage) -> None:
    tally = response_tally(package)
    unit = _analysis_unit_label(package)
    _append_row(ws, ["항목", "값", "설명"])
    _append_row(ws, ["프로젝트", _project_name(package), ""])
    for name, value in report_facts(package):
        _append_row(ws, [name, value, ""])
    _append_row(ws, [f"전체 {unit}", tally["total"], "빈 행을 뺀 파일의 행 수" if unit == "응답" else "메시지를 묶은 대화 맥락 수"])
    _append_row(ws, ["무응답", tally["no_opinion"], "빈칸, '없음', '해당 없음' 등"])
    _append_row(ws, ["토픽 합계", tally["placed"], f"아래 토픽 건수의 합. 토픽 비율은 {_share_basis(package)}건을 100%로 계산했습니다"])
    _append_row(ws, ["미분류", tally["unassigned"], "주제 단어가 없거나, 토픽에 들지 않았거나, 담당자가 제외한 토픽의 응답"])
    if package.group_columns:
        _append_row(ws, ["소수 집단 가림", "5건 미만", "부서·직급 등을 합쳐 5건 미만인 줄은 응답자가 드러날 수 있어 그룹 값을 가렸습니다. "
                         "교차분석에서 한 집단만 숨기면 합계에서 빼 알 수 있으므로 다음으로 작은 집단도 숨겼습니다. "
                         "감정에 5건 미만인 칸이 있으면 건수 대신 부정 의견의 대략 비중만 적었습니다"])
        _append_row(ws, ["나눠 줄 때", "워드·PPT 사용", "원자료_토픽배정 시트에는 응답 글과 소속이 나란히 있어, 이 파일을 그대로 주면 숨긴 건수를 셀 수 있습니다"])
        if _has_structural_edits(package):
            _append_row(ws, ["앞서 준 보고서", "새 보고서로 교체", "토픽을 고치기 전과 뒤의 건수를 견주면 숨긴 집단의 건수를 알 수 있습니다"])
    _append_row(ws, [])
    _append_row(ws, ["토픽", "건수", "비율", "키워드"])
    for topic in sorted(package.selected_topics, key=lambda item: -item.count):
        _append_row(ws, [f"{topic.topic_id} {topic.label}", topic.count, topic.share, ", ".join(topic.keywords[:5])])
        ws.cell(ws.max_row, 3).number_format = "0.0%"


def _write_assigned_rows(ws: Any, package: AnalysisPackage) -> None:
    assignment_by_doc = {assignment.document_id: assignment.topic_id for assignment in package.assignments}
    assignments = {assignment.document_id: assignment for assignment in package.assignments}
    topic_label = {topic.topic_id: topic.label for topic in package.selected_topics}
    group_values = row_group_values(package.documents, package.group_columns)
    headers = ["row_index", "redacted_text", "privacy_review_flags", "topic_id", "topic_label",
               "topic_tokens", "topic_exclusion_reason", "membership_score", "score_method", "needs_review",
               "sentiment_label", "sentiment_score", "sentiment_status", "sentiment_evidence",
               "sentiment_needs_review", "review_reasons"]
    chat = _is_chat_analysis(package)
    if chat:
        headers += ["source_row_indices", "source_message_count", "source_row_mapping_status"]
    _append_row(ws, [*_labels(*headers), "원본 파일 행", *package.group_columns])
    for doc in package.documents:
        topic_id = assignment_by_doc.get(doc.id, "")
        assignment = assignments.get(doc.id)
        sentiment = doc.sentiment
        doubtful = bool(sentiment.get("needs_review")) and not only_lacks_evidence(sentiment)
        answered = bool(doc.redacted_text) and not doc.is_no_opinion
        unknown = "미기록" if answered else ""
        _append_row(ws,
            [
                doc.row_index,
                doc.redacted_text,
                ", ".join(str(_code(flag)) for flag in doc.privacy_review_flags),
                topic_id,
                topic_label.get(topic_id, ""),
                ", ".join(doc.topic_tokens),
                _code(doc.topic_exclusion_reason) if answered else "무응답",
                assignment.probability if assignment else None,
                _code(assignment.score_method if assignment else "not_assigned") if answered else "",
                "필요" if doubtful or (assignment and assignment.needs_review) else "",
                sentiment_label_ko(shown_label(sentiment) or "excluded") if answered else "",
                sentiment.get("polarity_score"),
                _code(sentiment.get("evidence_status", "not_analyzed")) if answered else "",
                _evidence_text(sentiment.get("evidence_spans") or []),
                ("필요" if doubtful else "") if "needs_review" in sentiment else unknown,
                _reasons_text(sentiment["review_reasons"]) if "review_reasons" in sentiment else unknown,
                *([", ".join(str(row) for row in doc.metadata.get("_source_row_indices", [])),
                   doc.metadata.get("_source_message_count"),
                   _code("recorded" if "_source_row_indices" in doc.metadata else "not_recorded")] if chat else []),
                doc.source_row,
                *group_values[doc.id],
            ]
        )


def _write_topic_summary(ws: Any, package: AnalysisPackage) -> None:
    _append_row(ws, _labels(
        "topic_id",
        "label",
        "summary",
        "plain_language_summary",
        "suggested_action",
        "count",
        "share",
        "sentiment_label",
        "sentiment_plain_language",
        "sentiment_score",
        "urgency_score",
        "sentiment_evidence",
        "sentiment_method",
        "keywords",
        "positive_count", "neutral_count", "unknown_count", "negative_count", "mixed_count", "sentiment_evidence_coverage",
        "sentiment_distribution_method",
    ))
    for topic in package.selected_topics:
        _append_row(ws, [
            topic.topic_id,
            topic.label,
            topic.summary,
            _optional_text(topic, "plain_language_summary"),
            _optional_text(topic, "suggested_action"),
            topic.count,
            topic.share,
            topic_sentiment_ko(topic),
            _optional_text(topic, "sentiment_plain_language"),
            topic.sentiment_score,
            topic.urgency_score,
            ", ".join(topic.sentiment_evidence),
            _code(topic.sentiment_method),
            ", ".join(topic.keywords),
            *_sentiment_columns(topic.sentiment_distribution, topic.sentiment_unknown_count),
            topic.sentiment_evidence_coverage,
            _code(topic.sentiment_distribution_method),
        ])


def _write_sentiment_summary(ws: Any, package: AnalysisPackage) -> None:
    _append_row(ws, _labels("scope", "positive", "neutral", "unknown_count", "negative", "mixed", "evidence_coverage", "analyzed_count", "distribution_method"))
    summary = _sentiment_summary_with_units(package)
    counts = summary.get("label_counts", {})
    _append_row(ws, [f"전체 유효 {_analysis_unit_label(package)}", *_sentiment_columns(counts, summary.get("no_evidence_count")),
               summary.get("evidence_coverage", 0), summary.get("analyzed_count", 0), _code(summary.get("source", "document_lexicon"))])
    for topic in package.selected_topics:
        _append_row(ws, [f"{topic.topic_id} {topic.label}",
                   *_sentiment_columns(topic.sentiment_distribution, topic.sentiment_unknown_count),
                   topic.sentiment_evidence_coverage, sum(topic.sentiment_distribution.values()),
                   _code(topic.sentiment_distribution_method if topic.sentiment_distribution else "not_available_in_stored_result")])
    _append_row(ws, [])
    _append_row(ws, ["주의", UNKNOWN_NOTE])
    _append_row(ws, [COLUMN_LABELS["analysis_unit"], _code(summary.get("analysis_unit", "response"))])
    _append_row(ws, [COLUMN_LABELS["source_message_count"], summary.get("source_message_count")])
    _append_row(ws, ["집계 단위 설명", _analysis_unit_note(package)])
    review = _sentiment_review_details(package)
    _append_row(ws, [COLUMN_LABELS["needs_review_count"], review["count"] if review["count"] is not None else "미기록"])
    _append_row(ws, [COLUMN_LABELS["review_reason_counts"], _reasons_text(review["reasons"]) if review["reasons"] is not None else "미기록"])
    _append_row(ws, ["감정 문맥 검토", _sentiment_review_note(package)])
    for key, value in summary.get("lexicon", {}).items():
        _append_row(ws, [f"lexicon.{key}", value])
    for key, value in package.recommendation.analysis_diagnostics.items():
        _append_row(ws, [f"preprocessing.{key}", json.dumps(value, ensure_ascii=False) if isinstance(value, (dict, list)) else value])


def _write_representatives(ws: Any, package: AnalysisPackage) -> None:
    _append_row(ws, _labels("topic_id", "topic_label", "rank", "representative_response"))
    for topic in package.selected_topics:
        for idx, response in enumerate(topic.representative_responses, start=1):
            _append_row(ws, [topic.topic_id, topic.label, idx, mask_pii(response)[0]])


def _write_cross_analysis(ws: Any, package: AnalysisPackage) -> None:
    _append_row(ws, _labels("group_column", "group_value", "topic_id", "topic_label", "display_count", "share", "suppressed",
               "negative_band", "positive_count", "neutral_or_unknown_count", "negative_count", "mixed_count"))
    if _is_chat_analysis(package):
        _append_row(ws, ["주의", "대화 맥락에는 여러 작성자가 포함될 수 있어 작성자별 교차표는 내보내지 않습니다."])
        return
    for row in _export_cross_rows(package):
        _append_row(ws,
            [
                row.get("group_column"),
                row.get("group_value"),
                row.get("topic_id"),
                row.get("topic_label"),
                None if row.get("suppressed") else row.get("display_count"),
                None if row.get("suppressed") else row.get("share"),
                "숨김" if row.get("suppressed") else "",
                row.get("negative_band"),
                *[(row.get("sentiment_counts") or {}).get(label) if not row.get("suppressed") else None
                  for label in ("positive", "neutral", "negative", "mixed")],
            ]
        )


def _write_model_settings(ws: Any, package: AnalysisPackage) -> None:
    rec = package.recommendation
    _append_row(ws, _labels("field", "value"))
    _append_row(ws, ["mode", rec.mode])
    _append_row(ws, ["valid_response_count", rec.valid_response_count])
    _append_row(ws, ["allowed_topic_range", f"{rec.allowed_topic_range[0]}-{rec.allowed_topic_range[1]}"])
    _append_row(ws, ["minimum_topic_size", rec.minimum_topic_size])
    _append_row(ws, ["recommended_topic_count", rec.recommended.topic_count])
    _append_row(ws, ["recommended_score (복합 평가값·휴리스틱)", rec.recommended.score])
    _append_row(ws, ["analysis_seed", package.project.get("analysis_seed", 42)])
    _append_row(ws, ["engine", rec.recommended.params.get("engine")])
    _append_row(ws, ["feature_space", rec.recommended.params.get("feature_space")])
    _append_row(ws, ["metric_profile", rec.recommended.params.get("metric_profile")])
    _append_row(ws, ["quality_gate_passed", rec.recommended.params.get("quality_gate_passed")])
    _append_row(ws, ["diagnostics_status", rec.recommended.params.get("diagnostics_status", "original_model")])
    _append_row(ws, ["metric_scope", "편집 전 원본 후보" if _has_structural_edits(package) else "현재 원본 후보"])
    _append_row(ws, ["weight_sensitivity_profile", rec.recommended.params.get("weight_sensitivity_profile")])
    _append_row(ws, ["weight_sensitivity_scenarios", rec.recommended.params.get("weight_sensitivity_scenarios")])
    _append_row(ws, ["weight_multiplier_range", str(rec.recommended.params.get("weight_multiplier_range"))])
    _append_row(ws, ["bootstrap_profile", rec.recommended.params.get("bootstrap_profile")])
    _append_row(ws, ["bootstrap_repeats", rec.recommended.params.get("bootstrap_repeats")])
    _append_row(ws, ["resampling_repeats", rec.recommended.params.get("resampling_repeats")])
    _append_row(ws, ["human_review.status", review_text(_human_review(package))])
    _append_row(ws, ["privacy_review_flag_count", package.project.get("privacy_review_flag_count", 0)])
    for key, value in rec.recommended.metrics.items():
        _append_row(ws, [f"metric.{key} ({METRIC_LABELS.get(key, key)})", value])
    for interval in rec.recommended.params.get("bootstrap_topic_share_intervals", []):
        _append_row(ws,
            [
                f"bootstrap.topic_share.{interval.get('topic_id')}",
                f"estimate={interval.get('estimate')}, p025={interval.get('p025')}, p975={interval.get('p975')}",
            ]
        )
    _append_row(ws, ["text_column", package.text_column])
    _append_row(ws, ["methodology_note", package.methodology_note])
    for label, value in _recommendation_explanations(rec):
        _append_row(ws, [label, value])
    for warning in rec.warnings:
        _append_row(ws, ["warning", warning])


def _write_user_edits(ws: Any, package: AnalysisPackage) -> None:
    _append_row(ws, _labels("timestamp", "user_id", "edit_type", "before", "after"))
    for edit in package.user_edits:
        _append_row(ws, [local_time(edit.timestamp), mask_pii(str(edit.user_id))[0], EDIT_KO.get(edit.edit_type, edit.edit_type),
                         *[mask_pii(text)[0] for text in edit_change(edit)]])


def _append_row(ws: Any, values: list[Any]) -> None:
    # OOXML text cannot contain these control characters. All text is explicitly
    # stored as a string, including =formula and #N/A-like survey responses.
    cells = []
    for value in values:
        cell = Cell(ws, value=_xml_text(value) if isinstance(value, str) else value)
        if isinstance(value, str):
            cell.data_type = "s"
        cells.append(cell)
    ws.append(cells)


def _style_sheet(ws: Any) -> None:
    header_fill = PatternFill("solid", fgColor="E8F0FE")
    for cell in ws[1]:
        cell.font = Font(bold=True)
        cell.fill = header_fill
        cell.alignment = Alignment(vertical="center", wrap_text=True)
    body_alignment = Alignment(vertical="top", wrap_text=True)
    for row in ws.iter_rows(min_row=2):
        for cell in row:
            cell.alignment = body_alignment
    for idx, column_cells in enumerate(ws.columns, start=1):
        width = min(60, max(10, max(len(str(cell.value or "")) for cell in column_cells[:50]) + 2))
        ws.column_dimensions[get_column_letter(idx)].width = width
    ws.freeze_panes = "A2"


def _ppt_title_slide(prs: Presentation, package: AnalysisPackage) -> None:
    slide = prs.slides.add_slide(prs.slide_layouts[0])
    slide.shapes.title.text = _project_name(package)
    subtitle = slide.placeholders[1]
    facts = dict(report_facts(package))
    subtitle.text = (
        "AI 설문 자유응답 토픽모델링 분석\n"
        f"{package.recommendation.mode} · 유효 {_analysis_unit_label(package)} {package.recommendation.valid_response_count}건\n"
        + " · ".join(f"{name} {facts[name]}" for name in ("조사 기간", "분석한 날") if name in facts)
    )


def _ppt_summary_slide(prs: Presentation, package: AnalysisPackage) -> None:
    slide = _ppt_blank_slide(prs, "주요 결과")
    rec = package.recommendation.recommended
    unit = _analysis_unit_label(package)
    top = [f"{topic.label} {topic.count}건({topic.share:.1%})" for topic in report_topics(package)[:3]]
    lines = [
        _tally_note(package),
        *([f"{unit}이 많은 토픽: " + ", ".join(top)] if top else []),
        _topic_count_note(package),
        *[f"{name}: {_shorten(value, 120)}" for name, value in report_facts(package)
          if name in {"분석한 파일", "분석한 열", "외부 AI", "담당자 검토", "검토 의견"}],
        _sentiment_review_note(package),
        *[_shorten(warning, 120) for warning in package.recommendation.warnings[:2]],
    ]
    _ppt_bullets(slide, lines, left=0.5, top=1.3, width=9.0, height=5.0)
    _ppt_note(slide, package.methodology_note)


def _topic_count_note(package: AnalysisPackage) -> str:
    rec = package.recommendation.recommended
    if _has_structural_edits(package):
        return f"담당자가 고친 뒤 토픽은 {rec.topic_count}개입니다. 고치기 전 원본 평가값은 {rec.score:.2f}입니다."
    if rec.params.get("selected_by_user"):
        return f"담당자가 고른 토픽 수는 {rec.topic_count}개입니다(자동 권장안이 아님). 복합 평가값(휴리스틱)은 {rec.score:.2f}입니다."
    return f"권장 토픽 수는 {rec.topic_count}개이며 복합 평가값(휴리스틱)은 {rec.score:.2f}입니다."


def _ppt_paged_table(prs: Presentation, title: str, headers: list[str], rows: list[list[str]],
                     widths: list[float], top: float = 1.25, per_page: int = 8) -> list[Any]:
    """토픽이 많으면 장을 나눠 모두 싣는다. 몇 개만 싣고 끝내면 빠진 토픽을 알 수 없다."""
    pages = [rows[start:start + per_page] for start in range(0, len(rows), per_page)] or [[]]
    slides = []
    for number, page in enumerate(pages, start=1):
        slide = _ppt_blank_slide(prs, title if len(pages) == 1 else f"{title} ({number}/{len(pages)})")
        shape = slide.shapes.add_table(len(page) + 1, len(headers), Inches(0.4), Inches(top),
                                       Inches(sum(widths)), Inches(0.42 + 0.5 * len(page)))
        for index, width in enumerate(widths):
            shape.table.columns[index].width = Inches(width)
        for row_index, values in enumerate([headers, *page]):
            for column, value in enumerate(values):
                cell = shape.table.cell(row_index, column)
                cell.text = value
                if row_index == 0:
                    _ppt_cell_header(cell)
                else:
                    _ppt_cell_body(cell, center=0 < column and len(value) < 12)
        slides.append(slide)
    return slides


def _ppt_sentiment_slide(prs: Presentation, package: AnalysisPackage) -> None:
    rows = [[_shorten(f"{topic.topic_id} {topic.label}", 28),
             *["-" if count is None else str(count)
               for count in _sentiment_columns(topic.sentiment_distribution, topic.sentiment_unknown_count)],
             f"{topic.sentiment_evidence_coverage:.0%}"] for topic in report_topics(package)]
    slides = _ppt_paged_table(prs, f"{_analysis_unit_label(package)}별 감정사전 집계",
                              ["토픽", "긍정", "중립", "판단 못함", "부정", "혼합", "근거 포함률"], rows,
                              [2.8, 1.0, 1.0, 1.2, 1.0, 1.0, 1.2], top=1.75)
    for slide in slides:
        _ppt_bullets(slide, [_sentiment_review_note(package)], left=0.4, top=1.15, width=9.2, height=0.5, font_size=12)
        _ppt_bullets(slide, ["토픽 요약 감정이나 외부 AI 해석이 아니라 응답 하나하나를 감정사전으로 판정해 더한 값입니다.",
                             _analysis_unit_note(package)], left=0.4, top=6.35, width=9.2, height=0.9, font_size=11)


def _ppt_topics_slide(prs: Presentation, package: AnalysisPackage) -> None:
    rows = [[_shorten(f"{topic.topic_id} {topic.label}", 40), str(topic.count), f"{topic.share:.1%}",
             topic_sentiment_ko(topic), f"{topic.urgency_score:.2f}",
             _shorten(", ".join(topic.keywords[:6]), 60)] for topic in report_topics(package)]
    _ppt_paged_table(prs, "주요 토픽",
                     ["토픽", f"{_analysis_unit_label(package)} 수", "비율", "감정 신호", "처리 우선도", "주요 단어"],
                     rows, [2.6, 0.9, 0.9, 1.1, 1.1, 2.6])


def _ppt_representatives_slide(prs: Presentation, package: AnalysisPackage) -> None:
    topics = [topic for topic in report_topics(package) if topic.representative_responses]
    if not topics:
        slide = _ppt_blank_slide(prs, "대표 의견")
        _ppt_bullets(slide, ["대표 의견을 생성할 유효 응답이 없습니다."], left=0.5, top=1.3, width=9.0, height=1.0)
        return
    pages = [topics[start:start + 4] for start in range(0, len(topics), 4)]
    for number, page in enumerate(pages, start=1):
        slide = _ppt_blank_slide(prs, "대표 의견" if len(pages) == 1 else f"대표 의견 ({number}/{len(pages)})")
        lines = []
        for topic in page:
            lines.append(f"{_shorten(topic.label, 40)} ({topic.count}건)")
            lines.extend(f"\u201c{_shorten(mask_pii(text)[0], 90)}\u201d" for text in topic.representative_responses[:2])
        box = _ppt_bullets(slide, lines, left=0.5, top=1.25, width=9.0, height=5.6, font_size=14)
        for paragraph in box.text_frame.paragraphs:
            paragraph.font.bold = not paragraph.text.startswith("\u201c")
            paragraph.space_after = Pt(4)


def _ppt_methodology_slide(prs: Presentation, package: AnalysisPackage) -> None:
    slide = _ppt_blank_slide(prs, "방법론과 주의사항")
    rec = package.recommendation.recommended
    lines = [
        *methodology_notes(package),
        f"묶은 방법: {ENGINE_LABELS.get(str(rec.params.get('engine')), rec.params.get('engine')) or '기록 없음'}",
        f"허용 토픽 범위: {package.recommendation.allowed_topic_range[0]}-{package.recommendation.allowed_topic_range[1]}개",
        "표시 지표: 군집 품질 종합점수, 토픽 해석 가능성 점수, 군집 분리도, 분석 포함률, 토픽 키워드 다양성, 라벨 해석 가능성",
        "감정은 규칙·어휘 기반 신호이며 처리 우선도는 긴급성 판정이 아닙니다.",
        package.methodology_note,
    ]
    _ppt_bullets(slide, lines, left=0.5, top=1.25, width=9.0, height=5.8, font_size=13)


def _ppt_blank_slide(prs: Presentation, title: str) -> Any:
    slide = prs.slides.add_slide(prs.slide_layouts[5])
    heading = slide.shapes.title
    heading.left, heading.top, heading.width, heading.height = Inches(0.4), Inches(0.3), Inches(9.2), Inches(0.8)
    heading.text = title
    slide.shapes.title.text_frame.paragraphs[0].font.size = Pt(28)
    slide.shapes.title.text_frame.paragraphs[0].font.bold = True
    return slide


def _ppt_bullets(slide: Any, lines: list[str], left: float, top: float, width: float, height: float, font_size: int = 16) -> Any:
    box = slide.shapes.add_textbox(Inches(left), Inches(top), Inches(width), Inches(height))
    tf = box.text_frame
    tf.word_wrap = True
    for idx, line in enumerate(lines):
        paragraph = tf.paragraphs[0] if idx == 0 else tf.add_paragraph()
        paragraph.text = line
        paragraph.level = 0
        paragraph.font.size = Pt(font_size)
        paragraph.space_after = Pt(8)
    return box


def _ppt_note(slide: Any, text: str) -> None:
    box = slide.shapes.add_textbox(Inches(0.65), Inches(6.95), Inches(9.0), Inches(0.35))
    p = box.text_frame.paragraphs[0]
    p.text = text
    p.font.size = Pt(9)
    p.font.italic = True


def _ppt_cell_header(cell: Any) -> None:
    for paragraph in cell.text_frame.paragraphs:
        paragraph.font.bold = True
        paragraph.font.size = Pt(12)
        paragraph.alignment = PP_ALIGN.CENTER


def _ppt_cell_body(cell: Any, center: bool = False) -> None:
    for paragraph in cell.text_frame.paragraphs:
        paragraph.font.size = Pt(10)
        paragraph.alignment = PP_ALIGN.CENTER if center else PP_ALIGN.LEFT


def _document_xml(package: AnalysisPackage) -> str:
    body: list[str] = []
    body.append(_p(_project_name(package), style="Title"))
    body.append(_p("AI 설문 자유응답 토픽모델링 분석 보고서", style="Subtitle"))
    body.append(_table([["항목", "내용"], *[list(fact) for fact in report_facts(package)]], [2200, 8000]))
    body.append(_p(package.methodology_note))
    for warning in package.recommendation.warnings:
        body.append(_p(f"주의: {warning}", style="Warning"))
    body.append(_heading("요약", 1))
    body.append(
        _p(
            f"총 {package.dataset_profile.row_count}개 응답 중 "
            f"{package.recommendation.valid_response_count}개의 유효 {_analysis_unit_label(package)}을 분석했습니다. "
            + _topic_count_note(package)
        )
    )
    body.append(_p(_tally_note(package)))
    body.append(_p(_analysis_unit_note(package)))
    body.append(_p(_sentiment_review_note(package)))
    topics = report_topics(package)
    body.append(_heading("주요 토픽", 1))
    body.append(_table(
        [["토픽", f"{_analysis_unit_label(package)} 수", "비율", "감정 신호", "처리 우선도", "주요 단어"]]
        + [[f"{topic.topic_id} {topic.label}", str(topic.count), f"{topic.share:.1%}",
            f"{topic_sentiment_ko(topic)} ({topic.sentiment_score:+.2f})",
            f"{topic.urgency_score:.2f}", ", ".join(topic.keywords)] for topic in topics],
        [2500, 900, 900, 1500, 1100, 3300]))
    body.append(_heading("토픽별 해석과 대표 의견", 1))
    for topic in topics:
        body.append(_heading(f"{topic.topic_id} {topic.label}", 2))
        for label, value in _topic_plain_language_sections(topic):
            body.append(_p(f"{label}: {value}"))
        for response in topic.representative_responses:
            body.append(_p(mask_pii(response)[0], style="Quote"))
    tables = group_tables(package)
    if tables:
        body.append(_heading("응답자 특성별 토픽", 1))
        body.append(_p(GROUP_TABLE_NOTE))
    for table in tables:
        body.append(_heading(f"{table['group_column']}별 응답 건수", 2))
        for start in range(0, len(table["groups"]), 6):  # A4 세로에 한 번에 여섯 집단까지 들어간다.
            groups = table["groups"][start:start + 6]
            rows = [["토픽", *groups, "합계"]] + [
                [f"{topic['topic_id']} {topic['label']}", *map(_group_cell_text, topic["cells"][start:start + 6]), topic["count"]]
                for topic in table["topics"]
            ]
            width = 6900 // len(groups)
            body.append(_table(rows, [2500, *[width] * len(groups), 800]))
    body.append(_heading("분석 방법과 점수", 1))
    body.append(_p(f"분석 모드: {package.recommendation.mode}"))
    for label, value in _recommendation_explanations(package.recommendation):
        body.append(_heading(label, 2))
        body.append(_p(value))
    body.append(_heading("편집 전 원본 모델 진단" if _has_structural_edits(package) else "토픽 수를 정한 근거 점수", 2))
    body.append(_table([["표시 지표", "점수"]] + [
        [METRIC_LABELS.get(key, key), value] for key, value in package.recommendation.recommended.metrics.items()
    ], [7200, 3000]))
    body.extend(_p(note) for note in methodology_notes(package))
    return (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
        "<w:body>"
        + "".join(body)
        + '<w:sectPr><w:pgSz w:w="11906" w:h="16838"/><w:pgMar w:top="1134" w:right="850" w:bottom="1134" w:left="850"/></w:sectPr>'
        "</w:body></w:document>"
    )


def _optional_text(obj: Any, field_name: str) -> str:
    value = getattr(obj, field_name, "")
    if value is None:
        return ""
    if isinstance(value, (list, tuple)):
        return " ".join(str(item) for item in value if item)
    return str(value)


def _human_review(package: AnalysisPackage) -> dict[str, Any]:
    review = package.project.get("human_review")
    if isinstance(review, dict):
        return review
    return {"status": "not_reviewed"}


def _has_structural_edits(package: AnalysisPackage) -> bool:
    return package.recommendation.recommended.params.get("diagnostics_status") == "invalidated_by_user_edit"


def _analysis_unit_label(package: AnalysisPackage) -> str:
    return "대화 맥락" if _is_chat_analysis(package) else "응답"


def _is_chat_analysis(package: AnalysisPackage) -> bool:
    analysis_unit = package.recommendation.sentiment_summary.get("analysis_unit")
    return analysis_unit == "context_segment" or (analysis_unit is None and bool(package.project.get("chat_preprocessing")))


def _sentiment_summary_with_units(package: AnalysisPackage) -> dict[str, Any]:
    summary = dict(package.recommendation.sentiment_summary)
    summary.setdefault("analysis_unit", "context_segment" if _is_chat_analysis(package) else "response")
    chat = package.project.get("chat_preprocessing") or {}
    summary.setdefault("source_message_count", chat.get("retained_messages") if _is_chat_analysis(package) else None)
    return summary


def _sentiment_review_details(package: AnalysisPackage) -> dict[str, Any]:
    summary = package.recommendation.sentiment_summary
    analyzed = [document.sentiment for document in package.documents
                if not document.is_no_opinion and document.redacted_text]
    recorded = [sentiment for sentiment in analyzed if "needs_review" in sentiment]
    count = summary.get("needs_review_count")
    missing = 0
    if count is None:
        count = sum(bool(sentiment["needs_review"]) for sentiment in recorded) if recorded else None
        missing = len(analyzed) - len(recorded)
    reasons = summary.get("review_reason_counts")
    if reasons is None:
        recorded_reasons = [sentiment["review_reasons"] for sentiment in analyzed if "review_reasons" in sentiment]
        reasons = dict(Counter(reason for values in recorded_reasons for reason in values)) if recorded_reasons else None
    # 감정 낱말이 없을 뿐인 응답은 문맥을 다시 볼 응답과 나눠 센다.
    if "context_review_count" in summary:
        plain = (count or 0) - summary["context_review_count"]
    elif recorded:
        plain = min(count or 0, sum(only_lacks_evidence(sentiment) for sentiment in recorded))
    else:
        plain = min(count or 0, (reasons or {}).get("no_dictionary_evidence", 0))
    return {"count": None if count is None else count - plain, "reasons": reasons, "missing": missing, "plain": plain}


def _sentiment_review_note(package: AnalysisPackage) -> str:
    review = _sentiment_review_details(package)
    if review["count"] is None:
        return "감정 문맥 검토 필요 건수: 미기록. 저장 결과에 검토 여부가 없습니다."
    partial = f" (검토 여부 {review['missing']}건 미기록)" if review["missing"] else ""
    note = f"감정 문맥 검토 필요 {review['count']}건{partial}."
    if review["count"]:
        note += " 감정 분포에는 인용·가정 등 문맥 확인이 필요한 판정도 포함됩니다."
    if review["plain"]:
        note += f" 감정 낱말이 없는 응답 {review['plain']}건은 '판단 못함'으로 적었습니다."
    return note


UNKNOWN_NOTE = "'판단 못함'은 감정 낱말이 없어 긍정·부정을 가르지 못한 응답이며, 불만이 없다는 뜻이 아닙니다."


def _analysis_unit_note(package: AnalysisPackage) -> str:
    if _is_chat_analysis(package):
        missing_mapping = any("_source_row_indices" not in document.metadata for document in package.documents)
        missing_note = " 이전 저장 결과에는 원본 행 위치가 기록되지 않았습니다." if missing_mapping else ""
        return "건수는 메시지가 아닌 대화 맥락 단위입니다. 혼합 감정에는 서로 다른 발화자의 의견이 함께 포함될 수 있습니다. 작성자별 교차표는 생략합니다." + missing_note
    return f"감정 분포는 응답마다 감정사전으로 판정해 더한 값입니다. {UNKNOWN_NOTE}"


def _export_cross_rows(package: AnalysisPackage) -> list[dict[str, Any]]:
    """Apply current display privacy to historical rows without changing them."""
    if _is_chat_analysis(package):
        return []
    rows = [dict(row) for row in package.cross_analysis]
    hide_derivable_cells(rows, {topic.topic_id: topic.count for topic in package.selected_topics})
    return rows


def group_tables(package: AnalysisPackage) -> list[dict[str, Any]]:
    """그룹 열마다 토픽(줄)과 집단(칸)으로 짠 건수표. 화면과 워드가 같은 표를 쓴다."""
    rows = _export_cross_rows(package)
    tables = []
    for column in dict.fromkeys(row["group_column"] for row in rows):
        cells = {(row["topic_id"], row["group_value"]): row for row in rows if row["group_column"] == column}
        groups = sorted({group for _, group in cells}, key=lambda group: (group == SMALL_GROUP_LABEL, group))
        tables.append({"group_column": column, "groups": groups, "topics": [
            {"topic_id": topic.topic_id, "label": topic.label, "count": topic.count,
             "cells": [_group_cell(cells.get((topic.topic_id, group))) for group in groups]}
            for topic in report_topics(package)
        ]})
    return tables


GROUP_TABLE_NOTE = (
    "괄호 안은 그 집단의 토픽 응답 가운데 차지하는 비율입니다. 5건 미만이거나, 합계에서 빼면 건수를 알 수 있는 칸은 '숨김'으로 적고 "
    "숨긴 칸이 있는 집단은 비율도 적지 않습니다."
)


def _group_cell_text(cell: dict[str, Any]) -> str:
    if cell["hidden"]:
        return "숨김"
    return f"{cell['count']}" + (f" ({cell['share']:.0%})" if cell["share"] is not None else "")


def _group_cell(row: dict[str, Any] | None) -> dict[str, Any]:
    if row is None:
        return {"count": 0, "share": None, "hidden": False, "negative_band": None}
    return {"count": row.get("display_count"), "share": row.get("share"), "hidden": bool(row.get("suppressed")),
            "negative_band": row.get("negative_band")}


def _recommendation_explanations(rec: Any) -> list[tuple[str, str]]:
    recommended = getattr(rec, "recommended", None)
    entries = [
        (
            "쉽게 읽는 해석",
            _first_optional_text(rec, ["plain_language_summary", "summary_plain_language"])
            or _first_optional_text(recommended, ["plain_language_summary", "summary_plain_language"]),
        ),
        (
            "왜 이 토픽 수를 권장했나요?",
            _first_optional_text(rec, ["topic_count_explanation", "recommendation_reason", "topic_count_reason", "why_recommended"])
            or _first_optional_text(recommended, ["recommendation_reason", "topic_count_reason", "why_recommended"]),
        ),
        (
            "주의해서 읽을 점",
            _first_optional_text(rec, ["quality_warnings", "reading_cautions", "plain_language_caution", "caution"]),
        ),
        (
            "방법론 한 줄 설명",
            _first_optional_text(rec, ["methodology_plain_language"]),
        ),
    ]
    return [(label, value) for label, value in entries if value]


def _topic_plain_language_sections(topic: Any) -> list[tuple[str, str]]:
    entries = [
        ("쉽게 읽는 해석", _optional_text(topic, "plain_language_summary")),
        ("대응 방안", _optional_text(topic, "suggested_action")),
        ("감정 해석", _optional_text(topic, "sentiment_plain_language")),
        ("응답별 감정 집계", ", ".join(
            f"{label} {count}건" for label, count in sentiment_breakdown(topic.sentiment_distribution, topic.sentiment_unknown_count)
        ) if topic.sentiment_distribution else "저장 결과에 응답별 감정 분포가 없습니다."),
    ]
    return [(label, value) for label, value in entries if value]


def _first_optional_text(obj: Any, field_names: list[str]) -> str:
    if obj is None:
        return ""
    for field_name in field_names:
        value = _optional_text(obj, field_name)
        if value:
            return value
    return ""


def _p(text: Any, style: str | None = None) -> str:
    escaped = _escape(text)
    style_xml = f'<w:pPr><w:pStyle w:val="{style}"/></w:pPr>' if style else ""
    return f"<w:p>{style_xml}<w:r><w:t>{escaped}</w:t></w:r></w:p>"


def _heading(text: str, level: int) -> str:
    return _p(text, style=f"Heading{level}")


def _table(rows: list[list[Any]], widths: list[int]) -> str:
    # 열 너비 정의(tblGrid)가 없으면 표로 보이지 않고 칸마다 한 줄씩 풀려 나오는 프로그램이 있다.
    table_rows = []
    for row_idx, row in enumerate(rows):
        cells = []
        for value, width in zip(row, widths, strict=True):
            style = '<w:pPr><w:pStyle w:val="TableHeader"/></w:pPr>' if row_idx == 0 else ""
            shade = '<w:shd w:val="clear" w:color="auto" w:fill="E8F0FE"/>' if row_idx == 0 else ""
            cells.append(
                f'<w:tc><w:tcPr><w:tcW w:w="{width}" w:type="dxa"/>{shade}</w:tcPr>'
                f'<w:p>{style}<w:r><w:t xml:space="preserve">{_escape(value)}</w:t></w:r></w:p></w:tc>'
            )
        repeat = "<w:trPr><w:cantSplit/>" + ("<w:tblHeader/>" if row_idx == 0 else "") + "</w:trPr>"
        table_rows.append(f"<w:tr>{repeat}" + "".join(cells) + "</w:tr>")
    border = "".join(f'<w:{side} w:val="single" w:sz="4" w:space="0" w:color="B8C2CC"/>'
                     for side in ("top", "left", "bottom", "right", "insideH", "insideV"))
    return (
        f'<w:tbl><w:tblPr><w:tblW w:w="{sum(widths)}" w:type="dxa"/><w:tblBorders>{border}</w:tblBorders>'
        '<w:tblLayout w:type="fixed"/></w:tblPr><w:tblGrid>'
        + "".join(f'<w:gridCol w:w="{width}"/>' for width in widths)
        + "</w:tblGrid>" + "".join(table_rows) + "</w:tbl><w:p/>"
    )


def _escape(value: Any) -> str:
    return html.escape(_xml_text("" if value is None else str(value)), quote=False)


def _xml_text(value: str) -> str:
    return re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f\ufffe\uffff]", "", value)


def _content_types_xml() -> str:
    return """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">
  <Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>
  <Default Extension="xml" ContentType="application/xml"/>
  <Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/>
  <Override PartName="/word/styles.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.styles+xml"/>
</Types>"""


def _rels_xml() -> str:
    return """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">
  <Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="word/document.xml"/>
</Relationships>"""


def _document_rels_xml() -> str:
    return """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">
  <Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/styles" Target="styles.xml"/>
</Relationships>"""


def _styles_xml() -> str:
    return """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<w:styles xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">
  <w:style w:type="paragraph" w:default="1" w:styleId="Normal"><w:name w:val="Normal"/><w:pPr><w:spacing w:after="80"/></w:pPr><w:rPr><w:rFonts w:ascii="Arial" w:hAnsi="Arial" w:eastAsia="맑은 고딕"/><w:sz w:val="21"/></w:rPr></w:style>
  <w:style w:type="paragraph" w:styleId="Title"><w:name w:val="Title"/><w:basedOn w:val="Normal"/><w:rPr><w:b/><w:sz w:val="36"/></w:rPr></w:style>
  <w:style w:type="paragraph" w:styleId="Subtitle"><w:name w:val="Subtitle"/><w:basedOn w:val="Normal"/><w:rPr><w:color w:val="555555"/><w:sz w:val="24"/></w:rPr></w:style>
  <w:style w:type="paragraph" w:styleId="Heading1"><w:name w:val="heading 1"/><w:basedOn w:val="Normal"/><w:pPr><w:spacing w:before="320" w:after="120"/></w:pPr><w:rPr><w:b/><w:sz w:val="28"/></w:rPr></w:style>
  <w:style w:type="paragraph" w:styleId="Heading2"><w:name w:val="heading 2"/><w:basedOn w:val="Normal"/><w:pPr><w:spacing w:before="220" w:after="80"/></w:pPr><w:rPr><w:b/><w:sz w:val="24"/></w:rPr></w:style>
  <w:style w:type="paragraph" w:styleId="Warning"><w:name w:val="Warning"/><w:basedOn w:val="Normal"/><w:rPr><w:b/><w:color w:val="9A3412"/></w:rPr></w:style>
  <w:style w:type="paragraph" w:styleId="Quote"><w:name w:val="Quote"/><w:basedOn w:val="Normal"/><w:pPr><w:ind w:left="360"/></w:pPr><w:rPr><w:color w:val="374151"/></w:rPr></w:style>
  <w:style w:type="paragraph" w:styleId="TableHeader"><w:name w:val="Table Header"/><w:basedOn w:val="Normal"/><w:rPr><w:b/></w:rPr></w:style>
</w:styles>"""
