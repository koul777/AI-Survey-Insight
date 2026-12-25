from __future__ import annotations

import json
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

import numpy as np
from sklearn.feature_extraction.text import CountVectorizer
from sklearn.metrics import adjusted_rand_score

from survey_insight.embeddings import EmbeddingResult
from survey_insight.models import CandidateSolution, TableData, Topic
from survey_insight.pipeline import analyze_table
from survey_insight.topics import (
    _coherence,
    _fit_nmf,
    _lda_input_diagnostics,
    _near_best_position,
    _normalize_nmf_factors,
    _refit_candidate_labels,
    _result_quality_review_reasons,
)


class TopicNumericalQualityTests(unittest.TestCase):
    def test_bigram_does_not_count_as_a_third_word_for_lda_sufficiency(self) -> None:
        vectorizer = CountVectorizer(ngram_range=(1, 2))
        matrix = vectorizer.fit_transform(["red apple", "blue berry", "red apple", "blue berry"])
        self.assertTrue(np.all(np.asarray((matrix > 0).sum(axis=1)).ravel() == 3))
        diagnostics = _lda_input_diagnostics(matrix, vectorizer)
        self.assertEqual(diagnostics["input_median_distinct_terms"], 2)
        self.assertFalse(diagnostics["input_evidence_sufficient"])
        self.assertEqual(diagnostics["input_term_count_unit"], "unigram")

    def test_non_cooccurring_singletons_are_not_perfectly_coherent(self) -> None:
        topic = Topic("T01", "words", "", 2, 1.0, ["alpha", "beta"], [])
        disjoint = CountVectorizer().fit(["alpha", "beta"])
        together = CountVectorizer().fit(["alpha beta", "alpha beta"])
        score_disjoint = _coherence(disjoint, disjoint.transform(["alpha", "beta"]), [topic])
        score_together = _coherence(together, together.transform(["alpha beta", "alpha beta"]), [topic])
        self.assertLess(score_disjoint, 0.5)
        self.assertGreater(score_together, score_disjoint)
        self.assertLess(score_together, 1.0)

    def test_nmf_assignments_do_not_depend_on_arbitrary_factor_scaling(self) -> None:
        original_weights = np.asarray([[0.9, 0.1], [0.2, 0.8], [0.51, 0.49], [0.3, 0.7]])
        original_components = np.asarray([[1.0, 0.0], [0.0, 1.0]])
        predictions = []
        for scale in [np.asarray([1.0, 1.0]), np.asarray([0.01, 100.0])]:
            fitted = Mock()
            fitted.fit_transform.return_value = original_weights * scale
            fitted.components_ = original_components / scale[:, None]
            with patch("survey_insight.topics.NMF", return_value=fitted):
                result = _fit_nmf(original_weights @ original_components, 2, 42)
            self.assertIsNotNone(result)
            labels, weights, components = result
            np.testing.assert_allclose(weights @ components, original_weights @ original_components)
            np.testing.assert_allclose(components.sum(axis=1), 1.0)
            np.testing.assert_allclose(weights / weights.sum(axis=1)[:, None], original_weights)
            predictions.append(labels)
        np.testing.assert_array_equal(predictions[0], predictions[1])
        np.testing.assert_array_equal(predictions[0], [0, 1, 0, 1])

    def test_zero_nmf_component_stays_finite_without_invented_weight(self) -> None:
        weights, components = _normalize_nmf_factors(
            np.asarray([[2.0, 3.0]]), np.asarray([[1.0, 1.0], [0.0, 0.0]])
        )
        self.assertTrue(np.isfinite(weights).all())
        self.assertTrue(np.isfinite(components).all())
        self.assertEqual(weights[0, 1], 0.0)
        np.testing.assert_allclose(weights @ components, [[2.0, 2.0]])

    def test_nmf_zero_evidence_row_is_an_outlier(self) -> None:
        fitted = Mock()
        fitted.fit_transform.return_value = np.asarray([[1.0, 0.0], [0.0, 1.0], [0.0, 0.0]])
        fitted.components_ = np.eye(2)
        with patch("survey_insight.topics.NMF", return_value=fitted):
            result = _fit_nmf(np.asarray([[1, 0], [0, 1], [0, 0]]), 2, 42)
        self.assertIsNotNone(result)
        np.testing.assert_array_equal(result[0], [0, 1, -1])

    def test_single_component_nmf_does_not_assign_empty_vector(self) -> None:
        result = _fit_nmf(np.asarray([[1, 0], [0, 0], [2, 1]]), 1, 42)
        np.testing.assert_array_equal(result[0], [0, -1, 0])
        self.assertEqual(result[1][1, 0], 0.0)
        np.testing.assert_allclose(result[2].sum(axis=1), 1.0)

    def test_resampling_keeps_minibatch_nmf_below_size_threshold(self) -> None:
        matrix = np.asarray([[1, 0], [0, 1], [1, 0], [0, 1]])
        with patch("survey_insight.topics._fit_nmf", return_value=None) as fit:
            _refit_candidate_labels("nmf_minibatch", matrix, matrix, None, 2, 42)
        self.assertIs(fit.call_args.kwargs["use_minibatch"], True)

    def test_resampling_keeps_minibatch_kmeans_below_size_threshold(self) -> None:
        matrix = np.asarray([[1, 0], [0, 1], [1, 0], [0, 1]])
        with patch("survey_insight.topics._cluster", return_value=None) as fit:
            _refit_candidate_labels("kmeans", matrix, matrix, None, 2, 42, use_minibatch=True)
        self.assertIs(fit.call_args.kwargs["use_minibatch"], True)


class SemanticChoiceTests(unittest.TestCase):
    """로컬 의미 모델을 켰을 때 뜻으로 나뉜 묶음과 알맞은 토픽 수를 고르는지 본다. 벡터는 시험용으로 만든다."""

    def test_topic_count_choice_depends_on_the_space(self) -> None:
        counts = np.asarray([2, 3, 4, 5, 6, 7])
        flat = np.asarray([0.560, 0.570, 0.575, 0.580, 0.590, 0.600])
        self.assertEqual(counts[_near_best_position(flat, counts, "semantic")], 4)
        self.assertEqual(counts[_near_best_position(flat, counts, "tfidf")], 7)
        peaked = np.asarray([0.40, 0.45, 0.60, 0.594, 0.50, 0.50])
        self.assertEqual(counts[_near_best_position(peaked, counts, "semantic")], 4)
        self.assertEqual(counts[_near_best_position(peaked, counts, "tfidf")], 4)

    def test_groups_follow_meaning_when_words_point_elsewhere(self) -> None:
        # 낱말은 네 가지가 고르게 섞이고, 뜻(가짜 벡터)은 급여·시설·교육·소통으로 나뉜다.
        words = ("시간", "장소", "안내", "순서")
        gold = [topic for topic in range(4) for _ in range(12)]
        rows = [{"response": f"{words[i % 4]} 문제를 {i}번째로 적습니다"} for i in range(48)]
        axes = np.eye(4, 32)[gold]
        vectors = np.ones(32) * 3 + axes + np.random.default_rng(1).normal(scale=0.05, size=(48, 32))
        vectors /= np.linalg.norm(vectors, axis=1, keepdims=True)

        def fake(texts):
            self.assertEqual(len(texts), 48)
            return EmbeddingResult(vectors, "local_sentence_transformer", "test-model", [])

        with patch("survey_insight.topics.embed_texts_locally", fake), patch("survey_insight.local_embeddings.embed_texts_locally", fake):
            package = analyze_table(TableData(["response"], rows), text_column="response", group_columns=[], local_embeddings=True)
        chosen = package.recommendation.recommended
        self.assertEqual(chosen.params["evaluation_space"], "local_semantic_axes")
        self.assertEqual(chosen.topic_count, 4)
        self.assertEqual(adjusted_rand_score(gold, [item.topic_id for item in package.assignments]), 1.0)
        by_words = [c for c in package.recommendation.candidates if "embedding" not in c.params["engine"] and c.topic_count == 4]
        self.assertFalse(any(candidate.params["quality_gate_passed"] for candidate in by_words))
        reasons = [reason for candidate in by_words for reason in candidate.params["quality_gate_reasons"]]
        self.assertTrue(any("문장의 뜻으로" in reason for reason in reasons))

    def test_separation_of_shapeless_answers_is_sent_to_review(self) -> None:
        def candidate(space: str, separation: float) -> CandidateSolution:
            return CandidateSolution("c", 4, {"evaluation_space": space}, {"semantic_quality": separation}, 0.5)

        self.assertTrue(_result_quality_review_reasons(candidate("local_semantic_axes", 0.20)))
        self.assertFalse(_result_quality_review_reasons(candidate("local_semantic_axes", 0.30)))
        self.assertTrue(_result_quality_review_reasons(candidate("tfidf", 0.04)))
        self.assertFalse(_result_quality_review_reasons(candidate("tfidf", 0.20)))


class TopicEvidenceIntegrationTests(unittest.TestCase):
    def test_topic_review_count_restores_duplicate_response_frequency(self) -> None:
        rows = [{"response": text} for text in [
            "교육이 좋다는 말에 동의하지 않습니다.",
            "교육이 좋다는 말에 동의하지 않습니다.",
            "교육이 유익합니다.",
        ]]
        package = analyze_table(TableData(["response"], rows), text_column="response", group_columns=[])
        self.assertEqual(sum(topic.count for topic in package.selected_topics), 3)
        self.assertEqual(sum(topic.sentiment_review_count for topic in package.selected_topics), 2)
        self.assertEqual(sum(bool(doc.sentiment.get("needs_review")) for doc in package.documents), 2)
        for topic in package.selected_topics:
            if topic.sentiment_review_count:
                self.assertIn("문맥 검토", topic.suggested_action)
                self.assertNotIn("확산", topic.suggested_action)
                self.assertIn("확정하지", topic.sentiment_plain_language)

    def test_low_overlap_language_does_not_claim_reliable_topics(self) -> None:
        fixture = json.loads((Path(__file__).parent / "fixtures/topic_paraphrases.json").read_text(encoding="utf-8"))
        rows = [{"response": text} for texts in fixture["topics"].values() for text in texts]
        package = analyze_table(TableData(["response"], rows), text_column="response", group_columns=[])
        candidate = package.recommendation.recommended
        self.assertEqual(candidate.params["result_quality_status"], "review_required")
        self.assertTrue(candidate.params["result_quality_reasons"])
        self.assertEqual(candidate.params["coherence_method"], "jeffreys_smoothed_conditional_cooccurrence")
        self.assertEqual(len(package.assignments), len(rows))

    def test_imbalanced_topics_keep_minority_subject_and_observed_frequencies(self) -> None:
        fixture = json.loads((Path(__file__).parent / "fixtures/korean_analysis.json").read_text(encoding="utf-8"))
        rows = [
            {"response": text, "gold": subject}
            for subject, texts in fixture["topics"].items()
            for text in texts[:4 if subject == "시설" else 8]
        ]
        # Repeated answers increase reported frequency, not the modeling unit.
        repeated_rows = rows + rows[:8] * 3
        package = analyze_table(TableData(["response", "gold"], repeated_rows),
                                text_column="response", group_columns=[])
        assigned = {a.document_id: a.topic_id for a in package.assignments}
        self.assertGreaterEqual(adjusted_rand_score(
            [row["gold"] for row in repeated_rows], [assigned[doc.id] for doc in package.documents]), 0.9)
        self.assertEqual(len(package.selected_topics), 3)
        self.assertEqual(package.recommendation.analysis_diagnostics["model_fit_document_count"], len(rows))
        self.assertEqual(sorted(topic.count for topic in package.selected_topics), [4, 8, 32])
        self.assertEqual(sum(topic.count for topic in package.selected_topics), len(repeated_rows))


if __name__ == "__main__":
    unittest.main()
