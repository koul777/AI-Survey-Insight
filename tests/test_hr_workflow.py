"""인사 담당자가 실제로 올리는 파일과 결과에서 나온 결함을 막는 회귀 시험. 자료는 모두 가상이다."""
from __future__ import annotations

import csv
import io
import re
import tempfile
import unittest
import zipfile
from collections import Counter
from dataclasses import replace
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import patch
from urllib.error import HTTPError, URLError
from xml.etree import ElementTree

import numpy as np
from fastapi.testclient import TestClient
from openpyxl import Workbook, load_workbook
from pptx import Presentation
from sklearn.decomposition import LatentDirichletAllocation

from survey_insight import api, local_embeddings
from survey_insight.edits import RESTRUCTURE_WARNING, apply_edit
from survey_insight.embeddings import embed_texts_with_provider
from survey_insight.explanations import ENGINE_LABELS
from survey_insight.exports import (
    edit_change, export_excel, export_powerpoint, export_word, group_tables, local_time, report_file_name, response_tally,
)
from survey_insight.ingestion import load_table_bytes
from survey_insight.labeling import label_topic
from survey_insight.llm_interpretation import _apply_llm_interpretation, enhance_with_user_llm
from survey_insight.models import InputError
from survey_insight.pipeline import SMALL_GROUP_LABEL, analyze_table, row_group_values
from survey_insight.preprocessing import Morpheme, _topic_words, analyze_morphemes, is_no_opinion, mask_pii, preprocess_documents, tokenize_keywords
from survey_insight.profiling import profile_column
from survey_insight.sentiment import analyze_text_sentiment, only_lacks_evidence
from survey_insight.storage import StorageRepository
from survey_insight.topics import _batch_lda, _count_vectorize, _select_alternative, release_unused_assignments

WORD = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
OPINIONS = ["승진 심사 기준을 공개해 주세요.", "구내식당 메뉴가 아쉽습니다.", "연차를 쓰기 어렵습니다.", "교육 신청이 편리했습니다."]


def make_csv(rows, encoding="utf-8-sig", delimiter=","):
    out = io.StringIO()
    csv.writer(out, delimiter=delimiter).writerows(rows)
    return out.getvalue().encode(encoding)


def make_xlsx(sheets):
    workbook = Workbook()
    workbook.remove(workbook.active)
    for name, rows in sheets:
        sheet = workbook.create_sheet(name)
        for row in rows:
            sheet.append(row)
    out = io.BytesIO()
    workbook.save(out)
    return out.getvalue()


def word_tables(package):
    """워드 보고서의 표를 줄·칸 글자로 읽는다."""
    with tempfile.TemporaryDirectory() as tmp, zipfile.ZipFile(export_word(package, Path(tmp) / "a.docx")) as archive:
        root = ElementTree.fromstring(archive.read("word/document.xml"))
    return [[["".join(cell.itertext()) for cell in row.iter(f"{WORD}tc")] for row in table.iter(f"{WORD}tr")]
            for table in root.iter(f"{WORD}tbl")]


class IngestionLossTest(unittest.TestCase):
    def test_columns_with_same_name_are_all_kept(self):
        rows = [["번호", "기타 의견", "기타 의견"], [1, "식당 개선", "평가 공개"], [2, "주차 확대", "교육 확대"]]
        table = load_table_bytes(make_csv(rows), "a.csv")
        self.assertEqual(table.headers, ["번호", "기타 의견", "기타 의견 (2)"])
        self.assertEqual([row["기타 의견"] for row in table.rows], ["식당 개선", "주차 확대"])
        self.assertEqual([row["기타 의견 (2)"] for row in table.rows], ["평가 공개", "교육 확대"])
        self.assertIn("기타 의견", table.warnings[0])

    def test_numbered_name_does_not_collide_with_existing_column(self):
        rows = [["의견", "의견", "의견 (2)"], ["가", "나", "다"]]
        table = load_table_bytes(make_csv(rows), "a.csv")
        self.assertEqual(len(set(table.headers)), 3)
        self.assertEqual(sorted(table.rows[0].values()), ["가", "나", "다"])

    def test_wrong_sheet_dimension_does_not_drop_rows(self):
        data = make_xlsx([("응답", [["번호", "의견"]] + [[i, t] for i, t in enumerate(OPINIONS)])])
        out = io.BytesIO()
        with zipfile.ZipFile(io.BytesIO(data)) as source, zipfile.ZipFile(out, "w") as target:
            for name in source.namelist():
                body = source.read(name)
                if name.startswith("xl/worksheets/"):
                    body = re.sub(rb'<dimension ref="[^"]+"', b'<dimension ref="A1"', body)
                target.writestr(name, body)
        self.assertEqual(len(load_table_bytes(out.getvalue(), "a.xlsx").rows), len(OPINIONS))

    def test_cover_sheet_is_skipped_and_reported(self):
        data = make_xlsx([("표지", [["조직문화 진단"], ["인사팀"]]),
                          ("응답", [["번호", "의견"]] + [[i, t] for i, t in enumerate(OPINIONS)])])
        table = load_table_bytes(data, "a.xlsx")
        self.assertEqual(table.sheet_name, "응답")
        self.assertEqual(table.sheet_names, ["표지", "응답"])
        self.assertIn("표지", table.warnings[0])
        self.assertEqual(load_table_bytes(data, "a.xlsx", sheet_name="표지").sheet_name, "표지")

    def test_first_response_sheet_wins_over_later_copy(self):
        rows = [["번호", "의견"]] + [[i, t] for i, t in enumerate(OPINIONS)]
        data = make_xlsx([("원자료", rows), ("사본", rows + rows[1:])])
        self.assertEqual(load_table_bytes(data, "a.xlsx").sheet_name, "원자료")

    def test_source_rows_count_title_and_blank_rows(self):
        rows = [["2026년 진단"], [], ["번호", "의견"], [1, OPINIONS[0]], [], [2, OPINIONS[1]]]
        self.assertEqual(load_table_bytes(make_xlsx([("응답", rows)]), "a.xlsx").source_rows, [4, 6])

    def test_semicolon_and_tab_csv(self):
        rows = [["번호", "의견"]] + [[i, t] for i, t in enumerate(OPINIONS)]
        for delimiter, encoding in ((";", "utf-8-sig"), ("\t", "utf-16")):
            with self.subTest(delimiter=delimiter):
                self.assertEqual(load_table_bytes(make_csv(rows, encoding, delimiter), "a.csv").headers, ["번호", "의견"])

    def test_text_response_with_tab_or_semicolon_stays_comma_csv(self):
        rows = [["번호", "의견"], [1, "식당; 주차; 교육"], [2, "평가\t보상"]]
        table = load_table_bytes(make_csv(rows), "a.csv")
        self.assertEqual(table.rows[0]["의견"], "식당; 주차; 교육")

    def test_short_question_codes_stay_header(self):
        rows = [["Q1", "Q2"], ["교육 확대", "인사 개선"], ["급여 인상", "업무 조정"], ["교육 필요", "업무 과다"]]
        table = load_table_bytes(make_xlsx([("응답", rows)]), "a.xlsx")
        self.assertEqual((table.headers, len(table.rows)), (["Q1", "Q2"], 3))

    def test_semicolon_csv_with_comma_inside_quotes(self):
        data = '"의견, 건의";부서\n교육 확대;인사팀\n급여, 수당 인상;총무팀\n'.encode("utf-8-sig")
        table = load_table_bytes(data, "a.csv")
        self.assertEqual(table.headers, ["의견, 건의", "부서"])
        self.assertEqual(table.rows[1], {"의견, 건의": "급여, 수당 인상", "부서": "총무팀"})


class MorePersonalDataTest(unittest.TestCase):
    def test_other_identifiers_are_masked(self):
        for text, secret in (("여권번호 M12345678 입니다", "M12345678"), ("운전면허 11-23-123456-78", "123456"),
                             ("카드 1234-5678-9012-3456 결제", "9012"), ("제 차 12가3456 주차", "12가3456"),
                             ("차량번호는 123나4567입니다", "4567"), ("생년월일 1985.03.12", "1985"),
                             ("85년 3월 12일생입니다", "85년"), ("카톡 아이디 honggil99로 연락", "honggil99")):
            with self.subTest(text=text):
                self.assertNotIn(secret, mask_pii(text)[0])
                self.assertTrue(mask_pii(text)[1])
        for text in ("12가지 3456개", "2023년 3월 12일 생산 계획", "제12조 3456", "법인카드 사용 기준", "평가 비율 10-20-30",
                     "12주 2026년 계획", "1985년에 입사", "2024-2025-2026 추이"):
            with self.subTest(text=text):
                self.assertEqual(mask_pii(text)[0], text)


    def test_numbers_split_with_other_marks_and_home_addresses_are_masked(self):
        cases = {
            "010 / 1234 / 5678로": "[PHONE]로", "연락처: +1-202-555-0199": "연락처: [PHONE]", "공일공-1234-5678": "[PHONE]",
            "주민등록번호 001332-3000000이": "주민등록번호 [RESIDENT_ID]이", "주민번호는 850312/1234567": "주민번호는 [RESIDENT_ID]",
            "계좌번호 110/123/456789로": "계좌번호 [ACCOUNT]로", "국민은행 123456 01 123456": "국민은행 [ACCOUNT]",
            "카드 1234.5678.9012.3456": "카드 [CARD]", "제 차 12가 3456은": "제 차 [VEHICLE]은", "여권번호 M-12345678": "여권번호 [PASSPORT]",
            "사번 HSP 000283으로": "[EMPLOYEE_ID]으로", "제 집은 가상시 모눈로 12, 101동 203호예요": "제 집은 [ADDRESS]예요",
            "주소: 경기도 가상시 하늘로 323": "주소: [ADDRESS]",
        }
        for text, expected in cases.items():
            with self.subTest(text=text):
                self.assertEqual(mask_pii(text)[0], expected)
        for text in ("집에서 회사로 30분 걸립니다", "계좌 변경을 2024-01-15 10시에 신청했어요", "서울시 강남대로 12번 출구", "차 12대가 들어갈 자리",
                     "정부청사 11동 203호 회의실", "사번 체계 2024년 개편", "주소록을 새로 2개 만들었습니다", "평가 1234/5678/9012 건"):
            with self.subTest(text=text):
                self.assertEqual(mask_pii(text)[0], text)

    def test_deleted_answers_do_not_stay_in_memory_or_on_disk(self):
        rows = [["의견"]] + [[f"희귀표식가나다 {name} 문제를 고쳐 주세요 {i}"] for name in ("평가", "주차", "교육") for i in range(20)]
        with tempfile.TemporaryDirectory() as tmp, patch.object(api, "_STORE", StorageRepository(Path(tmp) / "a.db")):
            client = TestClient(api.app, base_url="http://127.0.0.1")
            dataset = client.post("/datasets/upload?filename=a.csv", content=make_csv(rows)).json()["dataset_id"]
            run = client.post("/model-runs?compact=true", json={"dataset_id": dataset, "text_column": "의견"}).json()["run_id"]
            path = Path(tmp) / "a.db"
            before = path.stat().st_size
            self.assertIn("희귀표식가나다".encode(), path.read_bytes())
            self.assertGreater(_topic_words.cache_info().currsize, 0)
            local_embeddings._vectors["query: 희귀표식가나다"] = np.ones(2)
            # 브라우저가 디스크에 남기지 않아야 여기서 지운 것이 정말 지워진다.
            report = client.post("/exports", json={"run_id": run, "type": "word"}).json()["download_url"]
            for address in (f"/model-runs/{run}/documents", report):
                self.assertEqual(client.get(address).headers["cache-control"], "no-store")
            self.assertEqual(client.delete(f"/datasets/{dataset}?delete_runs=true").json()["deleted_run_ids"], [run])
            self.assertNotIn("희귀표식가나다".encode(), path.read_bytes())
            self.assertLess(path.stat().st_size, before / 2)
        for cache in (_topic_words, analyze_morphemes, analyze_text_sentiment):
            self.assertEqual(cache.cache_info().currsize, 0)
        self.assertEqual(local_embeddings._vectors, {})

    def test_names_returned_by_external_ai_are_masked(self):
        rows = [["의견"]] + [[f"{name} 문제를 풀어 주세요 {i}"] for name in ("평가", "주차", "교육") for i in range(6)]
        package = analyze_table(load_table_bytes(make_csv(rows), "a.csv"), text_column="의견")
        topic = package.selected_topics[0]
        _apply_llm_interpretation(package, {"plain_language_summary": "담당 hong@example.com에게 문의",
                                            "topics": [{"topic_id": topic.topic_id, "label": "연락처 010-1234-5678"}]}, "openai_llm")
        self.assertEqual(topic.label, "연락처 [PHONE]")
        self.assertEqual(package.recommendation.plain_language_summary, "담당 [EMAIL]에게 문의")


class NoOpinionTest(unittest.TestCase):
    def test_empty_answers_are_excluded_and_real_ones_kept(self):
        for text in ("딱히 없습니다", "해당 사항 없음", "별도 의견 없습니다.", "...", "개선사항 없음", "할 말 없음", "-", "없음\n해당 없음",
                     "없습니다. 감사합니다.", "건의할 사항 없습니다", "드릴 말씀이 없습니다", "별 의견 없음", "없는 것 같습니다", "무응답", "잘 모르겠습니다", "0"):
            with self.subTest(text=text):
                self.assertTrue(is_no_opinion(text))
        for text in ("회의실이 없음", "소통이 없다", "의견을 낼 창구가 없습니다", "불편 사항 없음", "휴가 쓸 여유가 없어요", "급여",
                     "전혀 개선 없습니다", "감사합니다", "건의할 창구가 없음", "답변 없음", "바라는 점 많음", "10", "없음. 다만 식당 메뉴는 아쉽습니다."):
            with self.subTest(text=text):
                self.assertFalse(is_no_opinion(text))

    def test_answers_that_only_decline_are_excluded(self):
        for text in ("따로 적지 않겠습니다", "쓸 내용이 없어요", "이번 문항은 넘어갈게요", "의견 제출 안 함", "떠오르는 의견이 없네요", "글쎄요",
                     "별말 없음", "이 항목은 무응답으로 할게요", "빈칸으로 둘게요", "의 견 없 음", "업슴", "몰겠음", "없음, 감사합니다", "(없음)",
                     "No comment.", "I don't know."):
            with self.subTest(text=text):
                self.assertTrue(is_no_opinion(text))
        # 같은 낱말을 쓰지만 내용이 있는 말이다.
        for text in ("건의해도 답이 없습니다", "문의에 응답하지 않음", "내 의견에 응답하지 않는다", "의견을 제출할 수 없다", "제안이 전달되지 않습니다",
                     "더 바랄 것이 없습니다", "요청이 거부되었습니다", "말할 사람이 없습니다", "요청한 적 없습니다", "의견은 없지만 급여가 적습니다",
                     "내용이 생략되었습니다", "쓸 시간이 없어요"):
            with self.subTest(text=text):
                self.assertFalse(is_no_opinion(text))

    def test_mask_marks_do_not_become_topic_words(self):
        text = "제 차 12가3456 등록과 카드 1234-5678-9012-3456 결제, 여권번호 M12345678, 생년월일 1985.03.12, 카톡 아이디 honggil99 문의"
        words = tokenize_keywords(mask_pii(text)[0])
        self.assertIn("등록", words)
        self.assertEqual([word for word in words if word.isascii()], [])


class FasterModelSameResultTest(unittest.TestCase):
    def test_batch_lda_matches_scikit_learn(self):
        texts = ["평가 기준 공개", "평가 등급 면담", "주차 공간 부족", "주차 요금 인하", "교육 과정 확대", "교육 강의 자료"] * 4
        _, matrix = _count_vectorize([f"{text} {index % 5}번째 의견 회의 {texts[index - 1]}" for index, text in enumerate(texts)])
        for topics in (2, 3, 5):
            reference = LatentDirichletAllocation(n_components=topics, random_state=42, learning_method="batch", max_iter=30)
            expected = reference.fit_transform(matrix)
            weights, components = _batch_lda(matrix, topics, 42)
            np.testing.assert_allclose(weights, expected, atol=1e-6)
            np.testing.assert_allclose(components, reference.components_, atol=1e-5)


class CountReconcileTest(unittest.TestCase):
    def setUp(self):
        texts = OPINIONS * 3 + ["없음", "", "😀"]
        rows = [["조직문화 진단"], ["번호", "부서", "의견"]] + [[i, "총무팀", t] for i, t in enumerate(texts)]
        self.package = analyze_table(load_table_bytes(make_xlsx([("응답", rows)]), "a.xlsx"), text_column="의견", group_columns=[])

    def test_overview_sheet_adds_up(self):
        tally = response_tally(self.package)
        self.assertEqual(tally["total"], 15)
        self.assertEqual(tally["no_opinion"], 2)
        self.assertEqual(tally["total"], tally["no_opinion"] + tally["placed"] + tally["unassigned"])
        self.assertEqual(tally["placed"], sum(topic.count for topic in self.package.selected_topics))
        with tempfile.TemporaryDirectory() as folder:
            book = load_workbook(export_excel(self.package, Path(folder) / "r.xlsx"))
        values = {row[0]: row[1] for row in book["요약"].iter_rows(values_only=True) if row[0]}
        self.assertEqual((values["전체 응답"], values["무응답"], values["토픽 합계"], values["미분류"]),
                         (15, 2, tally["placed"], tally["unassigned"]))
        header, *body = book["원자료_토픽배정"].iter_rows(values_only=True)
        self.assertEqual([row[header.index("원본 파일 행")] for row in body], list(range(3, 18)))

    def test_no_group_choice_means_no_cross_table(self):
        self.assertEqual((self.package.group_columns, self.package.cross_analysis), ([], []))


class PrivacyTest(unittest.TestCase):
    def test_personal_numbers_with_particles_are_masked(self):
        cases = {
            "010-1234-5678로 연락 주세요": "[PHONE]로 연락 주세요",
            "01012345678입니다": "[PHONE]입니다",
            "010.1234.5678, 010 1234 5678": "[PHONE], [PHONE]",
            "+82-10-1234-5678로": "[PHONE]로",
            "문의 hong.gd@example.co.kr로": "문의 [EMAIL]로",
            "02-123-4567은 통화 중": "[PHONE]은 통화 중",
            "(031) 123-4567": "[PHONE]",
            "900101-1234567을 적음": "[RESIDENT_ID]을 적음",
            "사번은 20260001 이고": "[EMPLOYEE_ID] 이고",
            "계좌번호는 110-123-456789입니다": "계좌번호는 [ACCOUNT]입니다",
            "국민은행 123456-01-234567": "국민은행 [ACCOUNT]",
            "계좌번호 123 456 789012": "계좌번호 [ACCOUNT]",
            "연락처: 0212345678": "연락처: [PHONE]",
        }
        for text, expected in cases.items():
            with self.subTest(text=text):
                self.assertEqual(mask_pii(text)[0], expected)

    def test_ordinary_numbers_stay(self):
        for text in ("2026-12-24까지", "예산 1000-2000만원", "2025.01.01-2025.12.31 기간", "주 52시간, 3.5점", "2026-0110-1234호 공문",
                     "우리 부서 2026년 10월 11일 12시", "대구 2025-2026 사업", "통장 개설 3건"):
            with self.subTest(text=text):
                self.assertEqual(mask_pii(text)[0], text)

    def test_numeric_cell_in_group_column_is_masked(self):
        rows = [{"의견": OPINIONS[0], "구분": 9001011234567, "점수": 4.5}]
        self.assertEqual(preprocess_documents(rows, "의견", ["구분", "점수"])[0].metadata, {"구분": "[RESIDENT_ID]", "점수": 4.5})

    def test_group_combination_of_one_person_is_hidden(self):
        pairs = [("A", "X")] + [("A", "Y")] * 6 + [("B", "X")] * 6 + [("B", "Y")]
        documents = preprocess_documents([{"의견": "주차 공간 부족", "부서": a, "직급": b} for a, b in pairs], "의견", ["부서", "직급"])
        shown = list(row_group_values(documents, ["부서", "직급"]).values())
        self.assertEqual(shown[0], [SMALL_GROUP_LABEL] * 2)
        self.assertEqual(shown[1], ["A", "Y"])
        self.assertEqual(shown[-1], [SMALL_GROUP_LABEL] * 2)

    def test_small_group_and_group_contact_do_not_reach_reports(self):
        rows = [["부서", "담당자", "의견"]] + [["총무팀", "hong@example.kr", t] for t in OPINIONS * 3] + [["감사실장", "kim@example.kr", OPINIONS[0]]]
        package = analyze_table(load_table_bytes(make_csv(rows), "a.csv"), text_column="의견", group_columns=["부서", "담당자"])
        with tempfile.TemporaryDirectory() as folder:
            book = load_workbook(export_excel(package, Path(folder) / "r.xlsx"))
            with zipfile.ZipFile(export_word(package, Path(folder) / "r.docx")) as archive:
                word = archive.read("word/document.xml").decode()
        cells = " ".join(str(cell) for sheet in book for row in sheet.iter_rows(values_only=True) for cell in row)
        for text in (cells, word):
            for secret in ("감사실장", "hong@", "kim@"):
                self.assertNotIn(secret, text)
        self.assertIn(SMALL_GROUP_LABEL, cells)
        self.assertIn("총무팀", cells)


class GuidanceTest(unittest.TestCase):
    """오류 문구에 원인과 다음에 할 일이 함께 있어야 한다."""

    def upload_error(self, data, filename, sheet_name=None):
        with self.assertRaises(InputError) as caught:
            load_table_bytes(data, filename, sheet_name=sheet_name)
        return str(caught.exception)

    def test_each_file_problem_has_its_own_guidance(self):
        old_excel = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1" + bytes(600)
        locked = old_excel + "EncryptedPackage".encode("utf-16-le")
        for data, filename, words in (
            (b"", "a.csv", ("빈 파일",)),
            (old_excel, "a.xls", ("97-2003", ".xlsx", "저장")),
            (old_excel, "a.xlsx", ("97-2003", ".xlsx")),
            (locked, "a.xlsx", ("암호", "해제")),
            (b"PK\x03\x04broken", "a.xlsx", ("손상", "다시 저장")),
            (b"<html><table>", "a.xls", ("엑셀 파일이 아닙니다", "CSV")),
            (b"hwp", "a.hwp", (".hwp", ".xlsx")),
        ):
            with self.subTest(filename=filename, words=words):
                message = self.upload_error(data, filename)
                for word in words:
                    self.assertIn(word, message)

    def test_missing_sheet_and_column_list_what_exists(self):
        data = make_xlsx([("응답", [["번호", "의견"], [1, OPINIONS[0]]])])
        self.assertIn("응답", self.upload_error(data, "a.xlsx", "결과"))
        with self.assertRaises(InputError) as caught:
            analyze_table(load_table_bytes(data, "a.xlsx"), text_column="건의")
        self.assertIn("건의", str(caught.exception))
        self.assertIn("의견", str(caught.exception))

    def test_topic_summary_is_korean(self):
        self.assertIn("주요 단어", label_topic(["평가", "등급"], ["평가 등급을 공개해 주세요"]).summary)

    def test_sentence_column_with_time_word_in_header_is_free_text(self):
        self.assertEqual(profile_column("시간외근무 관련 의견", OPINIONS).detected_type, "Free-text Response")
        self.assertEqual(profile_column("이메일", ["a1@example.kr", "b2@example.kr"]).detected_type, "Identifier")


class ResourceTest(unittest.TestCase):
    def setUp(self):
        rows = [["의견"]] + [[f"{a} {b} 문제를 풀어 주세요 {i}"] for i in range(5) for a in ("평가", "주차", "교육", "급여")
                            for b in ("기준", "공간", "강의")]
        self.data = make_csv(rows)

    def test_every_offered_alternative_keeps_its_assignments(self):
        """배정을 비운 뒤에도 더 적게, 더 잘게로 고를 수 있는 대안과 그 내용이 전과 같아야 한다."""
        full = analyze_table(load_table_bytes(self.data, "a.csv"), text_column="의견").recommendation
        before = {(count, way): _select_alternative(full.candidates, count, way) for count in range(1, 13) for way in (-1, 1)}
        kept = {id(item): list(item.assignments) for item in full.candidates}
        release_unused_assignments(full)
        for (count, way), candidate in before.items():
            with self.subTest(topics=count, way=way):
                self.assertIs(_select_alternative(full.candidates, count, way), candidate)
                if candidate:
                    self.assertEqual(candidate.assignments, kept[id(candidate)])
        self.assertTrue(full.recommended.assignments)
        self.assertLess(sum(bool(item.assignments) for item in full.candidates), len(full.candidates) / 2)
        self.assertTrue(all(item.topics and item.metrics for item in full.candidates))

    def test_old_runs_leave_memory_but_still_open(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(api, "_STORE", StorageRepository(Path(tmp) / "a.db")):
            client = TestClient(api.app, base_url="http://127.0.0.1")
            uploaded = client.post("/datasets/upload?filename=a.csv", content=self.data).json()
            ids = [client.post("/model-runs?compact=true", json={"dataset_id": uploaded["dataset_id"], "text_column": "의견"}).json()["run_id"]
                   for _ in range(api._RUNS.limit + 1)]
            self.assertEqual(len(api._RUNS), api._RUNS.limit)
            self.assertNotIn(ids[0], api._RUNS)
            page = client.get(f"/model-runs/{ids[0]}/documents").json()
            self.assertEqual(page["total"], 60)
            self.assertTrue(all(row["assignment"] for row in page["items"]))
            recommendation = client.get(f"/model-runs/{ids[0]}/recommendation?compact=true").json()
            other = recommendation["wider"] or recommendation["detailed"]
            edited = client.post(f"/model-runs/{ids[0]}/edits", json={
                "edit_type": "select_candidate", "payload": {"candidate_id": other["candidate_id"]}, "user_id": "담당자"})
            self.assertEqual(edited.status_code, 200, edited.text)
            self.assertEqual(len(edited.json()["topics"]), other["topic_count"])
            # 후보 비교표에 쓰는 값은 그대로 보낸다.
            self.assertTrue(all(item["metrics"] and item["params"]["engine"] for item in recommendation["candidates"]))

    def test_large_survey_is_parsed_once(self):
        texts = [f"평가 기준 의견 {index}" for index in range(5000)]
        _topic_words.cache_clear()
        self.addCleanup(_topic_words.cache_clear)
        with patch("survey_insight.preprocessing.analyze_morphemes", return_value=(Morpheme("평가", "NNG", 0, 2),)) as parse:
            for _ in range(3):
                self.assertEqual([tokenize_keywords(text) for text in texts], [["평가"]] * 5000)
        self.assertEqual(parse.call_count, 5000)
        words = tokenize_keywords(texts[0])
        words.append("덧붙인 말")
        self.assertNotIn("덧붙인 말", tokenize_keywords(texts[0]))


class ExportReuseTest(unittest.TestCase):
    def test_report_is_rebuilt_only_after_an_edit(self):
        rows = [["의견"]] + [[f"{name} 문제를 풀어 주세요 {i}"] for name in ("평가", "주차", "교육") for i in range(6)]
        package = analyze_table(load_table_bytes(make_csv(rows), "a.csv"), text_column="의견")
        with tempfile.TemporaryDirectory() as tmp, patch.object(api, "_EXPORT_DIR", Path(tmp)):
            run_id = "run_0123456789ab"
            with patch.object(api, "export_excel", wraps=api.export_excel) as build:
                api._build_export(package, run_id, "excel")
                path = api._build_export(package, run_id, "excel")
                self.assertEqual(build.call_count, 1)
                topic = package.selected_topics[0].topic_id
                apply_edit(package, "rename_topic", {"topic_id": topic, "label": "새 이름"}, "담당자")
                api._build_export(package, run_id, "excel")
                self.assertEqual(build.call_count, 2)
                book = load_workbook(path)
                self.assertIn("새 이름", str(list(book["토픽요약"].values)))
                path.unlink()
                self.assertTrue(api._build_export(package, run_id, "excel").is_file())


class ApiMessageTest(unittest.TestCase):
    def test_wrong_requests_are_answered_in_korean(self):
        client = TestClient(api.app)
        run = "run_0123456789ab"
        calls = [client.get(f"/exports/{run}/hwp/download"), client.get(f"/exports/{run}/excel/download"),
                 client.post("/exports", json={"run_id": run, "type": "hwp"}), client.post("/exports", json={"run_id": "../a", "type": "excel"}),
                 client.get(f"/model-runs/{run}/recommendation"), client.delete(f"/model-runs/{run}"), client.delete("/datasets/ds_0123456789ab"),
                 client.post(f"/model-runs/{run}/edits", json={"edit_type": "rename_topic", "payload": {}})]
        for response in calls:
            with self.subTest(url=str(response.url)):
                self.assertGreaterEqual(response.status_code, 400)
                self.assertLess(response.status_code, 500)
                detail = response.json()["detail"]
                self.assertRegex(detail if isinstance(detail, str) else detail[0]["msg"], "[가-힣]{2,}.*(세요|니다)")


class PrepareModelTest(unittest.TestCase):
    def test_screen_asks_to_read_the_model_after_upload(self):
        client = TestClient(api.app, base_url="http://127.0.0.1")
        for ready in (True, False):
            with patch.object(api, "prepare_local_model", return_value=ready) as prepare:
                self.assertEqual(client.post("/local-embeddings/prepare").json(), {"ready": ready})
                prepare.assert_called_once_with()
        page = client.get("/").text
        self.assertIn('fetch("/local-embeddings/prepare", { method: "POST" })', page)
        self.assertGreaterEqual(page.count("prepareLocalModel();"), 2)


class OtherSiteTest(unittest.TestCase):
    def test_other_hosts_and_origins_are_refused(self):
        client = TestClient(api.app)
        local = {"host": "127.0.0.1:8001"}
        self.assertEqual(client.get("/health", headers=local).status_code, 200)
        self.assertEqual(client.get("/projects/recent", headers={"host": "evil.example:8001"}).status_code, 400)
        url = "/datasets/upload?filename=a.csv"
        self.assertEqual(client.post(url, content=b"x", headers={**local, "origin": "https://evil.example"}).status_code, 403)
        # 같은 화면에서 보낸 요청은 파일 검사까지 간다(빈 파일 안내).
        same = client.post(url, content=b"", headers={**local, "origin": "http://127.0.0.1:8001"})
        self.assertIn("빈 파일", same.json()["detail"])
        with patch.dict("os.environ", {"SURVEY_INSIGHT_ALLOWED_HOSTS": "survey.local"}):
            self.assertEqual(client.get("/health", headers={"host": "survey.local"}).status_code, 200)


class ReportRecordTest(unittest.TestCase):
    """결재와 감사 때 보는 기록: 언제 어떤 파일로, 누가 무엇을 고치고 검토했는지."""

    def setUp(self):
        rows = [["부서", "의견"]] + [["총무팀", f"{name} 문제를 풀어 주세요 {i}"] for name in ("평가", "주차", "교육") for i in range(8)]
        self.package = analyze_table(load_table_bytes(make_csv(rows), "2026 조직문화 설문.csv"), text_column="의견")
        self.package.created_at = "2026-12-24T16:30:00+00:00"
        self.package.project["survey_period"] = "2026.11.3.~11.14."
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)

    def _texts(self):
        book = load_workbook(export_excel(self.package, self.folder / "a.xlsx"))
        with zipfile.ZipFile(export_word(self.package, self.folder / "a.docx")) as archive:
            word = archive.read("word/document.xml").decode("utf-8")
        slides = Presentation(export_powerpoint(self.package, self.folder / "a.pptx")).slides
        return book, word, "\n".join(shape.text_frame.text for slide in slides for shape in slide.shapes if shape.has_text_frame)

    def test_reports_say_when_and_from_what_they_were_made(self):
        book, word, slides = self._texts()
        overview = {row[0]: row[1] for row in book["요약"].values}
        made = local_time(self.package.created_at)
        self.assertEqual(datetime.strptime(made, "%Y-%m-%d %H:%M").astimezone(timezone.utc).isoformat(), self.package.created_at)
        self.assertEqual(overview["분석한 파일"], "2026 조직문화 설문.csv")
        self.assertEqual(overview["외부 AI"], "쓰지 않음")
        self.assertEqual(overview["담당자 검토"], "아직 검토하지 않음")
        self.assertEqual(overview["분석 번호"], self.package.recommendation.run_id)
        for text in (word, slides):
            self.assertIn("2026.11.3.~11.14.", text)
            self.assertIn(made, text)
        self.package.project.update(survey_period="", llm_provider="openai", llm_interpretation_status="enhanced")
        book, word, _ = self._texts()
        self.assertNotIn("조사 기간", {row[0] for row in book["요약"].values})
        self.assertIn("OpenAI에 개인정보를 가린 응답을 보내도록 설정함(해석에 반영함)", word)

    def test_reviewer_time_and_notes_are_in_every_report(self):
        for nobody in ("", "system", "api-user"):
            with self.assertRaises(ValueError):
                apply_edit(self.package, "record_review", {"decision": "approved"}, nobody)
        apply_edit(self.package, "record_review", {"decision": "approved", "notes": "노조 협의 뒤 배포, 문의 010-1234-5678"}, "홍길동")
        book, word, slides = self._texts()
        when = local_time(self.package.project["human_review"]["reviewed_at"])
        for text in (str(list(book["요약"].values)), word, slides):
            self.assertIn(f"검토 완료(홍길동, {when})", text)
            self.assertIn("노조 협의 뒤 배포", text)
            self.assertNotIn("010-1234-5678", text)
        apply_edit(self.package, "rename_topic", {"topic_id": self.package.selected_topics[0].topic_id, "label": "새 이름"}, "담당자")
        self.assertIn(f"다시 검토 필요(앞 검토: 홍길동, {when})", self._texts()[1])

    def test_edit_log_names_what_changed(self):
        first, second, third = self.package.selected_topics[:3]
        old = f"{first.topic_id} {first.label}({first.count}건)"
        apply_edit(self.package, "rename_topic", {"topic_id": first.topic_id, "label": "평가 제도"}, "담당자")
        merged = f"{second.topic_id} {second.label}({second.count}건)"
        apply_edit(self.package, "merge_topics", {"source_topic_ids": [first.topic_id, second.topic_id], "target_label": "합침"}, "담당자")
        apply_edit(self.package, "exclude_topic", {"topic_id": third.topic_id}, "담당자")
        rows = list(self._texts()[0]["편집이력"].values)[1:]
        self.assertEqual([row[2] for row in rows], ["토픽 이름 바꾸기", "토픽 합치기", "토픽 빼기"])
        self.assertEqual(rows[0][3:5], (old, f"{first.topic_id} 평가 제도({first.count}건)"))
        self.assertIn(merged, rows[1][3])
        self.assertIn("합침(16건)", rows[1][4])
        self.assertIn("결과에서 뺌", rows[2][4])
        self.assertRegex(rows[0][0], r"^\d{4}-\d\d-\d\d \d\d:\d\d$")

    def test_representative_opinion_must_be_a_real_answer_or_say_who_wrote_it(self):
        first, second = self.package.selected_topics[:2]
        apply_edit(self.package, "replace_representative", {"topic_id": first.topic_id, "response": "전 직원이 임금 동결에 동의합니다"}, "담당자")
        self.assertEqual(first.representative_responses[0], "(담당자 작성) 전 직원이 임금 동결에 동의합니다")
        where = {item.document_id: item.topic_id for item in self.package.assignments}
        mine = next(doc.redacted_text for doc in self.package.documents if where.get(doc.id) == first.topic_id)
        other = next(doc.redacted_text for doc in self.package.documents if where.get(doc.id) == second.topic_id)
        apply_edit(self.package, "replace_representative", {"topic_id": first.topic_id, "response": mine}, "담당자")
        self.assertEqual(first.representative_responses[0], mine)
        with self.assertRaises(ValueError):
            apply_edit(self.package, "replace_representative", {"topic_id": first.topic_id, "response": other}, "담당자")

    def test_first_run_conditions_survive_later_edits_in_storage(self):
        store = StorageRepository(self.folder / "a.db")
        store.save_run(package=self.package, metadata={"llm_provider": "openai", "text_column": "의견"})
        saved = store.save_run(package=self.package, metadata={"last_edit_type": "rename_topic"})
        self.assertEqual(saved.metadata_json, {"llm_provider": "openai", "text_column": "의견", "last_edit_type": "rename_topic"})

    def test_excel_cells_have_no_program_codes(self):
        book, _, _ = self._texts()
        for name in ("요약", "원자료_토픽배정", "토픽요약", "교차분석", "편집이력"):
            for row in list(book[name].values)[1:]:
                for value in row:
                    self.assertNotIsInstance(value, bool)
                    if isinstance(value, str) and value != self.package.recommendation.run_id:
                        self.assertNotRegex(value, r"[a-z]+_[a-z]+|[\[{]\"", f"{name}: {value}")


class ReportNameTest(unittest.TestCase):
    def test_personal_data_in_file_sheet_project_and_column_names_is_masked(self):
        """이름표에 적힌 연락처도 본문처럼 가린다. 열 미리보기 값도 화면으로 보내기 전에 가린다."""
        data = make_xlsx([("문의 010-1234-5678", [["이메일", "의견(문의 031-123-4567)"]]
                           + [[f"person{i}@example.org", f"{OPINIONS[i % 4]} {i}"] for i in range(24)])])
        table = load_table_bytes(data, "설문_lee@example.org.xlsx")
        package = analyze_table(table, project_name="조직진단 hong@example.org", text_column="의견(문의 031-123-4567)", group_columns=[])
        package.project["source_name"] = "설문_lee@example.org.xlsx"
        self.assertEqual({value for column in package.dataset_profile.columns if column.column_name == "이메일" for value in column.sample_values}, {"[EMAIL]"})
        with tempfile.TemporaryDirectory() as tmp:
            word, excel, ppt = (Path(tmp) / name for name in ("a.docx", "a.xlsx", "a.pptx"))
            export_word(package, word), export_excel(package, excel), export_powerpoint(package, ppt)
            texts = {"word": zipfile.ZipFile(word).read("word/document.xml").decode(),
                     "excel": " ".join(str(cell) for row in load_workbook(excel)["요약"].values for cell in row if cell),
                     "ppt": " ".join(shape.text_frame.text for slide in Presentation(ppt).slides for shape in slide.shapes if shape.has_text_frame)}
        for name, text in texts.items():
            with self.subTest(report=name):
                self.assertIn("조직진단 [EMAIL]", text)
                self.assertNotRegex(text, r"example\.org|1234|123-4567")


class ReportMatchesCalculationTest(unittest.TestCase):
    """보고서 문장이 실제로 한 계산, 실제 분모와 같은지 본다."""

    def setUp(self):
        words = ("기준", "공간", "시간", "자료", "신청", "안내", "비용", "절차")
        texts = [f"{name} {word} 문제 {i}" for name in ("평가", "주차", "교육", "급식", "휴가", "수당") for i, word in enumerate(words)]
        self.package = analyze_table(load_table_bytes(make_csv([["의견"]] + [[text] for text in texts]), "a.csv"), text_column="의견")

    def _word(self, package):
        with tempfile.TemporaryDirectory() as tmp, zipfile.ZipFile(export_word(package, Path(tmp) / "a.docx")) as archive:
            return re.sub("<[^>]+>", " ", archive.read("word/document.xml").decode("utf-8"))

    def test_share_basis_counts_unassigned_answers_of_natural_groups(self):
        self.assertIn("토픽 비율은 48건을 100%로 계산했습니다", self._word(self.package))
        natural = next(c for c in self.package.recommendation.candidates if c.topics and any(a.is_outlier for a in c.assignments))
        left = sum(a.is_outlier for a in natural.assignments)
        apply_edit(self.package, "select_candidate", {"candidate_id": natural.candidate_id}, "담당자")
        self.assertLess(sum(topic.share for topic in self.package.selected_topics), 0.99)
        text = self._word(self.package)
        self.assertIn(f"미분류 {left}건", text)
        self.assertIn("토픽 비율은 48건을 100%로 계산했습니다", text)
        apply_edit(self.package, "exclude_topic", {"topic_id": self.package.selected_topics[0].topic_id}, "담당자")
        rest = sum(topic.count for topic in self.package.selected_topics)
        self.assertIn(f"토픽 비율은 {rest}건을 100%로 계산했습니다", self._word(self.package))

    def test_method_text_only_claims_what_was_done(self):
        done = self._word(self.package)
        self.assertIn("500회 다시 뽑은", done)
        self.assertIn("80%로 5회", done)
        other = self.package.recommendation.wider or self.package.recommendation.detailed
        apply_edit(self.package, "select_candidate", {"candidate_id": other.candidate_id}, "담당자")
        text = self._word(self.package)
        self.assertNotIn("500회", text)
        self.assertIn("이 결과에는 bootstrap, 부분표본 재적합 진단을 하지 않았습니다", text)
        self.assertIn(f"이 결과는 {ENGINE_LABELS[other.params['engine']]} 결과이며", text)
        empty = analyze_table(load_table_bytes(make_csv([["의견"], ["없음"], ["없음"]]), "a.csv"), text_column="의견")
        self.assertNotIn("512개", self._word(empty))

    def test_share_wording_stays_right_after_edits(self):
        first = self.package.selected_candidate_id
        other = self.package.recommendation.wider or self.package.recommendation.detailed
        apply_edit(self.package, "exclude_topic", {"topic_id": self.package.selected_topics[0].topic_id}, "담당자")
        apply_edit(self.package, "rename_topic", {"topic_id": self.package.selected_topics[0].topic_id, "label": "새 이름"}, "담당자")
        for candidate, wording in ((None, "현재 남은 토픽 배정 중"), (other.candidate_id, "전체 유효 응답 중"), (first, "현재 남은 토픽 배정 중")):
            if candidate:
                apply_edit(self.package, "select_candidate", {"candidate_id": candidate}, "담당자")
            for topic in self.package.selected_topics:
                self.assertIn(wording, topic.plain_language_summary)


class ReportLayoutTest(unittest.TestCase):
    """토픽 9개를 넣어 보고서 세 가지에 모두 실리는지, 화면 밖으로 나가지 않는지 본다."""

    @classmethod
    def setUpClass(cls):
        rows = [["부서", "의견"]] + [["총무팀", f"{name} 문제를 풀어 주세요 {i}"] for name in ("평가", "주차", "교육") for i in range(8)]
        cls.package = analyze_table(load_table_bytes(make_csv(rows), "a.csv"), text_column="의견")
        base = cls.package.selected_topics[0]
        cls.package.selected_topics = [replace(base, topic_id=f"T{i:02d}", label=f"주제{i}번", count=i, sentiment_label="negative")
                                       for i in range(1, 10)]
        cls.folder = tempfile.TemporaryDirectory()
        folder = Path(cls.folder.name)
        cls.slides = Presentation(export_powerpoint(cls.package, folder / "a.pptx"))
        with zipfile.ZipFile(export_word(cls.package, folder / "a.docx")) as archive:
            cls.word = archive.read("word/document.xml").decode("utf-8")
            cls.rels = archive.read("word/_rels/document.xml.rels").decode("utf-8")

    @classmethod
    def tearDownClass(cls):
        cls.folder.cleanup()

    def _slide_text(self):
        parts = []
        for slide in self.slides.slides:
            for shape in slide.shapes:
                if shape.has_text_frame:
                    parts.append(shape.text_frame.text)
                elif shape.has_table:
                    parts += [cell.text for row in shape.table.rows for cell in row.cells]
        return "\n".join(parts)

    def test_every_topic_is_in_word_and_powerpoint(self):
        text = self._slide_text()
        for i in range(1, 10):
            self.assertEqual(text.count(f"T{i:02d} 주제{i}번"), 2)
            self.assertIn(f"주제{i}번 ({i}건)", text)
            self.assertIn(f"T{i:02d} 주제{i}번", self.word)

    def test_reports_use_korean_status_words(self):
        for text in (self._slide_text(), self.word):
            self.assertIn("아직 검토하지 않음", text)
            self.assertIn("부정", text)
            for code in ("not_reviewed", "negative", "neutral", "Executive Summary", "document_lexicon"):
                self.assertNotIn(code, text)

    def test_shapes_stay_inside_the_slide(self):
        for slide in self.slides.slides:
            for shape in slide.shapes:
                self.assertLessEqual(shape.top + shape.height, self.slides.slide_height)
                self.assertLessEqual(shape.left + shape.width, self.slides.slide_width)

    def test_word_tables_have_columns_and_styles_are_linked(self):
        self.assertEqual(self.word.count("<w:tbl>"), self.word.count("<w:tblGrid>"))
        self.assertIn('Target="styles.xml"', self.rels)


class PlainGuidanceTest(unittest.TestCase):
    def setUp(self):
        wishes = ["교육 과정을 늘려 주세요", "교육 강의 일정을 알려 주세요", "교육 자료를 나눠 주세요"]
        slow = ["수당 지급이 늦습니다", "수당 신청이 어렵습니다", "수당 정산이 늦고 복잡합니다"]
        rows = [["의견"]] + [[f"{text} {index}"] for index in range(4) for text in wishes + slow]
        self.package = analyze_table(load_table_bytes(make_csv(rows), "a.csv"), text_column="의견")

    def test_plain_requests_are_not_counted_as_doubtful(self):
        topics = self.package.selected_topics
        self.assertGreater(sum(topic.sentiment_review_count for topic in topics), 0)
        self.assertEqual(self.package.recommendation.sentiment_summary["context_review_count"], 0)
        self.assertFalse([topic.suggested_action for topic in topics if "문맥 검토" in topic.suggested_action])
        self.assertGreater(len({topic.suggested_action for topic in topics}), 1)
        self.assertIn("감정 낱말이 없는 응답", " ".join(topic.sentiment_plain_language for topic in topics))
        self.assertTrue(only_lacks_evidence({"review_reasons": ["no_dictionary_evidence"]}))
        self.assertFalse(only_lacks_evidence({"review_reasons": ("no_dictionary_evidence", "uncertain_or_question")}))

    def test_evidence_words_are_dictionary_forms(self):
        words = {word for topic in self.package.selected_topics for word in topic.sentiment_evidence}
        self.assertTrue({"늦다", "어렵다", "복잡"} <= words, words)

    def test_edit_errors_say_what_to_do_in_korean(self):
        first, second = (topic.topic_id for topic in self.package.selected_topics[:2])
        wrong = [("rename_topic", {"topic_id": "T99", "label": "이름"}, "담당자"), ("rename_topic", {"topic_id": first, "label": " "}, "담당자"),
                 ("merge_topics", {"source_topic_ids": [first], "target_label": "합침"}, "담당자"),
                 ("merge_topics", {"source_topic_ids": [first, "T99"], "target_label": "합침"}, "담당자"),
                 ("merge_topics", {"source_topic_ids": [first, second], "target_label": ""}, "담당자"),
                 ("exclude_topic", {"topic_id": "T99"}, "담당자"), ("record_review", {"decision": "approved"}, ""),
                 ("record_review", {"decision": "approved", "notes": "가" * 2001}, "담당자"), ("없는 고치기", {}, "담당자")]
        for kind, payload, user in wrong:
            with self.subTest(kind=kind, payload=str(payload)[:60]), self.assertRaises(ValueError) as raised:
                apply_edit(self.package, kind, payload, user)
            self.assertRegex(str(raised.exception), "[가-힣]{2,}.*(세요|니다)")


class ExternalFailureTest(unittest.TestCase):
    """외부 AI가 실패해도 분석은 끝나고, 까닭과 할 일을 우리말로 알린다. 키는 문구에 남지 않는다."""

    def test_failure_reason_tells_what_to_do(self):
        package = analyze_table(load_table_bytes(make_csv([["의견"]] + [[f"교육 자료 {i}번이 어렵습니다"] for i in range(6)]), "a.csv"), text_column="의견")
        key = "sk-" + "a1b2c3d4" * 5
        cases = [(HTTPError("https://api.openai.com", 401, "no", {}, None), "키를 다시 확인"), (HTTPError("https://api.openai.com", 404, "no", {}, None), "모델명"),
                 (HTTPError("https://api.openai.com", 429, "no", {}, None), "한도"), (HTTPError("https://api.openai.com", 503, "no", {}, None), "잠시 뒤"),
                 (URLError("no route"), "인터넷 연결"), (ValueError("bad"), "다른 모델")]
        for error, advice in cases:
            # 자동 검사는 외부 접속을 막고 돌므로 여기서만 푼다. 요청은 가짜라서 밖으로 나가지 않는다.
            with self.subTest(error=repr(error)), patch.dict("os.environ", {"SURVEY_INSIGHT_DISABLE_NETWORK": ""}), patch(
                    "urllib.request.urlopen", side_effect=error):
                warning = enhance_with_user_llm(package, provider="openai", api_key=key)[0]
                embedded = embed_texts_with_provider(["교육"], "openai", key).warnings[0]
                for text in (warning, embedded):
                    self.assertIn(advice, text)
                    self.assertNotIn(key, text)


class ReviewerEditTest(unittest.TestCase):
    def setUp(self):
        subjects = {"평가": "평가 등급 기준", "주차": "주차 공간 요금", "교육": "교육 강의 과정"}
        tails = ["공개해 주세요", "부족합니다", "개선해 주세요", "마음에 듭니다", "불편합니다", "늘려 주세요"]
        rows = [["번호", "부서", "의견"]] + [[i + 1, "총무팀", f"{text} {tail}"] for i, (text, tail) in
                                         enumerate((text, tail) for text in subjects.values() for tail in tails)]
        self.table = load_table_bytes(make_csv(rows), "a.csv")
        self.package = analyze_table(self.table, text_column="의견")

    def test_row_number_is_not_offered_as_group(self):
        self.assertEqual(self.package.group_columns, ["부서"])

    def test_alternative_topic_count_can_be_chosen_and_undone(self):
        recommendation = self.package.recommendation
        first = recommendation.recommended
        other = recommendation.wider or recommendation.detailed
        apply_edit(self.package, "select_candidate", {"candidate_id": other.candidate_id}, "담당자")
        self.assertEqual(self.package.selected_topics, other.topics)
        tally = response_tally(self.package)
        self.assertEqual(tally["placed"], sum(topic.count for topic in other.topics))
        self.assertEqual(sum(row["count"] or 0 for row in self.package.cross_analysis if not row["suppressed"])
                         + sum(topic.count for topic in other.topics if topic.count < 5), tally["placed"])
        self.assertIn("담당자가 자동 권장안 대신", recommendation.plain_language_summary)
        apply_edit(self.package, "select_candidate", {"candidate_id": first.candidate_id}, "담당자")
        self.assertEqual(self.package.selected_topics, first.topics)
        self.assertIn("처음 자동으로 권장한", recommendation.plain_language_summary)
        self.assertFalse(first.params["selected_by_user"])
        with self.assertRaisesRegex(ValueError, "대안"):
            apply_edit(self.package, "select_candidate", {"candidate_id": "없음"}, "담당자")

    def test_excluded_answers_keep_their_reason_after_switching_back(self):
        first = self.package.recommendation.recommended
        other = self.package.recommendation.wider or self.package.recommendation.detailed
        apply_edit(self.package, "exclude_topic", {"topic_id": self.package.selected_topics[0].topic_id}, "담당자")
        reasons = [doc.topic_exclusion_reason for doc in self.package.documents]
        for candidate in (other, first):
            apply_edit(self.package, "select_candidate", {"candidate_id": candidate.candidate_id}, "담당자")
        self.assertIn("user_excluded_topic", reasons)
        self.assertEqual([doc.topic_exclusion_reason for doc in self.package.documents], reasons)

    def test_merge_warning_leaves_with_the_merged_topics(self):
        other = self.package.recommendation.wider or self.package.recommendation.detailed
        first = self.package.recommendation.recommended
        ids = [topic.topic_id for topic in self.package.selected_topics]
        apply_edit(self.package, "merge_topics", {"source_topic_ids": ids[:2], "target_label": "합침"}, "담당자")
        self.assertIn(RESTRUCTURE_WARNING, self.package.recommendation.warnings)
        apply_edit(self.package, "select_candidate", {"candidate_id": other.candidate_id}, "담당자")
        self.assertNotIn(RESTRUCTURE_WARNING, self.package.recommendation.warnings)
        self.assertNotIn(RESTRUCTURE_WARNING, self.package.recommendation.quality_warnings)
        # 합친 안으로 돌아가면 경고도 돌아온다.
        apply_edit(self.package, "select_candidate", {"candidate_id": first.candidate_id}, "담당자")
        self.assertIn(RESTRUCTURE_WARNING, self.package.recommendation.warnings)

    def test_text_column_is_never_used_as_a_group(self):
        package = analyze_table(self.table, text_column="의견", group_columns=["의견", "부서"])
        self.assertEqual(package.group_columns, ["부서"])

    def test_excluded_topic_moves_to_unassigned(self):
        topic = self.package.selected_topics[0]
        apply_edit(self.package, "exclude_topic", {"topic_id": topic.topic_id}, "담당자")
        tally = response_tally(self.package)
        self.assertEqual(tally["unassigned"], topic.count)
        self.assertEqual(tally["total"], tally["placed"] + tally["unassigned"] + tally["no_opinion"])


class MoveAnswerTest(unittest.TestCase):
    """엉뚱한 토픽에 든 응답 한 건을 담당자가 바로잡는다. 옮긴 뒤에도 건수, 감정, 교차표가 서로 맞아야 한다."""

    def setUp(self):
        subjects = {"평가": "평가 등급 기준", "주차": "주차 공간 요금", "교육": "교육 강의 과정"}
        tails = ["공개해 주세요", "부족합니다", "개선해 주세요", "마음에 듭니다", "불편합니다", "늘려 주세요"]
        texts = [f"{text} {tail}" for text in subjects.values() for tail in tails]
        rows = [["부서", "의견"]] + [["총무팀" if i % 2 else "연구팀", text] for i, text in enumerate(texts * 2 + ["없음"])]
        self.package = analyze_table(load_table_bytes(make_csv(rows), "a.csv"), text_column="의견")
        self.placed = {a.document_id: a for a in self.package.assignments}

    def _move(self, documents, **target):
        return apply_edit(self.package, "move_responses", {"document_ids": [doc.id for doc in documents], **target}, "담당자")

    def _members(self, topic_id):
        ids = {a.document_id for a in self.package.assignments if a.topic_id == topic_id}
        return [doc for doc in self.package.documents if doc.id in ids]

    def _check_totals(self):
        package = self.package
        sizes = Counter(a.topic_id for a in package.assignments if not a.is_outlier)
        self.assertEqual({topic.topic_id: topic.count for topic in package.selected_topics}, dict(sizes))
        for topic in package.selected_topics:
            texts = {doc.redacted_text for doc in self._members(topic.topic_id)}
            self.assertEqual(sum(topic.sentiment_distribution.values()), topic.count)
            self.assertTrue(topic.representative_responses and set(topic.representative_responses) <= texts)
            self.assertLessEqual(sum(row["count"] or 0 for row in package.cross_analysis if row["topic_id"] == topic.topic_id), topic.count)
        self.assertAlmostEqual(sum(topic.share for topic in package.selected_topics), 1, delta=0.003)
        self.assertEqual({row["topic_id"] for row in package.cross_analysis}, set(sizes))
        self.assertEqual(package.recommendation.recommended.topic_count, len(sizes))
        tally = response_tally(package)
        self.assertEqual(tally["total"], tally["placed"] + tally["unassigned"] + tally["no_opinion"])

    def test_one_answer_moves_and_only_that_answer(self):
        source, target = self.package.selected_topics[:2]
        doc = self._members(source.topic_id)[0]
        before = {a.document_id: a.topic_id for a in self.package.assignments}
        sizes = (source.count, target.count)
        edit = self._move([doc], topic_id=target.topic_id)
        after = {a.document_id: a.topic_id for a in self.package.assignments}
        self.assertEqual({key for key in after if after[key] != before[key]}, {doc.id})
        self.assertEqual((source.count, target.count), (sizes[0] - 1, sizes[1] + 1))
        self.assertNotIn(doc.redacted_text, source.representative_responses if doc.redacted_text not in
                         {d.redacted_text for d in self._members(source.topic_id)} else [])
        self.assertEqual(self.placed[doc.id].score_method, "user_assigned")
        self._check_totals()
        self.assertIn(RESTRUCTURE_WARNING, self.package.recommendation.warnings)
        self.assertIn(f"옮긴 응답: {doc.source_row}행. 옮긴 곳: {target.topic_id} {target.label}", edit_change(edit)[1])
        with tempfile.TemporaryDirectory() as tmp:
            book = load_workbook(export_excel(self.package, Path(tmp) / "a.xlsx"))
        self.assertEqual(book["편집이력"]["C2"].value, "응답 옮기기")
        raw = {row[0]: row for row in book["원자료_토픽배정"].iter_rows(min_row=2, values_only=True)}
        self.assertTrue(any("담당자가 옮김" in str(value) for value in raw[1 + self.package.documents.index(doc)]))

    def test_whole_topic_can_move_to_a_new_one_with_an_unused_number(self):
        source = self.package.selected_topics[0]
        used = {topic.topic_id for topic in self.package.selected_topics}
        self._move(self._members(source.topic_id), new_label="따로 볼 의견 010-1234-5678")
        new = self.package.selected_topics[-1]
        self.assertNotIn(new.topic_id, used)
        self.assertNotIn(source.topic_id, {topic.topic_id for topic in self.package.selected_topics})
        self.assertEqual((new.label, new.count), ("따로 볼 의견 [PHONE]", source.count or new.count))
        self.assertTrue(new.keywords)
        self._check_totals()

    def test_unassigned_and_excluded_answers_can_come_back(self):
        first, second = self.package.selected_topics[:2]
        moved, dropped = self._members(first.topic_id)[0], self._members(second.topic_id)[0]
        self._move([moved], topic_id="OUTLIER")
        self.assertEqual(moved.topic_exclusion_reason, "user_unassigned")
        self.assertEqual(response_tally(self.package)["unassigned"], 1)
        self._check_totals()
        apply_edit(self.package, "exclude_topic", {"topic_id": second.topic_id}, "담당자")
        self._move([moved, dropped], topic_id=first.topic_id)
        self.assertEqual((moved.topic_exclusion_reason, dropped.topic_exclusion_reason), (None, None))
        self.assertIn(dropped.id, {doc.id for doc in self._members(first.topic_id)})
        self._check_totals()

    def test_moved_answers_survive_saving_and_switching_candidates(self):
        first = self.package.recommendation.recommended
        other = self.package.recommendation.wider or self.package.recommendation.detailed
        doc = self._members(self.package.selected_topics[0].topic_id)[0]
        self._move([doc], topic_id="OUTLIER")
        with tempfile.TemporaryDirectory() as tmp:
            repo = StorageRepository(Path(tmp) / "a.db")
            run_id = repo.save_run(package=self.package).run_id
            self.package = repo.get_run(run_id).to_analysis_package()
        self.assertEqual(self.package.user_edits[-1].after["moved"], {"to": "미분류", "rows": [f"{doc.source_row}행"]})
        for candidate, reason in ((other, None), (first, "user_unassigned")):
            apply_edit(self.package, "select_candidate", {"candidate_id": candidate.candidate_id}, "담당자")
            self.assertEqual(next(d for d in self.package.documents if d.id == doc.id).topic_exclusion_reason, reason)

    def test_later_merge_or_exclusion_keeps_the_reviewers_choice(self):
        ids = [topic.topic_id for topic in self.package.selected_topics]
        doc = self._members(ids[0])[0]
        self._move([doc], topic_id=ids[1])
        apply_edit(self.package, "exclude_topic", {"topic_id": ids[2]}, "담당자")
        self.assertEqual((self.placed[doc.id].topic_id, self.placed[doc.id].needs_review), (ids[1], False))
        self._check_totals()

    def test_impossible_moves_are_refused_without_changing_anything(self):
        topic = self.package.selected_topics[0]
        doc = self._members(topic.topic_id)[0]
        blank = next(d for d in self.package.documents if d.is_no_opinion)
        everyone = [d for d in self.package.documents if not d.is_no_opinion]
        before = Counter(a.topic_id for a in self.package.assignments)
        for documents, target, message in (([], {"topic_id": topic.topic_id}, "찾을 수 없습니다"), ([blank], {"topic_id": topic.topic_id}, "무응답"),
                                           ([doc], {"topic_id": topic.topic_id}, "이미"), ([doc], {"topic_id": "T99"}, "T99"),
                                           ([doc], {"new_label": " "}, "빈칸"), (everyone, {"topic_id": "OUTLIER"}, "하나도 남지 않습니다")):
            with self.subTest(message=message), self.assertRaisesRegex(ValueError, message):
                self._move(documents, **target)
        with self.assertRaisesRegex(ValueError, "찾을 수 없습니다"):
            apply_edit(self.package, "move_responses", {"topic_id": topic.topic_id}, "담당자")
        self.assertEqual(Counter(a.topic_id for a in self.package.assignments), before)
        self.assertEqual(self.package.user_edits, [])


class UnknownSentimentTest(unittest.TestCase):
    """감정 낱말이 없는 불만을 중립으로 적으면 불만이 없다고 읽힌다. '판단 못함'으로 나눠 적는다."""

    def setUp(self):
        texts = ["야간 수당 계산이 틀렸습니다", "교육 과정을 늘려 주세요", "평가 기준이 불공정합니다", "교육 자료가 유익했습니다"]
        rows = [["의견"]] + [[f"{text} {i}"] for i in range(8) for text in texts] + [["없음"]]
        self.package = analyze_table(load_table_bytes(make_csv(rows), "a.csv"), text_column="의견")
        self.unknown = sum(doc.sentiment.get("evidence_status") == "no_match" for doc in self.package.documents)

    def test_every_report_counts_unknown_apart_from_neutral(self):
        self.assertGreaterEqual(self.unknown, 8)
        with tempfile.TemporaryDirectory() as tmp:
            book = load_workbook(export_excel(self.package, Path(tmp) / "a.xlsx"))
            slides = Presentation(export_powerpoint(self.package, Path(tmp) / "a.pptx"))
        rows = list(book["감정분포"].iter_rows(min_row=2, max_row=2 + len(self.package.selected_topics), values_only=True))
        head = [cell.value for cell in book["감정분포"][1]]
        self.assertEqual(head[1:6], ["긍정", "중립", "판단 못함", "부정", "혼합"])
        self.assertEqual(rows[0][3], self.unknown)
        self.assertEqual(sum(rows[0][1:6]), 32)
        self.assertEqual(sum(row[3] for row in rows[1:]), self.unknown)
        for row, topic in zip(rows[1:], self.package.selected_topics):
            self.assertEqual(sum(row[1:6]), topic.count)
        raw = book["원자료_토픽배정"]
        column = next(i for i, cell in enumerate(raw[1]) if cell.value == "감정")
        self.assertEqual(Counter(row[column] for row in raw.iter_rows(min_row=2, values_only=True))["판단 못함"], self.unknown)
        table = next(shape.table for slide in slides.slides for shape in slide.shapes if shape.has_table and shape.table.cell(0, 1).text == "긍정")
        self.assertEqual([cell.text for cell in table.rows[0].cells][3], "판단 못함")
        self.assertEqual(sum(int(row.cells[3].text) for row in list(table.rows)[1:]), self.unknown)
        shown = " ".join(topic.sentiment_plain_language for topic in self.package.selected_topics)
        self.assertEqual(sum(map(int, re.findall(r"판단 못함 (\d+)건", shown))), self.unknown)

    def test_a_topic_without_feeling_words_is_not_called_neutral(self):
        topic = self.package.selected_topics[0]
        topic.sentiment_label = "neutral"
        cells = next(table for table in word_tables(self.package) if "감정 신호" in table[0])
        self.assertTrue(cells[1][3].startswith("뚜렷하지 않음"))

    def test_answers_can_be_listed_by_unknown(self):
        run_id = self.package.recommendation.run_id
        with patch.object(api, "_RUNS", {run_id: self.package}):
            client = TestClient(api.app)
            found = {name: client.get(f"/model-runs/{run_id}/documents?sentiment_label={name}").json()["total"]
                     for name in ("positive", "neutral", "unknown", "negative", "mixed")}
        self.assertEqual((found["unknown"], sum(found.values())), (self.unknown, 32))


class GroupTableTest(unittest.TestCase):
    """집단별 표는 화면, 워드, 엑셀의 건수가 같고 숨긴 칸이 어디서도 드러나지 않아야 한다."""

    def setUp(self):
        words = {"평가": "평가 등급 기준", "주차": "주차 공간 요금", "교육": "교육 강의 과정"}
        rows = [["소속", "의견"]]
        for number, name in enumerate(words):
            for team in range(8):
                size = 2 if (number, team) == (1, 3) else 6
                rows += [[f"{team + 1}팀", f"{words[name]} 문제를 풀어 주세요 {i}"] for i in range(size)]
        self.package = analyze_table(load_table_bytes(make_csv(rows), "조직진단.csv"), text_column="의견", group_columns=["소속"],
                                     project_name='2026 조직진단: 상/하반기 "전 직원"')

    def test_word_table_is_the_same_as_the_screen_and_the_cross_table(self):
        table = group_tables(self.package)[0]
        self.assertEqual(table["groups"], [f"{i}팀" for i in range(1, 9)])
        shown = {(row["topic_id"], row["group_value"]): row for row in self.package.cross_analysis}
        hidden = 0
        for topic in table["topics"]:
            for group, cell in zip(table["groups"], topic["cells"]):
                hidden += cell["hidden"]
                if cell["hidden"]:
                    self.assertIsNone(cell["count"])
                    self.assertIsNone(cell["share"])
                elif cell["count"]:
                    self.assertEqual(cell["count"], shown[(topic["topic_id"], group)]["count"])
        self.assertGreaterEqual(hidden, 2)  # 숨긴 칸이 하나뿐이면 합계에서 빼서 알 수 있다.
        parts = [table for table in word_tables(self.package) if table[0][0] == "토픽" and table[0][-1] == "합계"]
        self.assertEqual([len(part[0]) for part in parts], [8, 4])  # 여덟 집단은 여섯과 둘로 나눈다.
        for index, topic in enumerate(table["topics"], start=1):
            cells = parts[0][index][1:-1] + parts[1][index][1:-1]
            self.assertEqual([cell == "숨김" for cell in cells], [cell["hidden"] for cell in topic["cells"]])
            self.assertEqual([int(cell.split()[0]) for cell in cells if cell != "숨김"],
                             [cell["count"] for cell in topic["cells"] if not cell["hidden"]])
            self.assertEqual({part[index][-1] for part in parts}, {str(topic["count"])})

    def test_screen_gets_the_table_and_reports_are_named_after_the_project(self):
        run_id = self.package.recommendation.run_id
        with patch.object(api, "_RUNS", {run_id: self.package}):
            client = TestClient(api.app)
            answer = client.get(f"/model-runs/{run_id}/groups").json()
            self.assertEqual(answer["tables"], group_tables(self.package))
            self.assertIn("숨김", answer["note"])
            self.assertEqual(client.get("/model-runs/run_missing/groups").status_code, 404)
        name = report_file_name(self.package)
        self.assertRegex(name, r"^2026 조직진단 상 하반기 전 직원_\d{8}$")
        self.package.project["name"] = " /:* "
        self.assertRegex(report_file_name(self.package), r"^설문 자유응답 분석_\d{8}$")


if __name__ == "__main__":
    unittest.main()
