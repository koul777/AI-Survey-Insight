from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

import numpy as np
from sklearn.cluster import KMeans
from sklearn.metrics import adjusted_rand_score

from survey_insight import local_embeddings


class LocalEmbeddingTests(unittest.TestCase):
    def test_missing_model_never_downloads_during_analysis(self) -> None:
        with tempfile.TemporaryDirectory() as tmp, patch.object(local_embeddings, "local_model_path", return_value=Path(tmp)):
            with patch.object(local_embeddings, "_load_model") as load:
                result = local_embeddings.embed_texts_locally(["한국어 설문"])
        load.assert_not_called()
        self.assertEqual(result.vectors.size, 0)
        self.assertTrue(result.warnings)

    def test_encoder_uses_clustering_prefix_and_validates_shape(self) -> None:
        model = Mock()
        model.tokenizer.encode.return_value = [1, 2]
        model.encode.return_value = np.asarray([[1.0, 0.0], [0.0, 1.0]])
        with patch.object(local_embeddings, "local_embedding_status", return_value={"available": True}), patch.object(local_embeddings, "_load_model", return_value=model):
            result = local_embeddings.embed_texts_locally(["급여", "보수"])
        self.assertEqual(result.source, "local_sentence_transformer")
        self.assertEqual(model.encode.call_args.args[0], ["query: 급여", "query: 보수"])
        self.assertTrue(model.encode.call_args.kwargs["normalize_embeddings"])

    def test_encoder_failure_is_explicit_fallback(self) -> None:
        with patch.object(local_embeddings, "local_embedding_status", return_value={"available": True}), patch.object(local_embeddings, "_load_model", side_effect=ValueError("sensitive local path")):
            result = local_embeddings.embed_texts_locally(["응답"])
        self.assertEqual(result.vectors.size, 0)
        self.assertNotIn("sensitive local path", str(result.warnings))

    def test_long_document_preserves_all_chunks(self) -> None:
        model = Mock()
        model.tokenizer.encode.return_value = list(range(600))
        model.tokenizer.decode.side_effect = ["긴 응답의 앞부분", "긴 응답의 뒷부분"]
        model.encode.return_value = np.asarray([[1.0, 0.0], [0.0, 1.0]])
        with patch.object(local_embeddings, "local_embedding_status", return_value={"available": True}), patch.object(local_embeddings, "_load_model", return_value=model):
            result = local_embeddings.embed_texts_locally(["긴 응답"])
        self.assertEqual(result.vectors.shape, (1, 2))
        self.assertEqual(result.diagnostics["encoded_chunks"], 2)
        self.assertGreater(result.vectors[0, 1], 0)
        self.assertAlmostEqual(float(np.linalg.norm(result.vectors[0])), 1.0)

    def test_same_text_is_encoded_once_until_answers_are_forgotten(self) -> None:
        model, asked = Mock(), []
        model.tokenizer.encode.side_effect = lambda text, **_: list(range(len(text)))

        def encode(chunks: list[str], **_: object) -> np.ndarray:
            asked.append(list(chunks))
            return np.asarray([[len(chunk), 1.0] for chunk in chunks]) / np.asarray([[np.hypot(len(chunk), 1.0)] for chunk in chunks])

        model.encode.side_effect = encode
        with patch.object(local_embeddings, "local_embedding_status", return_value={"available": True}), patch.object(local_embeddings, "_load_model", return_value=model):
            first = local_embeddings.embed_texts_locally(["교육 지원", "급여", "교육 지원"]).vectors
            again = local_embeddings.embed_texts_locally(["급여", "주차 공간", "교육 지원"]).vectors
            self.assertEqual(asked, [["query: 교육 지원", "query: 급여"], ["query: 주차 공간"]])
            np.testing.assert_array_equal(first[0], first[2])
            np.testing.assert_array_equal(first[[1, 0]], again[[0, 2]])
            local_embeddings.forget_vectors()
            local_embeddings.embed_texts_locally(["급여"])
            self.assertEqual(asked[-1], ["query: 급여"])
            with patch.object(local_embeddings, "_VECTOR_LIMIT", 2):
                self.assertEqual(len(local_embeddings.embed_texts_locally(["가", "나", "다"]).vectors), 3)
            self.assertEqual(list(local_embeddings._vectors), ["query: 나", "query: 다"])

    def test_encoding_uses_its_own_thread_count_and_restores_it(self) -> None:
        used = [2]
        torch = SimpleNamespace(get_num_threads=lambda: used[-1], set_num_threads=used.append)
        with patch.dict("sys.modules", {"torch": torch}), patch.dict("os.environ", {"SURVEY_INSIGHT_EMBEDDING_THREADS": "6"}):
            with self.assertRaises(KeyError), local_embeddings._embedding_threads():
                self.assertEqual(used, [2, 6])
                raise KeyError
        self.assertEqual(used, [2, 6, 2])

    def test_preparing_reads_the_model_early_and_never_downloads(self) -> None:
        with patch.object(local_embeddings, "local_embedding_status", return_value={"available": False}), patch.object(local_embeddings, "_load_model") as load:
            self.assertFalse(local_embeddings.prepare_local_model())
        load.assert_not_called()
        with patch.object(local_embeddings, "local_embedding_status", return_value={"available": True}), patch.object(local_embeddings, "_load_model") as load:
            self.assertTrue(local_embeddings.prepare_local_model())
            load.assert_called_once()
            load.side_effect = OSError("sensitive local path")
            self.assertFalse(local_embeddings.prepare_local_model())

    def _speech_heavy_vectors(self) -> tuple[np.ndarray, np.ndarray]:
        """주제 차이는 작고, 모두에게 공통인 성분과 말투 차이가 큰 벡터를 흉내 낸다."""
        rng = np.random.default_rng(3)
        topic = np.repeat(np.arange(4), 15)
        signal = np.eye(4, 64)[topic] * 0.6
        style = np.eye(4, 64, k=20)[rng.integers(0, 4, len(topic))] * 1.2
        vectors = np.ones(64) * 2 + signal + style + rng.normal(scale=0.05, size=(60, 64))
        return vectors / np.linalg.norm(vectors, axis=1, keepdims=True), topic

    def test_grouping_space_uses_topic_words_to_look_past_speech_style(self) -> None:
        vectors, topic = self._speech_heavy_vectors()
        words = np.ones((60, 64)) + np.eye(4, 64)[topic]
        result = local_embeddings.EmbeddingResult(words / np.linalg.norm(words, axis=1, keepdims=True), "local_sentence_transformer", "m", [])
        with patch.object(local_embeddings, "embed_texts_locally", return_value=result) as embed:
            space = local_embeddings.grouping_space(vectors, ["단어"] * 60, 42)
            again = local_embeddings.grouping_space(vectors, ["단어"] * 60, 42)
        embed.assert_called_with(["단어"] * 60)
        np.testing.assert_allclose(space, again)
        self.assertEqual(space.shape, (60, local_embeddings.GROUPING_AXES))
        np.testing.assert_allclose(np.linalg.norm(space, axis=1), 1.0)
        fit = lambda matrix: adjusted_rand_score(topic, KMeans(4, n_init=10, random_state=0).fit_predict(matrix))
        self.assertGreater(fit(space), 0.95)
        self.assertGreater(fit(space), fit(vectors))

    def test_grouping_space_falls_back_when_axes_cannot_be_made(self) -> None:
        nothing = local_embeddings.EmbeddingResult(np.empty((0, 0)), "local_model_unavailable", "m", [])
        with patch.object(local_embeddings, "embed_texts_locally", return_value=nothing):
            vectors, _ = self._speech_heavy_vectors()
            self.assertEqual(local_embeddings.grouping_space(vectors, ["단어"] * 60, 42).shape, (60, 10))
            for small in (np.eye(2, 8), np.ones((5, 8)) / np.sqrt(8)):
                np.testing.assert_array_equal(local_embeddings.grouping_space(small, ["단어"] * len(small), 42), small)

    def test_setup_respects_offline_flag(self) -> None:
        with patch.dict("os.environ", {"SURVEY_INSIGHT_DISABLE_NETWORK": "1"}):
            with self.assertRaises(RuntimeError):
                local_embeddings.download_local_model()
