from __future__ import annotations

import csv
import re
from collections import Counter
from io import BytesIO, StringIO
from pathlib import Path
from typing import Any

from openpyxl import load_workbook

from .models import InputError, TableData

KAKAO_CHAT_HEADERS = {"날짜", "시간", "작성자", "메시지", "유형"}
HEADER_HINTS = (
    "번호", "의견", "응답", "부서", "소속", "성별", "연령", "직급", "직종", "직렬", "근속", "성명", "이름", "이메일",
    "문항", "만족", "일시", "시간", "날짜", "사유", "이유", "건의", "개선", "메시지", "점수",
    "name", "email", "id", "date", "time", "comment", "feedback", "response", "department", "score",
)
_DATA_LIKE = re.compile(r"[\d\s.,:/%+\-]+(?:점|세|년|명|원)?")
_SENTENCE_END = re.compile(r"(?:다|요|까)[.!?~]*$|[.!~]$")


def load_table(path: str | Path, sheet_name: str | None = None) -> TableData:
    source = Path(path)
    data = source.read_bytes()
    return load_table_bytes(data, source.name, sheet_name=sheet_name)


def load_table_bytes(
    data: bytes, filename: str, sheet_name: str | None = None
) -> TableData:
    suffix = Path(filename).suffix.lower()
    if not data:
        raise InputError("빈 파일입니다(0바이트). 응답이 들어 있는 파일인지 확인한 뒤 다시 올려 주세요.")
    if suffix in {".xlsx", ".xlsm", ".xls"}:
        _check_excel_container(data, suffix)
    if suffix == ".csv":
        return _load_csv(data, filename)
    if suffix == ".txt":
        return _load_txt(data, filename)
    if suffix in {".xlsx", ".xlsm"}:
        return _load_xlsx(data, filename, sheet_name)
    raise InputError(
        f"{suffix or '확장자가 없는'} 파일은 읽지 못합니다. 응답을 엑셀(.xlsx)이나 CSV 파일로 저장해 올려 주세요."
    )


def _check_excel_container(data: bytes, suffix: str) -> None:
    if data.startswith(b"PK"):
        return
    if data.startswith(b"\xd0\xcf\x11\xe0"):
        if "EncryptedPackage".encode("utf-16-le") in data:
            raise InputError("암호가 걸린 엑셀 파일입니다. 엑셀에서 암호를 해제하고 저장한 뒤 다시 올려 주세요.")
        raise InputError(
            "엑셀 97-2003 형식(.xls)은 읽지 못합니다. 엑셀에서 '다른 이름으로 저장'을 눌러 .xlsx 형식으로 저장한 뒤 올려 주세요."
        )
    raise InputError(
        f"확장자는 {suffix}지만 엑셀 파일이 아닙니다. 엑셀에서 연 다음 .xlsx나 CSV로 저장해 올려 주세요."
    )


def _load_csv(data: bytes, filename: str) -> TableData:
    text = _decode_text(data)
    rows = list(csv.reader(StringIO(text), delimiter=_csv_delimiter(text)))
    forced_header_idx = 0 if rows and KAKAO_CHAT_HEADERS.issubset(_normalized_cells(rows[0])) else None
    headers, records, header_idx, source_rows, warnings = _rows_to_records(rows, forced_header_idx=forced_header_idx)
    return TableData(
        headers=headers,
        rows=records,
        sheet_name=None,
        header_row_index=header_idx,
        source_name=filename,
        source_rows=source_rows,
        warnings=warnings,
    )


def _load_txt(data: bytes, filename: str) -> TableData:
    text = _decode_text(data)
    non_empty_lines = [line.strip() for line in text.splitlines() if line.strip()]
    if _looks_tabular(non_empty_lines):
        rows = list(csv.reader(StringIO(text), delimiter="\t"))
        headers, records, header_idx, source_rows, warnings = _rows_to_records(rows)
    else:
        warnings = []
        source_rows = [number for number, line in enumerate(text.splitlines(), start=1) if line.strip()]
        headers = ["response"]
        records = [{"response": line} for line in non_empty_lines]
        header_idx = 0
    return TableData(
        headers=headers,
        rows=records,
        sheet_name=None,
        header_row_index=header_idx,
        source_name=filename,
        source_rows=source_rows,
        warnings=warnings,
    )


def _looks_tabular(lines: list[str], sample_size: int = 100) -> bool:
    sample = lines[:sample_size]
    if len(sample) < 2:
        return False
    widths = [line.count("\t") + 1 for line in sample]
    tabular_widths = [width for width in widths if width > 1]
    if len(tabular_widths) / len(sample) < 0.8:
        return False
    most_common_width = max(set(tabular_widths), key=tabular_widths.count)
    return tabular_widths.count(most_common_width) / len(sample) >= 0.8


def _load_xlsx(data: bytes, filename: str, sheet_name: str | None) -> TableData:
    try:
        workbook = load_workbook(BytesIO(data), read_only=True, data_only=True)
    except Exception as exc:
        raise InputError(
            "파일이 손상되어 열 수 없습니다. 엑셀에서 연 다음 다시 저장하거나, 원본을 다시 내려받아 올려 주세요."
        ) from exc
    try:
        visible = [sheet.title for sheet in workbook.worksheets if sheet.sheet_state == "visible"]
        names = visible or [sheet.title for sheet in workbook.worksheets]
        if sheet_name:
            if sheet_name not in workbook.sheetnames:
                raise InputError(f"'{sheet_name}' 시트가 없습니다. 이 파일의 시트: {', '.join(names)}")
            return _sheet_table(workbook[sheet_name], filename, names)
        tables = [_sheet_table(workbook[name], filename, names) for name in names]
    finally:
        workbook.close()
    chosen = _choose_response_sheet(tables)
    others = [table.sheet_name for table in tables if table is not chosen and table.rows]
    if others:
        chosen.warnings.append(
            f"시트가 여러 개라 '{chosen.sheet_name}' 시트({len(chosen.rows)}행)를 읽었습니다. "
            f"읽지 않은 시트: {', '.join(str(name) for name in others)}. 다른 시트가 필요하면 시트를 바꿔 주세요."
        )
    return chosen


def _sheet_table(sheet: Any, filename: str, sheet_names: list[str]) -> TableData:
    # 일부 설문 도구는 시트 범위를 A1로 잘못 적는다. 그 값을 믿으면 응답이 모두 빠진다.
    sheet.reset_dimensions()
    raw_rows = [list(row) for row in sheet.iter_rows(values_only=True)]
    headers, records, header_idx, source_rows, warnings = _rows_to_records(raw_rows)
    return TableData(
        headers=headers,
        rows=records,
        sheet_name=sheet.title,
        header_row_index=header_idx,
        source_name=filename,
        source_rows=source_rows,
        sheet_names=list(sheet_names),
        warnings=warnings,
    )


def _choose_response_sheet(tables: list[TableData]) -> TableData:
    """표지·코드표가 앞에 있어도 자유응답이 들어 있는 첫 시트를 고른다."""
    if len(tables) == 1:
        return tables[0]
    from .profiling import profile_table

    with_text = []
    for table in tables:
        sample = TableData(headers=table.headers, rows=table.rows[:200])
        if table.rows and profile_table(sample).recommended_text_columns:
            with_text.append(table)
    largest = max((len(table.rows) for table in with_text), default=0)
    for table in with_text:
        if len(table.rows) >= 0.3 * largest:
            return table
    return max(tables, key=lambda table: len(table.rows))


def _csv_delimiter(text: str) -> str:
    """앞부분을 구분자별로 읽어 보고 열 수가 가장 고른 것을 쓴다. 같으면 쉼표."""
    best, best_share = ",", 0.0
    for delimiter in (",", "\t", ";"):
        widths = []
        for row in csv.reader(StringIO(text), delimiter=delimiter):
            if any(cell.strip() for cell in row):
                widths.append(len(row))
            if len(widths) == 30:
                break
        width, count = Counter(width for width in widths if width > 1).most_common(1)[0] if max(widths, default=0) > 1 else (1, 0)
        share = count / len(widths) if width > 1 else 0.0
        if share > best_share:
            best, best_share = delimiter, share
    return best


def _decode_text(data: bytes) -> str:
    encodings = ("utf-16", "utf-8-sig", "utf-8", "cp949", "euc-kr") if data.startswith(
        (b"\xff\xfe", b"\xfe\xff")
    ) else ("utf-8-sig", "utf-8", "cp949", "euc-kr")
    for encoding in encodings:
        try:
            return data.decode(encoding)
        except UnicodeDecodeError:
            continue
    return data.decode("utf-8", errors="replace")


def _rows_to_records(
    raw_rows: list[list[Any]],
    forced_header_idx: int | None = None,
) -> tuple[list[str], list[dict[str, Any]], int, list[int], list[str]]:
    if not raw_rows:
        return [], [], 0, [], []
    header_idx = forced_header_idx if forced_header_idx is not None else detect_header_row(raw_rows)
    width = max((idx + 1 for row in raw_rows for idx in range(len(row) - 1, -1, -1) if not _is_empty(row[idx])), default=0)
    headers, warnings = _unique_headers(_pad(raw_rows[header_idx], width))
    records: list[dict[str, Any]] = []
    source_rows: list[int] = []
    for number, raw in enumerate(raw_rows[header_idx + 1 :], start=header_idx + 2):
        padded = _pad(raw, len(headers))
        if all(_is_empty(cell) for cell in padded):
            continue
        records.append(dict(zip(headers, padded)))
        source_rows.append(number)
    return headers, records, header_idx, source_rows, warnings


def _unique_headers(cells: list[Any]) -> tuple[list[str], list[str]]:
    """같은 이름의 열은 뒤에 번호를 붙여 모두 남긴다."""
    names = [_normalize_header(cell, idx) for idx, cell in enumerate(cells)]
    taken = set(names)
    seen: set[str] = set()
    headers: list[str] = []
    repeated: list[str] = []
    for name in names:
        unique = name
        number = 2
        while unique in seen or (unique != name and unique in taken):
            unique = f"{name} ({number})"
            number += 1
        if unique != name and name not in repeated:
            repeated.append(name)
        seen.add(unique)
        headers.append(unique)
    warnings = [
        f"이름이 같은 열이 있어 뒤에 번호를 붙였습니다: {', '.join(repeated)}. 분석할 열을 확인해 주세요."
    ] if repeated else []
    return headers, warnings


def _normalized_cells(row: list[Any]) -> set[str]:
    return {normalized for cell in row if (normalized := str(cell or "").strip())}


def detect_header_row(raw_rows: list[list[Any]], max_scan_rows: int = 20) -> int:
    best_idx = 0
    best_score = float("-inf")
    best_filled = 0
    width = max(len(row) for row in raw_rows)
    for idx, row in enumerate(raw_rows[:max_scan_rows]):
        padded = _pad(row, width)
        non_empty = [cell for cell in padded if not _is_empty(cell)]
        if not non_empty:
            continue
        texts = [str(cell).strip() for cell in non_empty]
        words = [text for text in texts if not _DATA_LIKE.fullmatch(text)]
        hinted = sum(
            len(text) <= 60 and not _SENTENCE_END.search(text)
            and any(hint in text.lower() for hint in HEADER_HINTS)
            for text in words
        )
        next_non_empty = 0
        if idx + 1 < len(raw_rows):
            next_non_empty = sum(not _is_empty(cell) for cell in _pad(raw_rows[idx + 1], width))
        score = (
            len(non_empty) * 2.0
            + len(set(texts)) / len(texts)
            + (len(words) / len(texts)) * 3.0
            + min(next_non_empty, len(non_empty)) * 0.25
            + min(hinted, 4) * 1.5
        )
        # 머리글 칸이 거의 찬 줄을 이미 찾았으면 뚜렷이 나을 때만 바꾼다.
        # 그러지 않으면 "인사 개선" 같은 첫 응답이 머리글로 잡혀 응답이 빠진다.
        margin = 2.0 if best_filled >= 0.6 * width else 0.0
        if score > best_score + margin:
            best_idx = idx
            best_score = score
            best_filled = len(non_empty)
    return best_idx


def _normalize_header(cell: Any, idx: int) -> str:
    text = "" if cell is None else str(cell).strip()
    return text or f"column_{idx + 1}"


def _is_empty(value: Any) -> bool:
    return value is None or str(value).strip() == ""


def _pad(row: list[Any], width: int) -> list[Any]:
    if len(row) >= width:
        return row[:width]
    return row + [None] * (width - len(row))
