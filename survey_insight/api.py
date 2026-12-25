from __future__ import annotations

import os
import re
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse
from pydantic import BaseModel, Field

from .edits import apply_edit
from .exports import GROUP_TABLE_NOTE, export_excel, export_powerpoint, export_word, group_tables, report_file_name
from .ingestion import load_table_bytes
from .llm_interpretation import enhance_with_user_llm
from .local_embeddings import forget_vectors, local_embedding_status, prepare_local_model
from .models import AnalysisPackage, DatasetProfile, InputError, TableData, new_id, to_jsonable
from .pipeline import analyze_table
from .preprocessing import forget_texts, normalize_text
from .profiling import profile_table
from .sentiment import analyze_text_sentiment, shown_label
from .storage import StorageRepository
from .topics import release_unused_assignments
from .ui import app_html

DATASET_MISSING = "올린 파일을 찾을 수 없습니다. 지워졌을 수 있으니 파일을 다시 업로드해 주세요."
RUN_MISSING = "분석 결과를 찾을 수 없습니다. 지워졌을 수 있으니 분석 이력을 확인하거나 다시 분석해 주세요."
EXPORT_TYPE_UNKNOWN = "만들 수 있는 보고서는 Excel, Word, PowerPoint(excel, word, powerpoint) 세 가지입니다."

app = FastAPI(title="AI Survey Insight", version="0.2.1")

# 담당자 PC에서만 쓰는 도구라, 다른 웹사이트가 주소 이름을 바꿔치기해 응답을 읽거나 파일을 올리지 못하게 막는다.
# 다른 이름으로 접속해야 하면 SURVEY_INSIGHT_ALLOWED_HOSTS에 쉼표로 적는다.
_LOCAL_HOSTS = {"127.0.0.1", "localhost", "::1", "testserver"}


@app.middleware("http")
async def refuse_other_sites(request: Request, call_next: Any) -> Any:
    extra = os.environ.get("SURVEY_INSIGHT_ALLOWED_HOSTS", "")
    allowed = _LOCAL_HOSTS | {name.strip().lower() for name in extra.split(",") if name.strip()}
    host = request.headers.get("host", "")
    origin = request.headers.get("origin")
    if (urlsplit(f"//{host}").hostname or "") not in allowed:
        return JSONResponse({"detail": "이 주소로는 열 수 없습니다. 이 PC에서 http://127.0.0.1 주소로 접속해 주세요."}, status_code=400)
    if origin and request.method not in {"GET", "HEAD", "OPTIONS"} and urlsplit(origin).netloc.lower() != host.lower():
        return JSONResponse({"detail": "다른 사이트에서 보낸 요청이라 처리하지 않았습니다."}, status_code=403)
    response = await call_next(request)
    # 브라우저가 응답 글과 보고서를 디스크에 남기면, 여기서 분석을 지워도 그대로 남는다.
    response.headers["Cache-Control"] = "no-store"
    return response


class _Recent(dict):
    """마지막에 넣은 몇 개만 메모리에 둔다. 밀려난 것은 쓸 때 SQLite에서 다시 읽는다."""

    def __init__(self, limit: int) -> None:
        super().__init__()
        self.limit = limit

    def __setitem__(self, key: str, value: Any) -> None:
        self.pop(key, None)
        super().__setitem__(key, value)
        for old in list(self)[: max(0, len(self) - self.limit)]:
            self.pop(old, None)


_TABLES: dict[str, TableData] = _Recent(4)
_PROFILES: dict[str, DatasetProfile] = _Recent(32)
_RUNS: dict[str, AnalysisPackage] = _Recent(4)
_EXPORT_DIR = Path("out/api_exports")
_STORE = StorageRepository(os.environ.get("SURVEY_INSIGHT_DB_PATH", "out/app.db"))


class ModelRunRequest(BaseModel):
    dataset_id: str
    project_name: str = "Survey Insight Project"
    survey_period: str | None = Field(default=None, max_length=100)
    text_column: str | None = None
    # None이면 추천 그룹 열을 쓰고, 빈 목록이면 그룹 비교를 하지 않는다.
    group_columns: list[str] | None = None
    llm_provider: str | None = None
    llm_api_key: str | None = None
    llm_base_url: str | None = None
    llm_model: str | None = None
    embedding_model: str | None = None
    azure_api_version: str | None = None
    external_transfer_confirmed: bool | None = None
    local_embeddings: bool = False
    seed: int = Field(default=42, ge=0, le=2**32 - 1)


class EditRequest(BaseModel):
    edit_type: str
    payload: dict[str, Any]
    user_id: str = "api-user"


class ExportRequest(BaseModel):
    run_id: str
    type: str = Field(description="excel, word, powerpoint 가운데 하나")


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


@app.get("/analysis-capabilities")
def analysis_capabilities() -> dict[str, Any]:
    from .sentiment import sentiment_lexicon_info
    from .preprocessing import tokenizer_source

    return {"tokenizer": tokenizer_source(), "sentiment_lexicon": sentiment_lexicon_info(),
            "local_embeddings": local_embedding_status()}


@app.post("/local-embeddings/prepare")
def prepare_local_embeddings() -> dict[str, bool]:
    """화면이 파일을 올린 뒤 부른다. 담당자가 열을 고르는 동안 의미 모델을 미리 읽는다."""
    return {"ready": prepare_local_model()}


@app.get("/", response_class=HTMLResponse)
def root() -> str:
    return app_html()


@app.post("/datasets/upload")
async def upload_dataset(
    request: Request,
    filename: str = Query(...),
    sheet_name: str | None = None,
) -> dict[str, Any]:
    body = await request.body()
    dataset_id = new_id("dataset")
    try:
        table = load_table_bytes(body, filename, sheet_name=sheet_name)
        profile = profile_table(table, dataset_id=dataset_id)
        if not table.rows:
            raise InputError("머리글만 있고 응답 행이 없습니다. 응답이 들어 있는 시트와 파일인지 확인해 주세요.")
    except InputError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(
            status_code=400,
            detail="파일을 읽지 못했습니다. CSV/XLSX/TXT 형식, 시트와 헤더를 확인해 주세요.",
        ) from exc
    _TABLES[dataset_id] = table
    _PROFILES[dataset_id] = profile
    _STORE.save_dataset(
        data=body,
        filename=filename,
        content_type=request.headers.get("content-type"),
        profile=profile,
        metadata={"sheet_name": table.sheet_name, "header_row_index": table.header_row_index},
    )
    return {"dataset_id": dataset_id, "profile": to_jsonable(profile)}


@app.get("/datasets/{dataset_id}/profile")
def get_profile(dataset_id: str) -> dict[str, Any]:
    profile = _get_profile(dataset_id)
    if profile is None:
        raise HTTPException(status_code=404, detail=DATASET_MISSING)
    return to_jsonable(profile)


@app.post("/model-runs")
def create_model_run(payload: ModelRunRequest, compact: bool = Query(False)) -> dict[str, Any]:
    table = _get_table(payload.dataset_id)
    if table is None:
        raise HTTPException(status_code=404, detail=DATASET_MISSING)
    if payload.llm_provider and payload.llm_api_key and payload.external_transfer_confirmed is not True:
        raise HTTPException(
            status_code=400,
            detail="외부 AI 전송 안내 확인이 필요합니다.",
        )
    try:
        package = analyze_table(
            table,
            project_name=payload.project_name,
            text_column=payload.text_column,
            group_columns=payload.group_columns,
            dataset_id=payload.dataset_id,
            embedding_provider=payload.llm_provider,
            embedding_api_key=payload.llm_api_key,
            embedding_base_url=payload.llm_base_url,
            embedding_model=payload.embedding_model,
            azure_api_version=payload.azure_api_version,
            seed=payload.seed,
            local_embeddings=payload.local_embeddings,
        )
    except InputError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(
            status_code=400,
            detail="분석을 완료하지 못했습니다. 입력 컬럼과 provider 설정을 확인해 주세요.",
        ) from exc
    package.project["survey_period"] = normalize_text(payload.survey_period)
    package.project["llm_provider"] = payload.llm_provider or "none"
    package.project["llm_api_key_provided"] = bool(payload.llm_api_key)
    package.project["external_transfer_confirmed"] = bool(payload.external_transfer_confirmed)
    package.project["analysis_seed"] = payload.seed
    llm_warnings = enhance_with_user_llm(
        package,
        payload.llm_provider,
        payload.llm_api_key,
        base_url=payload.llm_base_url,
        model=payload.llm_model,
        azure_api_version=payload.azure_api_version,
    )
    package.project["llm_interpretation_status"] = _llm_status(payload.llm_provider, payload.llm_api_key, llm_warnings)
    package.project["llm_interpretation_warnings"] = llm_warnings
    for warning in llm_warnings:
        if warning not in package.recommendation.quality_warnings:
            package.recommendation.quality_warnings.append(warning)
    release_unused_assignments(package.recommendation)
    run_id = package.recommendation.run_id
    _RUNS[run_id] = package
    _STORE.save_run(
        package=package,
        dataset_id=payload.dataset_id,
        metadata={
            "project_name": payload.project_name,
            "text_column": package.text_column,
            "group_columns": package.group_columns,
            "llm_provider": payload.llm_provider or "none",
            "llm_api_key_provided": bool(payload.llm_api_key),
            "llm_base_url_provided": bool(payload.llm_base_url),
            "llm_model_provided": bool(payload.llm_model),
            "embedding_model_provided": bool(payload.embedding_model),
            "llm_interpretation_status": package.project["llm_interpretation_status"],
        },
    )
    return {
        "run_id": run_id,
        "recommendation": _recommendation_payload(package.recommendation, compact=compact),
        "privacy_review_flag_count": package.project.get("privacy_review_flag_count", 0),
    }


@app.get("/model-runs/{run_id}/recommendation")
def get_recommendation(run_id: str, compact: bool = Query(False)) -> dict[str, Any]:
    if compact:
        stored_recommendation = _STORE.get_run_recommendation_json(run_id)
        if stored_recommendation is not None:
            return _recommendation_payload(stored_recommendation, compact=True)
    package = _get_package(run_id)
    if package is None:
        raise HTTPException(status_code=404, detail=RUN_MISSING)
    return _recommendation_payload(package.recommendation, compact=compact)


def _recommendation_payload(recommendation: Any, *, compact: bool) -> dict[str, Any]:
    payload = to_jsonable(recommendation)
    if not compact:
        return payload
    for key in ("recommended", "wider", "detailed"):
        candidate = payload.get(key)
        if isinstance(candidate, dict):
            candidate["assignments"] = []
    for candidate in payload.get("candidates", []):  # 화면의 후보 비교표는 점수와 조건만 쓴다.
        if isinstance(candidate, dict):
            candidate["assignments"] = []
            candidate["topics"] = []
    return payload


@app.get("/model-runs/{run_id}/groups")
def get_group_tables(run_id: str) -> dict[str, Any]:
    package = _get_package(run_id)
    if package is None:
        raise HTTPException(status_code=404, detail=RUN_MISSING)
    return {"tables": group_tables(package), "note": GROUP_TABLE_NOTE}


@app.get("/model-runs/{run_id}/documents")
def get_run_documents(
    run_id: str,
    topic_id: str | None = None,
    sentiment_label: str | None = Query(None, pattern="^(positive|neutral|unknown|negative|mixed)$"),
    offset: int = Query(0, ge=0),
    limit: int = Query(25, ge=1, le=100),
) -> dict[str, Any]:
    package = _get_package(run_id)
    if package is None:
        raise HTTPException(status_code=404, detail=RUN_MISSING)
    assignments = {assignment.document_id: assignment for assignment in package.assignments}
    rows = []
    total = 0
    for document in package.documents:
        assignment = assignments.get(document.id)
        if topic_id and (assignment is None or assignment.topic_id != topic_id):
            continue
        if sentiment_label and shown_label(document.sentiment) != sentiment_label:
            continue
        total += 1
        if total <= offset or len(rows) >= limit:
            continue
        rows.append({
            "document_id": document.id, "row_index": document.row_index, "source_row": document.source_row,
            "source_row_indices": document.metadata.get(
                "_source_row_indices", [] if package.project.get("chat_preprocessing") else [document.row_index]
            ),
            "source_message_count": document.metadata.get("_source_message_count"),
            "redacted_text": document.redacted_text,
            "topic_tokens": document.topic_tokens,
            "is_no_opinion": document.is_no_opinion,
            "topic_exclusion_reason": document.topic_exclusion_reason,
            "sentiment": document.sentiment,
            "assignment": to_jsonable(assignment),
        })
    return {"total": total, "offset": offset, "limit": limit, "items": rows,
            "analysis_unit": "context_segment" if package.project.get("chat_preprocessing") else "response"}


@app.delete("/model-runs/{run_id}")
def delete_model_run(run_id: str) -> dict[str, Any]:
    stored = _STORE.get_run(run_id)
    if stored is None:
        raise HTTPException(status_code=404, detail=RUN_MISSING)
    result = _STORE.delete_run(stored.run_id)
    _RUNS.pop(stored.run_id, None)
    _forget_texts()
    deleted_exports = _delete_export_files(stored.run_id)
    return {
        "resource": "model_run",
        "run_id": stored.run_id,
        "deleted": result.deleted,
        "deleted_export_files": deleted_exports,
    }


@app.post("/model-runs/{run_id}/edits")
def edit_run(run_id: str, payload: EditRequest) -> dict[str, Any]:
    package = _get_package(run_id)
    if package is None:
        raise HTTPException(status_code=404, detail=RUN_MISSING)
    try:
        edit = apply_edit(package, payload.edit_type, payload.payload, payload.user_id)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    _RUNS[run_id] = package
    _STORE.save_run(package=package, run_id=run_id, metadata={"last_edit_type": payload.edit_type})
    return {
        "edit": to_jsonable(edit),
        "topics": to_jsonable(package.selected_topics),
        "recommendation": _recommendation_payload(package.recommendation, compact=True),
        "human_review": to_jsonable(package.project.get("human_review", {"status": "not_reviewed"})),
    }


@app.delete("/datasets/{dataset_id}")
def delete_dataset(dataset_id: str, delete_runs: bool = Query(False)) -> dict[str, Any]:
    stored = _STORE.get_dataset(dataset_id)
    if stored is None:
        raise HTTPException(status_code=404, detail=DATASET_MISSING)
    result = _STORE.delete_dataset(stored.dataset_id, delete_runs=delete_runs)
    if result.blocked_by_run_ids:
        raise HTTPException(
            status_code=409,
            detail={
                "message": "이 파일로 만든 분석 결과가 있습니다. 함께 지우려면 원본·연결 분석 삭제를 사용하세요.",
                "linked_run_count": len(result.blocked_by_run_ids),
            },
        )
    deleted_exports: list[str] = []
    for linked_run_id in result.deleted_run_ids:
        _RUNS.pop(linked_run_id, None)
        deleted_exports.extend(_delete_export_files(linked_run_id))
    _TABLES.pop(stored.dataset_id, None)
    _PROFILES.pop(stored.dataset_id, None)
    _forget_texts()
    return {
        "resource": "dataset",
        "dataset_id": stored.dataset_id,
        "deleted": result.deleted,
        "deleted_run_ids": list(result.deleted_run_ids),
        "deleted_export_files": deleted_exports,
    }


def _forget_texts() -> None:
    forget_texts()
    forget_vectors()
    analyze_text_sentiment.cache_clear()


@app.post("/exports")
def create_export(payload: ExportRequest) -> dict[str, Any]:
    _export_file_type(payload.type)
    package = _get_package(payload.run_id)
    if package is None:
        raise HTTPException(status_code=404, detail=RUN_MISSING)
    path = _build_export(package, payload.run_id, payload.type)
    return {
        "type": payload.type,
        "file_path": str(path),
        "download_url": f"/exports/{payload.run_id}/{payload.type}/download",
    }


@app.get("/exports/{run_id}/{export_type}/download")
def download_export(run_id: str, export_type: str) -> FileResponse:
    suffix, media_type = _export_file_type(export_type)
    package = _get_package(run_id)
    if package is None:
        raise HTTPException(status_code=404, detail=RUN_MISSING)
    path = _build_export(package, run_id, export_type)
    return FileResponse(path, media_type=media_type, filename=f"{report_file_name(package)}.{suffix}")


@app.get("/projects/recent")
def recent_projects(limit: int = Query(10, ge=1, le=50)) -> dict[str, Any]:
    return {"projects": [to_jsonable(item) for item in _STORE.list_run_overviews(limit)]}


# 보고서를 만든 뒤 고친 것이 없으면 내려받을 때 다시 만들지 않는다. 값은 만들 때의 마지막 수정이다.
_EXPORT_STAMPS: dict[str, tuple[Any, ...]] = {}


def _export_stamp(package: AnalysisPackage) -> tuple[Any, ...]:
    last = package.user_edits[-1] if package.user_edits else None
    return len(package.user_edits), last.timestamp if last else "", last.edit_type if last else ""


def _build_export(package: AnalysisPackage, run_id: str, export_type: str) -> Path:
    suffix, _ = _export_file_type(export_type)
    path = _safe_export_path(run_id, suffix)
    stamp = _export_stamp(package)
    if path.is_file() and _EXPORT_STAMPS.get(str(path)) == (*stamp, path.stat().st_mtime_ns):
        return path
    path = _write_export(package, run_id, export_type)
    _EXPORT_STAMPS[str(path)] = (*stamp, path.stat().st_mtime_ns)
    return path


def _write_export(package: AnalysisPackage, run_id: str, export_type: str) -> Path:
    _EXPORT_DIR.mkdir(parents=True, exist_ok=True)
    if export_type == "excel":
        return export_excel(package, _safe_export_path(run_id, "xlsx"))
    if export_type == "word":
        return export_word(package, _safe_export_path(run_id, "docx"))
    if export_type == "powerpoint":
        return export_powerpoint(package, _safe_export_path(run_id, "pptx"))
    raise HTTPException(status_code=400, detail=EXPORT_TYPE_UNKNOWN)


def _safe_export_path(run_id: str, suffix: str) -> Path:
    if re.fullmatch(r"run_[0-9a-f]{12}", run_id) is None:
        raise HTTPException(status_code=400, detail=RUN_MISSING)
    export_root = _EXPORT_DIR.resolve()
    candidate = (export_root / f"{run_id}.{suffix}").resolve()
    if candidate.parent != export_root:
        raise HTTPException(status_code=400, detail=RUN_MISSING)
    return candidate


def _delete_export_files(run_id: str) -> list[str]:
    deleted: list[str] = []
    for suffix in ("xlsx", "docx", "pptx"):
        path = _safe_export_path(run_id, suffix)
        if path.is_file():
            path.unlink()
            deleted.append(path.name)
    return deleted


def _export_file_type(export_type: str) -> tuple[str, str]:
    if export_type == "excel":
        return "xlsx", "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    if export_type == "word":
        return "docx", "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
    if export_type == "powerpoint":
        return "pptx", "application/vnd.openxmlformats-officedocument.presentationml.presentation"
    raise HTTPException(status_code=400, detail=EXPORT_TYPE_UNKNOWN)



def _llm_status(provider: str | None, api_key: str | None, warnings: list[str]) -> str:
    if not provider:
        return "not_requested"
    if not api_key:
        return "missing_key"
    if warnings:
        return "local_fallback"
    return "enhanced"


def _get_profile(dataset_id: str) -> DatasetProfile | None:
    profile = _PROFILES.get(dataset_id)
    if profile is not None:
        return profile
    stored = _STORE.get_dataset(dataset_id)
    if stored is None:
        return None
    profile = stored.to_profile()
    _PROFILES[dataset_id] = profile
    return profile


def _get_table(dataset_id: str) -> TableData | None:
    table = _TABLES.get(dataset_id)
    if table is not None:
        return table
    stored = _STORE.get_dataset(dataset_id)
    if stored is None:
        return None
    try:
        table = load_table_bytes(stored.data, stored.filename, sheet_name=stored.metadata_json.get("sheet_name"))
    except Exception:
        table = load_table_bytes(stored.data, stored.filename)
    _TABLES[dataset_id] = table
    _PROFILES[dataset_id] = stored.to_profile()
    return table


def _get_package(run_id: str) -> AnalysisPackage | None:
    package = _RUNS.get(run_id)
    if package is not None:
        return package
    stored = _STORE.get_run(run_id)
    if stored is None:
        return None
    package = stored.to_analysis_package()
    _RUNS[run_id] = package
    return package
