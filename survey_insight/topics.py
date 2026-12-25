from __future__ import annotations

import math
import os
import warnings
from collections import Counter, defaultdict
from dataclasses import replace
from typing import Any

import numpy as np
from scipy.sparse import csr_matrix
from scipy.special import psi

# Restricted Windows sessions may block joblib's legacy WMIC probe and print a
# misleading traceback even though analysis continues normally.
os.environ.setdefault("LOKY_MAX_CPU_COUNT", str(max(1, min(os.cpu_count() or 1, 61))))

from sklearn.cluster import AgglomerativeClustering, DBSCAN, KMeans, MiniBatchKMeans
from sklearn.decomposition import MiniBatchNMF, NMF
from sklearn.exceptions import ConvergenceWarning
from sklearn.feature_extraction.text import CountVectorizer, TfidfVectorizer
from sklearn.metrics import adjusted_rand_score, silhouette_score
from sklearn.metrics.pairwise import cosine_similarity
from sklearn.preprocessing import Normalizer
from sklearn.decomposition import TruncatedSVD
from threadpoolctl import threadpool_limits

from .embeddings import embed_texts_with_provider
from .local_embeddings import embed_texts_locally, grouping_space
from .explanations import apply_plain_language_explanations
from .labeling import label_topic
from .models import (
    CandidateSolution,
    Recommendation,
    TextDocument,
    Topic,
    TopicAssignment,
    new_id,
)
from .preprocessing import tokenize_keywords, tokenizer_source, valid_documents
from .sentiment import topic_sentiment_fields


SCORE_WEIGHTS = {
    "semantic_quality": 0.30,
    "coherence": 0.25,
    "coverage": 0.15,
    "diversity": 0.10,
    "labelability": 0.10,
    "balance": 0.10,
}
WEIGHT_SENSITIVITY_SCENARIOS = 512
# 점수 차이가 이 비율 안이면 같은 수준으로 본다. 어느 수를 권할지는 _near_best_position이 정한다.
NEAR_BEST_SHARE = {"tfidf": 0.01, "semantic": 0.08}
METRIC_PROFILE = "heuristic_v7_smoothed_cooccurrence"
# 군집 분리도가 이보다 낮으면 검토 필요로 알린다. 로컬 의미 좌표(10축)에서는 구조가 없는 자료도 0.17~0.23이 나온다.
MINIMUM_SEPARATION = {"local_semantic_axes": 0.25}
DEFAULT_MINIMUM_SEPARATION = 0.05
WEIGHT_MULTIPLIER_RANGE = (0.50, 1.50)
ASSIGNMENT_BOOTSTRAP_REPEATS = 500
LARGE_DATASET_THRESHOLD = 5000
LARGE_DATASET_CANDIDATE_COUNT = 8
SILHOUETTE_SAMPLE_SIZE = 2000


def recommend_topics(documents: list[TextDocument], *args: Any, **kwargs: Any) -> Recommendation:
    """설문 크기의 작은 행렬에서는 스레드를 나누는 비용이 계산보다 커서 한 스레드로 돌린다."""
    if len(documents) > LARGE_DATASET_THRESHOLD:
        return _recommend_topics(documents, *args, **kwargs)
    with threadpool_limits(limits=1):
        return _recommend_topics(documents, *args, **kwargs)


def _recommend_topics(
    documents: list[TextDocument],
    seed: int = 42,
    embedding_provider: str | None = None,
    embedding_api_key: str | None = None,
    embedding_base_url: str | None = None,
    embedding_model: str | None = None,
    azure_api_version: str | None = None,
    enable_bertopic: bool = False,
    local_embeddings: bool = False,
) -> Recommendation:
    all_valid = valid_documents(documents)
    valid = []
    excluded = []
    for document in all_valid:
        if not document.topic_tokens and document.topic_exclusion_reason != "no_topic_terms":
            document.topic_tokens = tokenize_keywords(document.redacted_text)
        if document.topic_tokens:
            valid.append(document)
        else:
            document.topic_exclusion_reason = "no_topic_terms"
            excluded.append(document)
    topic_documents = valid
    unique_documents: dict[str, TextDocument] = {}
    for document in topic_documents:
        unique_documents.setdefault(document.redacted_text, document)
    valid = list(unique_documents.values())
    n = len(valid)
    mode, topic_range, min_topic_size, warnings = topic_policy(n)
    unique_count = len({tuple(doc.topic_tokens) for doc in valid})
    topic_range = (1, max(1, min(topic_range[1], unique_count, n // max(1, min_topic_size))))
    if excluded:
        warnings.append(f"주제 단어가 없는 {len(excluded)}개 응답은 토픽 적합에서 제외하고 감정분석에만 포함했습니다.")
    if not tokenizer_source().startswith("kiwi"):
        warnings.append("Kiwi 형태소 분석기를 사용하지 못해 대체 토큰화로 분석했습니다. 한국어 결과를 재검토하세요.")
    duplicate_count = len(topic_documents) - n
    if duplicate_count:
        warnings.append(f"동일 문장 반복 {duplicate_count}건은 모델 적합에서 중복을 제거했습니다. 토픽 건수와 감정 분포에는 원래 빈도를 반영합니다.")
    if n > LARGE_DATASET_THRESHOLD:
        warnings.append(
            "대용량 데이터는 MiniBatch K-Means·MiniBatch NMF와 대표 토픽 수 후보를 비교합니다. 전체 응답의 빈도는 유지합니다."
        )
    run_id = new_id("run")
    if n == 0:
        empty = _empty_candidate()
        empty.assignments = [_excluded_assignment(doc) for doc in excluded]
        recommendation = Recommendation(
            run_id=run_id,
            mode=mode,
            valid_response_count=0,
            allowed_topic_range=topic_range,
            minimum_topic_size=min_topic_size,
            recommended=empty,
            wider=None,
            detailed=None,
            candidates=[empty],
            warnings=warnings + ["분석 가능한 자유응답이 없습니다."],
        )
        return apply_plain_language_explanations(recommendation)
    texts = [doc.redacted_text for doc in valid]
    vectorizer, matrix = _vectorize(texts)
    if n > LARGE_DATASET_THRESHOLD:
        count_vectorizer, count_matrix = vectorizer, matrix
    else:
        count_vectorizer, count_matrix = _count_vectorize(texts)
    embedding_result = embed_texts_with_provider(
        texts,
        embedding_provider,
        embedding_api_key,
        base_url=embedding_base_url,
        model=embedding_model,
        azure_api_version=azure_api_version,
    )
    if local_embeddings and (embedding_result is None or not embedding_result.vectors.size):
        external_warnings = embedding_result.warnings if embedding_result else []
        embedding_result = embed_texts_locally(texts)
        warnings.extend(external_warnings)
    grouping_matrix, space_name = None, "tfidf"
    if embedding_result is not None and embedding_result.vectors.size:
        grouping_matrix, space_name = embedding_result.vectors, "semantic_embedding"
        if embedding_result.source == "local_sentence_transformer":
            grouping_matrix = grouping_space(embedding_result.vectors, [" ".join(doc.topic_tokens) for doc in valid], seed)
            if grouping_matrix is not embedding_result.vectors:
                space_name = "local_semantic_axes"
    candidates = _build_candidates(
        valid,
        vectorizer,
        matrix,
        count_vectorizer,
        count_matrix,
        topic_range,
        min_topic_size,
        seed,
        # 뜻으로 재면 LDA 묶음은 분리도 관문을 거의 넘지 못한다. 비교에는 넣되 토픽 수를 줄여 시간을 아낀다.
        coarse_lda=grouping_matrix is not None,
    )
    if grouping_matrix is not None:
        candidates.extend(
            _build_embedding_candidates(
                valid,
                vectorizer,
                matrix,
                grouping_matrix,
                topic_range,
                min_topic_size,
                seed,
                embedding_result.source,
                embedding_result.model,
            )
        )
    if enable_bertopic:
        bertopic_warnings: list[str] = []
        bertopic_metric_matrix = (
            embedding_result.vectors
            if embedding_result is not None and embedding_result.vectors.size
            else _lsa_embedding_matrix(matrix, seed)
        )
        bertopic_candidate = _build_bertopic_candidate(
            valid,
            vectorizer,
            matrix,
            bertopic_metric_matrix,
            topic_range,
            min_topic_size,
            seed,
            (
                embedding_result.source
                if embedding_result is not None and embedding_result.vectors.size
                else "local_tfidf_lsa"
            ),
            (
                embedding_result.model
                if embedding_result is not None and embedding_result.vectors.size
                else "TruncatedSVD"
            ),
            diagnostic_warnings=bertopic_warnings,
        )
        if bertopic_candidate is not None:
            candidates.append(bertopic_candidate)
        warnings.extend(bertopic_warnings)
    if not candidates:
        candidates = [_single_topic_candidate(valid, vectorizer, matrix, min_topic_size)]
    # Compare separation in one shared space. Scores from unrelated TF-IDF,
    # LSA and transformer spaces must not compete as though they were equal.
    evaluation_matrix = matrix if grouping_matrix is None else grouping_matrix
    _evaluate_candidates_in_common_space(candidates, valid, evaluation_matrix, space_name)
    _attach_weight_sensitivity(candidates, seed)
    candidates.sort(
        key=lambda candidate: (
            candidate.params.get("quality_gate_passed") is True,
            candidate.score,
            -candidate.topic_count,
        ),
        reverse=True,
    )
    for rank, candidate in enumerate(candidates, start=1):
        candidate.rank = rank
    recommended = _select_recommended(candidates)
    bertopic_preference_warning: str | None = None
    if enable_bertopic:
        recommended, bertopic_preference_warning = _prefer_bertopic_candidate(
            candidates, recommended
        )
    resampling_warning = _attach_resampling_diagnostic(
        recommended,
        valid,
        matrix,
        count_matrix,
        grouping_matrix,
        seed,
    )
    bootstrap_warning = _attach_assignment_bootstrap(recommended, valid, seed)
    wider = _select_alternative(candidates, recommended.topic_count, direction=-1)
    detailed = _select_alternative(candidates, recommended.topic_count, direction=1)
    selection_warnings = []
    if bertopic_preference_warning:
        selection_warnings.append(bertopic_preference_warning)
    if not any(bool(candidate.params.get("quality_gate_passed")) for candidate in candidates):
        selection_warnings.append(
            "모든 후보가 최소 토픽 크기 또는 분석 포함률 구조 관문을 충족하지 못해 차선 후보를 제시합니다."
        )
    if resampling_warning:
        selection_warnings.append(resampling_warning)
    if bootstrap_warning:
        selection_warnings.append(bootstrap_warning)
    for candidate in candidates:
        _restore_document_frequencies(candidate, valid, topic_documents)
        candidate.assignments.extend(_excluded_assignment(doc) for doc in excluded)
    if recommended.metrics.get("weight_acceptability", 1.0) < 0.50:
        selection_warnings.append(
            "가중치 시나리오에 따라 다른 후보가 자주 선택되어 권장안의 가중치 민감도가 높습니다."
        )
    quality_review_reasons = _result_quality_review_reasons(recommended)
    recommended.params["result_quality_status"] = (
        "review_required" if quality_review_reasons else "usable_with_human_review"
    )
    recommended.params["result_quality_reasons"] = quality_review_reasons
    if quality_review_reasons:
        selection_warnings.append(
            "자동 품질 기준을 충족하지 못해 이 결과는 권장안이 아니라 검토 필요 후보입니다: "
            + "; ".join(quality_review_reasons)
        )
    recommendation = Recommendation(
        run_id=run_id,
        mode=mode,
        valid_response_count=len(topic_documents),
        allowed_topic_range=topic_range,
        minimum_topic_size=min_topic_size,
        recommended=recommended,
        wider=wider,
        detailed=detailed,
        candidates=candidates,
        warnings=warnings + selection_warnings + (embedding_result.warnings if embedding_result else []),
        analysis_diagnostics={"model_fit_document_count": n,
                              "topic_analyzed_count": len(topic_documents),
                              "model_evaluation_unit": "unique_response_text",
                              "embedding": embedding_result.diagnostics if embedding_result else {}},
    )
    return apply_plain_language_explanations(recommendation)


def topic_policy(n: int) -> tuple[str, tuple[int, int], int, list[str]]:
    if n < 15:
        return "초소표본 모드", (1, 3), 2, ["통계적 토픽모델링보다 테마 코딩에 가까운 표본입니다."]
    if n < 30:
        return "소표본 모드", (1, 4), 2, ["유효 응답 수가 작아 결과는 탐색적 해석으로 사용해야 합니다."]
    if n < 50:
        return "소형 설문 모드", (1, 6), max(3, math.ceil(0.08 * n)), ["불안정 토픽 가능성을 확인해야 합니다."]
    if n < 200:
        return "표준 모드", (1, 10), max(4, math.ceil(0.04 * n)), []
    if n < 1000:
        return "대형 설문 모드", (1, 20), max(5, math.ceil(0.02 * n)), []
    return "대량 분석 모드", (1, 30), max(10, math.ceil(0.01 * n)), ["보고서용 토픽 수가 과도하게 늘지 않도록 검토해야 합니다."]


def _vectorize(texts: list[str]) -> tuple[TfidfVectorizer, Any]:
    vectorizer = TfidfVectorizer(
        tokenizer=tokenize_keywords,
        token_pattern=None,
        ngram_range=(1, 2),
        min_df=1,
        max_df=1.0,
        sublinear_tf=True,
        max_features=12000,
    )
    matrix = vectorizer.fit_transform(texts)
    return vectorizer, matrix


def _count_vectorize(texts: list[str]) -> tuple[CountVectorizer, Any]:
    """Build non-negative integer term counts for probabilistic topic models."""

    vectorizer = CountVectorizer(
        tokenizer=tokenize_keywords,
        token_pattern=None,
        ngram_range=(1, 2),
        min_df=1,
        max_df=1.0,
        max_features=12000,
    )
    matrix = vectorizer.fit_transform(texts)
    return vectorizer, matrix


def _topic_counts_for_analysis(n: int, topic_range: tuple[int, int]) -> list[int]:
    lower, upper = topic_range
    upper = min(upper, n)
    if upper < lower:
        return []
    counts = list(range(lower, upper + 1))
    return counts if n <= LARGE_DATASET_THRESHOLD else _coarse_topic_counts(counts)


def _coarse_topic_counts(counts: list[int]) -> list[int]:
    if len(counts) <= LARGE_DATASET_CANDIDATE_COUNT:
        return counts
    # Preserve simple 1/2/3-topic explanations even in very large surveys.
    # A coarse grid alone could miss three clear subjects and force a split.
    simple = [count for count in counts if count <= 3]
    positions = np.geomspace(max(counts[0], 4), counts[-1],
                             num=LARGE_DATASET_CANDIDATE_COUNT - len(simple))
    return sorted(set(simple) | {int(round(position)) for position in positions})


def _build_candidates(
    documents: list[TextDocument],
    vectorizer: TfidfVectorizer,
    matrix: Any,
    count_vectorizer: CountVectorizer,
    count_matrix: Any,
    topic_range: tuple[int, int],
    min_topic_size: int,
    seed: int,
    coarse_lda: bool = False,
) -> list[CandidateSolution]:
    candidates: list[CandidateSolution] = []
    n = len(documents)
    lower, upper = topic_range
    large_dataset = n > LARGE_DATASET_THRESHOLD
    topic_counts = _topic_counts_for_analysis(n, topic_range)
    lda_topic_counts = _coarse_topic_counts(topic_counts) if coarse_lda else topic_counts
    for labels in _cluster_dbscan_candidates(matrix, min_topic_size):
        natural_k = _topic_count_from_labels(labels)
        if lower <= natural_k <= min(upper, n):
            candidates.append(
                _candidate_from_labels(
                    documents,
                    vectorizer,
                    matrix,
                    labels,
                    natural_k,
                    min_topic_size,
                    "dbscan_lsa_natural",
                    extra_params={"feature_space": "tfidf_lsa", "topic_terms": "class_tfidf"},
                )
            )
    for k in topic_counts:
        labels = _cluster(matrix, k, seed)
        if labels is not None:
            candidates.append(
                _candidate_from_labels(
                    documents,
                    vectorizer,
                    matrix,
                    labels,
                    k,
                    min_topic_size,
                    "kmeans",
                    extra_params={
                        "feature_space": "tfidf",
                        "topic_terms": "class_tfidf",
                        "large_dataset_optimized": large_dataset,
                    },
                )
            )
        if n <= 250 and k > 1:
            agglom_labels = _cluster_agglomerative(matrix, k)
            if agglom_labels is not None:
                candidates.append(
                    _candidate_from_labels(
                        documents,
                        vectorizer,
                        matrix,
                        agglom_labels,
                        k,
                        min_topic_size,
                        "agglomerative",
                        extra_params={"feature_space": "tfidf", "topic_terms": "class_tfidf"},
                    )
                )
        if large_dataset:
            solution = _fit_nmf(matrix, k, seed)
            if solution is not None:
                nmf_labels, nmf_weights, nmf_components = solution
                candidates.append(_candidate_from_labels(
                    documents, vectorizer, matrix, nmf_labels, k, min_topic_size, "nmf_minibatch",
                    document_topic_weights=nmf_weights, topic_components=nmf_components,
                    extra_params={"feature_space": "tfidf", "topic_terms": "nmf_components_distinct_ngrams",
                                  "large_dataset_optimized": True, "nmf_objective": "frobenius"}))
            continue
        nmf_solution = _fit_nmf(matrix, k, seed)
        if nmf_solution is not None:
            nmf_labels, nmf_weights, nmf_components = nmf_solution
            candidates.append(
                _candidate_from_labels(
                    documents,
                    vectorizer,
                    matrix,
                    nmf_labels,
                    k,
                    min_topic_size,
                    "nmf",
                    document_topic_weights=nmf_weights,
                    topic_components=nmf_components,
                    extra_params={
                        "feature_space": "tfidf",
                        "topic_terms": "nmf_components_distinct_ngrams",
                        "nmf_objective": "frobenius",
                    },
                )
            )
        nmf_kl_solution = _fit_nmf(matrix, k, seed, objective="kullback-leibler")
        if nmf_kl_solution is not None:
            nmf_kl_labels, nmf_kl_weights, nmf_kl_components = nmf_kl_solution
            candidates.append(
                _candidate_from_labels(
                    documents,
                    vectorizer,
                    matrix,
                    nmf_kl_labels,
                    k,
                    min_topic_size,
                    "nmf_kl",
                    document_topic_weights=nmf_kl_weights,
                    topic_components=nmf_kl_components,
                    extra_params={
                        "feature_space": "tfidf",
                        "topic_terms": "nmf_components_distinct_ngrams",
                        "nmf_objective": "generalized_kullback_leibler",
                    },
                )
            )
        lda_solution = _fit_lda(count_matrix, k, seed) if k in lda_topic_counts else None
        if lda_solution is not None:
            lda_labels, lda_weights, lda_components = lda_solution
            candidates.append(
                _candidate_from_labels(
                    documents,
                    count_vectorizer,
                    count_matrix,
                    lda_labels,
                    k,
                    min_topic_size,
                    "lda",
                    metric_matrix=matrix,
                    document_topic_weights=lda_weights,
                    topic_components=lda_components,
                    extra_params={
                        "feature_space": "term_count",
                        "topic_terms": "lda_components_distinct_ngrams",
                    },
                )
            )
    return candidates


def _build_embedding_candidates(
    documents: list[TextDocument],
    vectorizer: TfidfVectorizer,
    keyword_matrix: Any,
    embedding_matrix: np.ndarray,
    topic_range: tuple[int, int],
    min_topic_size: int,
    seed: int,
    embedding_source: str,
    embedding_model: str,
) -> list[CandidateSolution]:
    candidates: list[CandidateSolution] = []
    n = len(documents)
    lower, upper = topic_range
    engine_prefix = _embedding_engine_prefix(embedding_source)
    for labels in _cluster_embedding_dbscan_candidates(embedding_matrix, min_topic_size):
        natural_k = _topic_count_from_labels(labels)
        if lower <= natural_k <= min(upper, n):
            candidates.append(
                _candidate_from_labels(
                    documents,
                    vectorizer,
                    keyword_matrix,
                    labels,
                    natural_k,
                    min_topic_size,
                    f"{engine_prefix}_dbscan",
                    metric_matrix=embedding_matrix,
                    extra_params={
                        "embedding_source": embedding_source,
                        "embedding_model": embedding_model,
                        "feature_space": "embedding",
                        "topic_terms": "class_tfidf",
                    },
                )
            )
    for k in _topic_counts_for_analysis(n, topic_range):
        labels = _cluster_embeddings_kmeans(embedding_matrix, k, seed)
        if labels is not None:
            candidates.append(
                _candidate_from_labels(
                    documents,
                    vectorizer,
                    keyword_matrix,
                    labels,
                    k,
                    min_topic_size,
                    f"{engine_prefix}_kmeans",
                    metric_matrix=embedding_matrix,
                    extra_params={
                        "embedding_source": embedding_source,
                        "embedding_model": embedding_model,
                        "feature_space": "embedding",
                        "topic_terms": "class_tfidf",
                    },
                )
            )
        agglom_labels = _cluster_agglomerative(embedding_matrix, k) if n <= 250 else None
        if agglom_labels is not None:
            candidates.append(
                _candidate_from_labels(
                    documents,
                    vectorizer,
                    keyword_matrix,
                    agglom_labels,
                    k,
                    min_topic_size,
                    f"{engine_prefix}_agglomerative",
                    metric_matrix=embedding_matrix,
                    extra_params={
                        "embedding_source": embedding_source,
                        "embedding_model": embedding_model,
                        "feature_space": "embedding",
                        "topic_terms": "class_tfidf",
                    },
                )
            )
    return candidates


def _embedding_engine_prefix(embedding_source: str) -> str:
    return {
        "local_sentence_transformer": "local_embedding",
        "openai_embeddings": "openai_embedding",
        "gemini_embeddings": "gemini_embedding",
        "azure_openai_embeddings": "azure_openai_embedding",
        "openai_compatible_embeddings": "openai_compatible_embedding",
    }.get(embedding_source, "semantic_embedding")


def _build_bertopic_candidate(
    documents: list[TextDocument],
    vectorizer: TfidfVectorizer,
    keyword_matrix: Any,
    embedding_matrix: np.ndarray,
    topic_range: tuple[int, int],
    min_topic_size: int,
    seed: int,
    embedding_source: str,
    embedding_model: str,
    diagnostic_warnings: list[str] | None = None,
) -> CandidateSolution | None:
    if len(documents) < max(15, min_topic_size * 2) or len(documents) > LARGE_DATASET_THRESHOLD:
        return None
    try:
        from bertopic import BERTopic
        from hdbscan import HDBSCAN
        from umap import UMAP
    except ImportError as exc:
        if diagnostic_warnings is not None:
            diagnostic_warnings.append(f"BERTopic을 불러오지 못해 후보에서 제외했습니다: {exc}")
        return None

    n_neighbors = min(15, len(documents) - 1)
    n_components = min(5, len(documents) - 2, embedding_matrix.shape[1])
    if n_neighbors < 2 or n_components < 2:
        return None
    try:
        topic_model = BERTopic(
            language="multilingual",
            nr_topics=topic_range[1],
            embedding_model=None,
            umap_model=UMAP(
                n_neighbors=n_neighbors,
                n_components=n_components,
                min_dist=0.0,
                metric="cosine",
                random_state=seed,
            ),
            hdbscan_model=HDBSCAN(
                min_cluster_size=max(2, min_topic_size),
                # 짧은 대화 맥락은 밀도가 낮아 기본값이 과도하게 많은
                # 문서를 이상치로 버린다. 최소 크기 관문은 별도로 적용한다.
                min_samples=1,
                metric="euclidean",
                cluster_selection_method="eom",
                prediction_data=False,
            ),
            vectorizer_model=CountVectorizer(
                tokenizer=tokenize_keywords,
                token_pattern=None,
                ngram_range=(1, 2),
                min_df=1,
            ),
            calculate_probabilities=False,
            low_memory=True,
            verbose=False,
        )
        labels, _ = topic_model.fit_transform(
            [document.redacted_text for document in documents],
            embeddings=embedding_matrix,
        )
    except Exception as exc:
        if diagnostic_warnings is not None:
            diagnostic_warnings.append(
                f"BERTopic 후보 생성에 실패해 다른 모델만 비교했습니다: {type(exc).__name__}: {exc}"
            )
        return None

    label_array = np.asarray(labels, dtype=int)
    topic_count = _topic_count_from_labels(label_array)
    lower, upper = topic_range
    if topic_count < lower or topic_count > min(upper, len(documents)):
        if diagnostic_warnings is not None:
            diagnostic_warnings.append(
                f"BERTopic 자연 군집 수 {topic_count}개가 허용 범위 {lower}-{upper}개를 벗어나 후보에서 제외했습니다."
            )
        return None
    return _candidate_from_labels(
        documents,
        vectorizer,
        keyword_matrix,
        label_array,
        topic_count,
        min_topic_size,
        "bertopic",
        metric_matrix=embedding_matrix,
        extra_params={
            "embedding_source": embedding_source,
            "embedding_model": embedding_model,
            "feature_space": "bertopic_umap_hdbscan",
            "topic_terms": "class_tfidf",
        },
    )


def _lsa_embedding_matrix(matrix: Any, seed: int) -> np.ndarray:
    n_docs, n_features = matrix.shape
    n_components = min(32, n_docs - 1, n_features - 1)
    if n_components < 2:
        dense = matrix.toarray() if hasattr(matrix, "toarray") else np.asarray(matrix)
        return Normalizer(copy=False).fit_transform(dense)
    reduced = TruncatedSVD(n_components=n_components, random_state=seed).fit_transform(matrix)
    return Normalizer(copy=False).fit_transform(reduced)


def _result_quality_review_reasons(candidate: CandidateSolution) -> list[str]:
    reasons: list[str] = []
    semantic_quality = candidate.metrics.get("semantic_quality")
    minimum = MINIMUM_SEPARATION.get(str(candidate.params.get("evaluation_space")), DEFAULT_MINIMUM_SEPARATION)
    if semantic_quality is not None and semantic_quality < minimum:
        reasons.append(f"군집 분리도 {semantic_quality:.2f}가 {minimum:.2f} 미만")
    resampling = candidate.metrics.get("resampling_stability")
    if resampling is not None and resampling < 0.60:
        reasons.append(f"부분표본 일치도 {resampling:.2f}가 0.60 미만")
    bootstrap = candidate.metrics.get("bootstrap_gate_pass_rate")
    if bootstrap is not None and bootstrap < 0.80:
        reasons.append(f"Bootstrap 구조 관문 통과율 {bootstrap:.0%}가 80% 미만")
    return reasons


def _cluster(matrix: Any, k: int, seed: int, *, use_minibatch: bool | None = None) -> np.ndarray | None:
    n = matrix.shape[0]
    if k <= 1:
        return np.zeros(n, dtype=int)
    if n < k:
        return None
    large_dataset = n > LARGE_DATASET_THRESHOLD if use_minibatch is None else use_minibatch
    if large_dataset:
        model = MiniBatchKMeans(
            n_clusters=k,
            random_state=seed,
            n_init=3,
            batch_size=min(2048, n),
            max_iter=100,
        )
    else:
        model = KMeans(n_clusters=k, random_state=seed, n_init=10)
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always", ConvergenceWarning)
        labels = model.fit_predict(matrix)
    if any(issubclass(item.category, ConvergenceWarning) for item in caught):
        return None
    return labels if len(set(int(label) for label in labels)) == k else None


def _evaluate_candidates_in_common_space(candidates: list[CandidateSolution], documents: list[TextDocument],
                                         matrix: Any, space: str) -> None:
    for candidate in candidates:
        separation = _silhouette(matrix, _labels_from_assignments(candidate, documents))
        candidate.metrics["semantic_quality"] = separation
        small_ratio = sum(t.count < candidate.params.get("min_topic_size", 1) for t in candidate.topics) / max(1, len(candidate.topics))
        # 하위 호환 이름이다. 휴리스틱을 묶은 값이며, 표본이나 초기값을 바꿔 되풀이한 안정성이 아니다.
        candidate.metrics["stability"] = round(max(0.0, min(1.0,
            separation * 0.4 + candidate.metrics["coherence"] * 0.3
            + candidate.metrics["balance"] * 0.2 + 0.1 - small_ratio * 0.2)), 3)
        candidate.score = round(_composite_score(candidate.metrics, candidate.metrics["penalty"], SCORE_WEIGHTS), 3)
        candidate.params["evaluation_space"] = space
        candidate.params["metric_profile"] = METRIC_PROFILE
    if space == "tfidf":
        return
    # 낱말만 겹치고 뜻으로는 나뉘지 않는 묶음이 다른 지표의 합으로 권장안이 되지 않게 한다.
    best: dict[int, float] = defaultdict(float)
    passed = [candidate for candidate in candidates if candidate.params.get("quality_gate_passed") is True]
    for candidate in passed:
        best[candidate.topic_count] = max(best[candidate.topic_count], candidate.metrics["semantic_quality"])
    for candidate in passed:
        if candidate.metrics["semantic_quality"] < best[candidate.topic_count] / 2:
            reason = "문장의 뜻으로 잰 분리도가 토픽 수가 같은 다른 후보의 절반에 못 미칩니다."
            candidate.params["quality_gate_passed"] = False
            candidate.params["quality_gate_reasons"] = [*candidate.params.get("quality_gate_reasons", []), reason]
            candidate.warnings.append(f"구조 관문 보류: {reason}")


def _cluster_embeddings_kmeans(matrix: np.ndarray, k: int, seed: int,
                               *, use_minibatch: bool | None = None) -> np.ndarray | None:
    n = matrix.shape[0]
    if k <= 1:
        return np.zeros(n, dtype=int)
    if n < k:
        return None
    large_dataset = n > LARGE_DATASET_THRESHOLD if use_minibatch is None else use_minibatch
    if large_dataset:
        model = MiniBatchKMeans(
            n_clusters=k,
            random_state=seed,
            n_init=3,
            batch_size=min(2048, n),
            max_iter=100,
        )
    else:
        model = KMeans(n_clusters=k, random_state=seed, n_init=20)
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always", ConvergenceWarning)
        labels = model.fit_predict(matrix)
    if any(issubclass(item.category, ConvergenceWarning) for item in caught):
        return None
    return labels if len(set(int(label) for label in labels)) == k else None


def _cluster_agglomerative(matrix: Any, k: int) -> np.ndarray | None:
    n = matrix.shape[0]
    if k <= 1 or n < k:
        return None
    dense = matrix.toarray() if hasattr(matrix, "toarray") else np.asarray(matrix)
    try:
        model = AgglomerativeClustering(n_clusters=k, metric="cosine", linkage="average")
    except TypeError:
        model = AgglomerativeClustering(n_clusters=k, affinity="cosine", linkage="average")
    try:
        return model.fit_predict(dense)
    except ValueError:
        return None


def _cluster_dbscan_candidates(matrix: Any, min_topic_size: int) -> list[np.ndarray]:
    n_docs, n_features = matrix.shape
    if (
        n_docs > LARGE_DATASET_THRESHOLD
        or n_docs < max(4, min_topic_size * 2)
        or n_features < 2
    ):
        return []
    n_components = min(10, n_docs - 1, n_features - 1)
    if n_components < 2:
        reduced = matrix.toarray() if hasattr(matrix, "toarray") else np.asarray(matrix)
    else:
        reduced = TruncatedSVD(n_components=n_components, random_state=42).fit_transform(matrix)
    normalized = Normalizer(copy=False).fit_transform(reduced)
    candidates: list[np.ndarray] = []
    seen: set[tuple[int, ...]] = set()
    for eps in (0.35, 0.45, 0.55, 0.65, 0.75):
        labels = DBSCAN(eps=eps, min_samples=max(2, min_topic_size), metric="cosine").fit_predict(normalized)
        topic_count = _topic_count_from_labels(labels)
        if topic_count < 1:
            continue
        key = tuple(int(label) for label in labels)
        if key in seen:
            continue
        seen.add(key)
        candidates.append(labels)
    return candidates


def _cluster_embedding_dbscan_candidates(matrix: np.ndarray, min_topic_size: int) -> list[np.ndarray]:
    n_docs = matrix.shape[0]
    if n_docs > LARGE_DATASET_THRESHOLD or n_docs < max(4, min_topic_size * 2):
        return []
    candidates: list[np.ndarray] = []
    seen: set[tuple[int, ...]] = set()
    for eps in (0.15, 0.20, 0.25, 0.30, 0.35):
        labels = DBSCAN(eps=eps, min_samples=max(2, min_topic_size), metric="cosine").fit_predict(matrix)
        topic_count = _topic_count_from_labels(labels)
        if topic_count < 1:
            continue
        key = tuple(int(label) for label in labels)
        if key in seen:
            continue
        seen.add(key)
        candidates.append(labels)
    return candidates


def _fit_nmf(
    matrix: Any,
    k: int,
    seed: int,
    objective: str = "frobenius",
    *,
    use_minibatch: bool | None = None,
) -> tuple[np.ndarray, np.ndarray, np.ndarray] | None:
    n_docs, n_features = matrix.shape
    if k <= 1:
        weights = np.ones((n_docs, 1), dtype=float)
        components = np.asarray(matrix.mean(axis=0), dtype=float).reshape(1, -1)
        weights, components = _normalize_nmf_factors(weights, components)
        labels = np.zeros(n_docs, dtype=int)
        empty_rows = np.asarray(matrix.sum(axis=1)).ravel() <= 0
        labels[empty_rows] = -1
        weights[empty_rows] = 0.0
        return labels, weights, components
    if n_docs < k or n_features < k:
        return None
    init = "nndsvda" if min(n_docs, n_features) > k else "random"
    if objective == "frobenius":
        large_dataset = n_docs > LARGE_DATASET_THRESHOLD if use_minibatch is None else use_minibatch
        if large_dataset:
            model = MiniBatchNMF(n_components=k, init=init, random_state=seed, max_iter=100,
                                batch_size=min(1024, n_docs))
        else:
            model = NMF(n_components=k, init=init, random_state=seed, max_iter=600)
    elif objective == "kullback-leibler":
        model = NMF(
            n_components=k,
            init=init,
            random_state=seed,
            solver="mu",
            beta_loss="kullback-leibler",
            max_iter=1000,
            alpha_W=0.00005,
            alpha_H=0.00005,
            l1_ratio=0.5,
        )
    else:
        raise ValueError(f"Unsupported NMF objective: {objective}")
    try:
        with warnings.catch_warnings(record=True) as caught:
            warnings.simplefilter("always", ConvergenceWarning)
            weights = model.fit_transform(matrix)
    except ValueError:
        return None
    if any(issubclass(item.category, ConvergenceWarning) for item in caught):
        return None
    weights, components = _normalize_nmf_factors(weights, model.components_)
    labels = np.asarray(weights.argmax(axis=1), dtype=int)
    labels[np.asarray(weights.sum(axis=1)).ravel() <= 0] = -1
    if _topic_count_from_labels(labels) != k:
        return None
    return labels, weights, components


def _normalize_nmf_factors(weights: np.ndarray, components: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Express W as reconstructed term mass and H as topic term distributions.

    NMF admits W D and D^-1 H for any positive diagonal D. Comparing raw W
    columns therefore makes assignments depend on an arbitrary factor scale.
    Moving every component's L1 mass into W preserves W @ H and makes both
    hard labels and relative memberships invariant to that scale.
    """
    weights = np.asarray(weights, dtype=float)
    components = np.asarray(components, dtype=float)
    mass = components.sum(axis=1)
    normalized = np.divide(components, mass[:, None], out=np.zeros_like(components),
                           where=mass[:, None] > 0)
    return weights * mass[None, :], normalized


def _cluster_nmf(matrix: Any, k: int, seed: int) -> np.ndarray | None:
    solution = _fit_nmf(matrix, k, seed)
    return solution[0] if solution is not None else None


def _batch_lda(
    matrix: Any, k: int, seed: int, max_iter: int = 30, max_doc_iter: int = 100, tol: float = 1e-3
) -> tuple[np.ndarray, np.ndarray]:
    """scikit-learn의 batch LatentDirichletAllocation과 같은 식을 응답 전체에 한꺼번에 적용한다.

    응답을 하나씩 도는 부분이 분석 시간의 40%를 차지해 행렬 연산으로 바꿨다. 초기값, 사전분포(1/k),
    응답별 수렴 기준이 같아 결과도 같다(tests/test_hr_workflow.py에서 비교).
    """
    counts = matrix.tocsr().astype(float)
    n_docs, n_features = counts.shape
    if counts.nnz and counts.data.min() < 0:
        raise ValueError("LDA needs non-negative counts")
    prior = 1.0 / k
    epsilon = np.finfo(float).eps

    def expectation(parameters: np.ndarray) -> np.ndarray:
        return np.exp(psi(parameters) - psi(parameters.sum(axis=1, keepdims=True)))

    def divide_by_expected(subset: Any, owner: np.ndarray, exp_documents: np.ndarray, words: np.ndarray) -> np.ndarray:
        """단어 수를 현재 기대값으로 나눈 값. subset의 자리 순서 그대로다."""
        expected = np.empty(subset.nnz)
        for start in range(0, subset.nnz, 100_000):  # 긴 응답이 많아도 임시 배열이 커지지 않게 나눠 계산
            part = slice(start, start + 100_000)
            expected[part] = np.einsum("ij,ij->i", exp_documents[owner[part]], words[subset.indices[part]])
        expected += epsilon
        return subset.data / expected

    def owners(subset: Any) -> np.ndarray:
        return np.repeat(np.arange(subset.shape[0]), np.diff(subset.indptr))

    all_owners = owners(counts)
    all_ratio = counts.copy()

    def expect_documents(words: np.ndarray, documents: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
        exp_documents = expectation(documents)
        active = np.arange(n_docs)
        subset, owner = counts, all_owners
        ratio = subset.copy()  # 값 자리만 바꿔 가며 쓴다. 되풀이마다 희소행렬을 새로 만들면 그 비용이 계산만큼 든다.
        for _ in range(max_doc_iter):
            current = exp_documents[active]
            ratio.data = divide_by_expected(subset, owner, current, words)
            updated = current * (ratio @ words) + prior
            running = np.abs(updated - documents[active]).mean(axis=1) >= tol
            documents[active] = updated
            exp_documents[active] = expectation(updated)
            if not running.all():
                active = active[running]
                if not active.size:
                    break
                subset = subset[np.flatnonzero(running)]
                owner = owners(subset)
                ratio = subset.copy()
        return documents, exp_documents

    random_state = np.random.RandomState(seed)
    components = random_state.gamma(100.0, 0.01, (k, n_features))
    # 단어 x 토픽 배열로 두어야 희소행렬 곱이 빠르다.
    words = np.ascontiguousarray(expectation(components).T)
    for _ in range(max_iter):
        _, exp_documents = expect_documents(words, random_state.gamma(100.0, 0.01, (n_docs, k)))
        all_ratio.data = divide_by_expected(counts, all_owners, exp_documents, words)
        statistics = all_ratio.T @ exp_documents
        components = prior + (statistics * words).T
        words = np.ascontiguousarray(expectation(components).T)
    documents, _ = expect_documents(words, np.ones((n_docs, k)))
    return documents / documents.sum(axis=1, keepdims=True), components


def _fit_lda(matrix: Any, k: int, seed: int) -> tuple[np.ndarray, np.ndarray, np.ndarray] | None:
    n_docs, n_features = matrix.shape
    if k <= 1:
        weights = np.ones((n_docs, 1), dtype=float)
        components = np.asarray(matrix.mean(axis=0), dtype=float).reshape(1, -1)
        return np.zeros(n_docs, dtype=int), weights, components
    if n_docs < k or n_features < k:
        return None
    try:
        weights, components = _batch_lda(matrix, k, seed)
    except ValueError:
        return None
    labels = np.asarray(weights.argmax(axis=1), dtype=int)
    if len(set(labels)) != k:
        return None
    return labels, weights, components


def _cluster_lda(matrix: Any, k: int, seed: int) -> np.ndarray | None:
    solution = _fit_lda(matrix, k, seed)
    return solution[0] if solution is not None else None


def _candidate_from_labels(
    documents: list[TextDocument],
    vectorizer: TfidfVectorizer | CountVectorizer,
    matrix: Any,
    labels: np.ndarray,
    k: int,
    min_topic_size: int,
    source: str,
    metric_matrix: Any | None = None,
    document_topic_weights: np.ndarray | None = None,
    topic_components: np.ndarray | None = None,
    extra_params: dict[str, Any] | None = None,
) -> CandidateSolution:
    if document_topic_weights is not None and topic_components is not None:
        topics, assignments = _topics_from_components(
            documents,
            vectorizer,
            labels,
            document_topic_weights,
            topic_components,
        )
    else:
        topics, assignments = _topics_from_labels(documents, vectorizer, matrix, labels)
        _attach_cluster_memberships(assignments, labels, metric_matrix if metric_matrix is not None else matrix)
    for assignment in assignments:
        if assignment.score_method == "normalized_topic_weight":
            assignment.score_method = "lda_posterior" if source == "lda" else "normalized_nmf_weight"
    actual_topic_count = _topic_count_from_labels(labels)
    metrics = _metrics(vectorizer, matrix, labels, topics)
    penalty = _penalty(labels, topics, min_topic_size)
    warnings = []
    if any(topic.count < min_topic_size for topic in topics):
        warnings.append("최소 토픽 크기보다 작은 토픽이 포함되어 있습니다.")
    if metrics["diversity"] < 0.45:
        warnings.append("유사 키워드가 중복되는 토픽이 있습니다.")
    if actual_topic_count != k:
        warnings.append(f"요청한 {k}개 중 실제로 구분된 토픽은 {actual_topic_count}개입니다.")
    quality_gate_reasons = _quality_gate_reasons(labels, topics, min_topic_size)
    input_diagnostics: dict[str, Any] = {}
    if source == "lda":
        input_diagnostics = _lda_input_diagnostics(matrix, vectorizer)
        if not input_diagnostics["input_evidence_sufficient"]:
            quality_gate_reasons.append(
                "LDA 입력의 절반 이상이 서로 다른 유효 단어 3개 미만인 짧은 응답입니다."
            )
    if quality_gate_reasons:
        warnings.extend(f"구조 관문 보류: {reason}" for reason in quality_gate_reasons)
    return CandidateSolution(
        candidate_id=new_id("candidate"),
        topic_count=actual_topic_count,
        params={
            "engine": source,
            "min_topic_size": min_topic_size,
            "tokenizer": tokenizer_source(),
            "metric_profile": METRIC_PROFILE,
            "coherence_method": "jeffreys_smoothed_conditional_cooccurrence",
            "assignment_score_note": "모델 소속도이며 분류 정확도나 보정된 신뢰확률이 아닙니다.",
            **({"nmf_weight_normalization": "reconstructed_term_mass_l1"}
               if source.startswith("nmf") else {}),
            "requested_topic_count": k,
            "quality_gate_passed": not quality_gate_reasons,
            "quality_gate_reasons": quality_gate_reasons,
            **input_diagnostics,
            **(extra_params or {}),
        },
        metrics={**metrics, "penalty": round(penalty, 3)},
        score=0.0,  # 분리도와 함께 _evaluate_candidates_in_common_space에서 정한다.
        warnings=warnings,
        topics=topics,
        assignments=assignments,
    )


def _topics_from_labels(
    documents: list[TextDocument],
    vectorizer: TfidfVectorizer | CountVectorizer,
    matrix: Any,
    labels: np.ndarray,
) -> tuple[list[Topic], list[TopicAssignment]]:
    feature_names = np.array(vectorizer.get_feature_names_out())
    label_to_indices: dict[int, list[int]] = defaultdict(list)
    for idx, label in enumerate(labels):
        if int(label) == -1:
            continue
        label_to_indices[int(label)].append(idx)
    class_term_scores = _class_tfidf_scores(documents, labels, vectorizer, matrix=matrix)
    topics: list[Topic] = []
    topic_ids: dict[int, str] = {}
    for order, (label, indices) in enumerate(sorted(label_to_indices.items()), start=1):
        topic_id = f"T{order:02d}"
        topic_ids[label] = topic_id
        sub_matrix = matrix[indices]
        mean_vector = np.asarray(sub_matrix.mean(axis=0)).ravel()
        keywords = _select_distinct_keywords(feature_names, class_term_scores.get(label, mean_vector))
        reps = _representative_responses([documents[i] for i in indices], sub_matrix, mean_vector)
        topic_label = label_topic(keywords, reps)
        topics.append(
            Topic(
                topic_id=topic_id,
                label=topic_label.label,
                summary=topic_label.summary,
                count=len(indices),
                share=round(len(indices) / max(1, len(documents)), 4),
                keywords=keywords,
                representative_responses=reps,
                **topic_sentiment_fields([documents[i] for i in indices]),
            )
        )
    assignments = [
        TopicAssignment(
            document_id=doc.id,
            topic_id=topic_ids.get(int(labels[idx]), "OUTLIER"),
            probability=0.0 if int(labels[idx]) == -1 else 1.0,
            is_outlier=int(labels[idx]) == -1,
            assignment_source="model",
        )
        for idx, doc in enumerate(documents)
    ]
    return topics, assignments


def _excluded_assignment(document: TextDocument) -> TopicAssignment:
    return TopicAssignment(document.id, "OUTLIER", 0.0, True, "no_topic_terms",
                           score_method="not_assigned", needs_review=True)


def _restore_document_frequencies(candidate: CandidateSolution, fitted: list[TextDocument],
                                  documents: list[TextDocument]) -> None:
    by_id = {assignment.document_id: assignment for assignment in candidate.assignments}
    by_text = {doc.redacted_text: by_id[doc.id] for doc in fitted}
    candidate.assignments = [replace(by_text[doc.redacted_text], document_id=doc.id,
                                    membership_scores=dict(by_text[doc.redacted_text].membership_scores))
                             for doc in documents]
    topic_documents: dict[str, list[TextDocument]] = defaultdict(list)
    for doc, assignment in zip(documents, candidate.assignments):
        topic_documents[assignment.topic_id].append(doc)
    for topic in candidate.topics:
        members = topic_documents[topic.topic_id]
        topic.count = len(members)
        topic.share = round(len(members) / max(1, len(documents)), 4)
        for name, value in topic_sentiment_fields(members).items():
            setattr(topic, name, value)
    candidate.params["model_fit_document_count"] = len(fitted)
    candidate.params["reported_document_count"] = len(documents)
    candidate.params["metric_unit"] = "unique_response_text"
    candidate.params["bootstrap_unit"] = "unique_response_text"


def _attach_cluster_memberships(assignments: list[TopicAssignment], labels: np.ndarray, matrix: Any) -> None:
    """Relative centroid similarity, explicitly not a calibrated probability."""
    active = sorted({int(label) for label in labels if int(label) >= 0})
    if not active:
        return
    centroids = np.vstack([np.asarray(matrix[labels == label].mean(axis=0)).ravel() for label in active])
    similarities = np.maximum(0.0, cosine_similarity(matrix, centroids))
    totals = similarities.sum(axis=1, keepdims=True)
    memberships = np.divide(similarities, totals, out=np.zeros_like(similarities), where=totals > 0)
    ids = {label: f"T{order:02d}" for order, label in enumerate(active, 1)}
    for index, assignment in enumerate(assignments):
        assignment.score_method = "relative_centroid_similarity"
        assignment.membership_scores = {ids[label]: round(float(memberships[index, column]), 6)
                                        for column, label in enumerate(active)}
        assignment.probability = 0.0 if assignment.is_outlier else assignment.membership_scores.get(assignment.topic_id, 0.0)
        ordered = sorted(assignment.membership_scores.values(), reverse=True)
        margin = ordered[0] - ordered[1] if len(ordered) > 1 else ordered[0]
        assignment.needs_review = assignment.is_outlier or assignment.probability < 0.55 or margin < 0.15


def _topics_from_components(
    documents: list[TextDocument],
    vectorizer: TfidfVectorizer | CountVectorizer,
    labels: np.ndarray,
    document_topic_weights: np.ndarray,
    topic_components: np.ndarray,
) -> tuple[list[Topic], list[TopicAssignment]]:
    """Build latent-model topics from their own term and document weights."""

    feature_names = np.asarray(vectorizer.get_feature_names_out())
    active_labels = sorted({int(label) for label in labels if int(label) != -1})
    topic_ids = {label: f"T{order:02d}" for order, label in enumerate(active_labels, start=1)}
    topics: list[Topic] = []
    for label in active_labels:
        indices = np.flatnonzero(labels == label)
        component = np.asarray(topic_components[label], dtype=float).ravel()
        keywords = _select_distinct_keywords(feature_names, component)
        ranked = sorted(indices.tolist(), key=lambda index: float(document_topic_weights[index, label]), reverse=True)
        reps: list[str] = []
        for index in ranked:
            text = documents[index].redacted_text
            if text not in reps:
                reps.append(text)
            if len(reps) == 3:
                break
        topic_label = label_topic(keywords, reps)
        topics.append(
            Topic(
                topic_id=topic_ids[label],
                label=topic_label.label,
                summary=topic_label.summary,
                count=len(indices),
                share=round(len(indices) / max(1, len(documents)), 4),
                keywords=keywords,
                representative_responses=reps,
                **topic_sentiment_fields([documents[index] for index in indices]),
            )
        )
    assignments: list[TopicAssignment] = []
    for index, document in enumerate(documents):
        label = int(labels[index])
        probability = 0.0
        shares: list[float] = []
        if label != -1:
            row = np.asarray(document_topic_weights[index], dtype=float)
            total = row.sum()
            if total > 0:
                shares = (row / total).tolist()
                probability = shares[label]
        assignments.append(
            TopicAssignment(
                document_id=document.id,
                topic_id=topic_ids.get(label, "OUTLIER"),
                probability=round(max(0.0, min(1.0, probability)), 4),
                is_outlier=label == -1,
                assignment_source="model",
                membership_scores={topic_ids[label_id]: round(shares[label_id], 6)
                                   for label_id in active_labels} if shares else {},
                score_method="normalized_topic_weight",
                needs_review=label == -1 or probability < 0.55,
            )
        )
    return topics, assignments


def _document_term_counts(documents: list[TextDocument], vectorizer: Any) -> Any:
    """응답별 단어 수. 후보마다 형태소 분석을 되풀이하지 않도록 같은 응답 목록에는 한 번만 센다."""
    cached = getattr(vectorizer, "_survey_term_counts", None)
    if cached is not None and cached[0] is documents and cached[1].shape[0] == len(documents):
        return cached[1]
    counter = CountVectorizer(
        tokenizer=vectorizer.tokenizer, token_pattern=vectorizer.token_pattern,
        ngram_range=vectorizer.ngram_range, vocabulary=vectorizer.vocabulary_,
        lowercase=vectorizer.lowercase, preprocessor=vectorizer.preprocessor,
        stop_words=vectorizer.stop_words, analyzer=vectorizer.analyzer,
    )
    counts = counter.transform([document.redacted_text for document in documents]).tocsr()
    vectorizer._survey_term_counts = (documents, counts)
    return counts


def _class_tfidf_scores(
    documents: list[TextDocument],
    labels: np.ndarray,
    vectorizer: TfidfVectorizer | CountVectorizer,
    matrix: Any | None = None,
) -> dict[int, np.ndarray]:
    """Score terms after treating each model cluster as one class document.

    Counts are collected per original response so that word bigrams never cross
    response boundaries. This is a topic-representation step; it does not alter
    the fitted assignments or their evaluation metrics.
    """

    vocabulary = vectorizer.vocabulary_
    active_labels = sorted({int(label) for label in labels if int(label) != -1})
    if not active_labels or not vocabulary:
        return {}
    row_by_label = {label: row for row, label in enumerate(active_labels)}
    counts = np.zeros((len(active_labels), len(vocabulary)), dtype=float)
    if (matrix is not None and not isinstance(vectorizer, TfidfVectorizer)
            and matrix.shape == (len(documents), len(vocabulary))):
        for label, row in row_by_label.items():
            indices = np.flatnonzero(labels == label)
            counts[row] = np.asarray(matrix[indices].sum(axis=0), dtype=float).ravel()
    else:
        term_counts = _document_term_counts(documents, vectorizer)
        for label, row in row_by_label.items():
            indices = np.flatnonzero(np.asarray(labels) == label)
            counts[row] = np.asarray(term_counts[indices].sum(axis=0), dtype=float).ravel()
    class_lengths = counts.sum(axis=1)
    total_terms = float(class_lengths.sum())
    if total_terms <= 0:
        return {}
    class_tf = np.divide(
        counts,
        class_lengths[:, np.newaxis],
        out=np.zeros_like(counts),
        where=class_lengths[:, np.newaxis] > 0,
    )
    average_class_length = total_terms / len(active_labels)
    global_term_counts = counts.sum(axis=0)
    inverse_class_frequency = np.log1p(
        np.divide(
            average_class_length,
            global_term_counts,
            out=np.zeros_like(global_term_counts),
            where=global_term_counts > 0,
        )
    )
    scores = class_tf * inverse_class_frequency
    return {label: scores[row] for label, row in row_by_label.items()}


def _select_distinct_keywords(
    feature_names: np.ndarray,
    scores: np.ndarray,
    limit: int = 6,
    pool_size: int = 30,
) -> list[str]:
    """Select high-scoring terms while suppressing word n-gram containment."""

    values = np.asarray(scores, dtype=float).ravel()
    if values.size == 0:
        return []
    ranked = np.argsort(-values, kind="stable")[: max(limit, pool_size)]
    selected: list[str] = []
    for index in ranked:
        if values[index] <= 0:
            continue
        candidate = str(feature_names[index]).strip()
        if not candidate or _is_redundant_keyword(candidate, selected):
            continue
        selected.append(candidate)
        if len(selected) == limit:
            break
    return selected


def _is_redundant_keyword(candidate: str, selected: list[str]) -> bool:
    candidate_tokens = tuple(candidate.split())
    candidate_set = set(candidate_tokens)
    for existing in selected:
        if candidate == existing:
            return True
        existing_tokens = tuple(existing.split())
        if len(candidate_tokens) == 1 and len(existing_tokens) == 1:
            continue
        existing_set = set(existing_tokens)
        if candidate_set <= existing_set or existing_set <= candidate_set:
            return True
    return False


def _representative_responses(
    documents: list[TextDocument], sub_matrix: Any, mean_vector: np.ndarray
) -> list[str]:
    if sub_matrix.shape[0] == 0 or sub_matrix.shape[1] == 0:
        return []
    mean_norm = max(np.linalg.norm(mean_vector), 1e-9)
    if hasattr(sub_matrix, "multiply"):
        row_norms = np.sqrt(np.asarray(sub_matrix.multiply(sub_matrix).sum(axis=1)).ravel())
        dot_products = np.asarray(sub_matrix @ mean_vector).ravel()
    else:
        dense = np.asarray(sub_matrix)
        row_norms = np.linalg.norm(dense, axis=1)
        dot_products = np.asarray(dense @ mean_vector).ravel()
    norms = row_norms * mean_norm
    similarities = np.divide(
        dot_products,
        norms,
        out=np.zeros(sub_matrix.shape[0], dtype=float),
        where=norms != 0,
    )
    order = similarities.argsort()[::-1]
    reps: list[str] = []
    for idx in order[:3]:
        text = documents[int(idx)].redacted_text
        if text not in reps:
            reps.append(text)
    return reps


def _metrics(
    vectorizer: TfidfVectorizer | CountVectorizer,
    matrix: Any,
    labels: np.ndarray,
    topics: list[Topic],
) -> dict[str, float]:
    """낱말로 재는 지표. 분리도(semantic_quality)와 stability는 후보를 모은 뒤 같은 공간에서 채운다."""
    coverage = sum(int(label) != -1 for label in labels) / max(1, len(labels))
    diversity = _topic_diversity(topics)
    coherence = _coherence(vectorizer, matrix, topics)
    representation_completeness = sum(
        min(1.0, (min(len(topic.keywords), 5) / 5.0) * 0.6 + (min(len(topic.representative_responses), 3) / 3.0) * 0.4)
        for topic in topics
    ) / max(1, len(topics))
    keyword_support = _keyword_document_support(vectorizer, matrix, labels, topics)
    labelability = 0.5 * representation_completeness + 0.5 * keyword_support
    balance = _balance([topic.count for topic in topics])
    return {
        "stability": 0.0,
        "coherence": round(coherence, 3),
        "semantic_quality": 0.0,
        "coverage": round(coverage, 3),
        "diversity": round(diversity, 3),
        "labelability": round(labelability, 3),
        "balance": round(balance, 3),
        "keyword_document_support": round(keyword_support, 3),
    }


def _keyword_document_support(vectorizer: Any, matrix: Any, labels: np.ndarray, topics: list[Topic]) -> float:
    """Fraction of members actually explained by a topic's top keyword set."""
    vocabulary = getattr(vectorizer, "vocabulary_", {})
    active = sorted({int(label) for label in labels if int(label) >= 0})
    support: list[float] = []
    for label, topic in zip(active, topics):
        columns = [vocabulary[word] for word in topic.keywords[:5] if word in vocabulary]
        if not columns:
            support.append(0.0)
            continue
        sub = matrix[np.flatnonzero(labels == label)][:, columns]
        hits = np.asarray((sub > 0).sum(axis=1)).ravel()
        support.append(float(np.mean(hits >= min(2, len(columns)))))
    return float(np.mean(support)) if support else 0.0


def _silhouette(matrix: Any, labels: np.ndarray) -> float:
    labels = np.asarray(labels)
    included = labels != -1
    filtered_labels = labels[included]
    unique_labels = set(int(label) for label in filtered_labels)
    if len(unique_labels) <= 1 or filtered_labels.shape[0] <= len(unique_labels):
        return 0.0
    filtered_matrix = matrix[included]
    try:
        sample_size = min(SILHOUETTE_SAMPLE_SIZE, filtered_labels.shape[0])
        raw = silhouette_score(
            filtered_matrix,
            filtered_labels,
            metric="cosine",
            sample_size=sample_size if sample_size < filtered_labels.shape[0] else None,
            random_state=42,
        )
    except Exception:
        return 0.0
    return round(max(0.0, min(1.0, raw)), 3)


def _topic_diversity(topics: list[Topic]) -> float:
    keywords = [keyword for topic in topics for keyword in topic.keywords[:5]]
    if not keywords:
        return 0.0
    return len(set(keywords)) / len(keywords)


def _coherence(
    vectorizer: TfidfVectorizer | CountVectorizer,
    matrix: Any,
    topics: list[Topic],
) -> float:
    """Return a bounded document conditional co-occurrence heuristic.

    Uses the Jeffreys Beta(1/2, 1/2) posterior mean
    ``(co_count + 0.5) / (reference_count + 1)`` before log aggregation. The
    UMass-style +1 smoothing used until v0.2.1 gave 1.0 to two words that appear
    once each and never together, which favoured splitting answers into many
    small topics. The value is not a probability that a topic is interpretable.
    """

    if not topics or matrix.shape[0] == 0:
        return 0.0
    vocabulary = getattr(vectorizer, "vocabulary_", {})
    scores: list[float] = []
    for topic in topics:
        indices = [vocabulary[word] for word in topic.keywords[:5] if word in vocabulary]
        pair_scores: list[float] = []
        if len(indices) < 2:
            continue
        present = matrix[:, indices]
        present = (present.toarray() if hasattr(present, "toarray") else np.asarray(present)) > 0
        co_counts = present.T.astype(float) @ present.astype(float)
        for later in range(1, len(indices)):
            for earlier in range(later):
                co_documents = float(co_counts[later, earlier])
                reference_documents = float(co_counts[earlier, earlier])
                pair_scores.append(math.log((co_documents + 0.5) / (reference_documents + 1.0)))
        if pair_scores:
            scores.append(math.exp(sum(pair_scores) / len(pair_scores)))
    return sum(scores) / len(scores) if scores else 0.0


def _balance(counts: list[int]) -> float:
    if not counts:
        return 0.0
    total = sum(counts)
    shares = [count / total for count in counts]
    max_share = max(shares)
    if len(counts) == 1:
        return 0.75
    entropy = -sum(share * math.log(share + 1e-9) for share in shares) / math.log(len(counts))
    dominance_penalty = max(0.0, max_share - 0.65)
    return max(0.0, min(1.0, entropy - dominance_penalty))


def _quality_gate_reasons(
    labels: np.ndarray,
    topics: list[Topic],
    min_topic_size: int,
) -> list[str]:
    """Return hard structural failures before heuristic candidate ranking."""

    if not topics:
        return ["유효 토픽이 생성되지 않았습니다."]
    reasons: list[str] = []
    small_count = sum(topic.count < min_topic_size for topic in topics)
    if small_count:
        reasons.append(f"최소 크기 {min_topic_size}건 미만 토픽이 {small_count}개입니다.")
    coverage = sum(int(label) != -1 for label in labels) / max(1, len(labels))
    if coverage < 0.70:
        reasons.append(f"분석 포함률이 {coverage:.0%}로 구조 관문 70%보다 낮습니다.")
    return reasons


def _lda_input_diagnostics(matrix: Any, vectorizer: Any | None = None) -> dict[str, Any]:
    # A two-word response has three (1, 2)-gram features. The bigram is not
    # additional word evidence and must not satisfy the three-word minimum.
    word_matrix = matrix
    unit = "input_feature"
    if vectorizer is not None:
        feature_names = vectorizer.get_feature_names_out()
        unigram_columns = [index for index, term in enumerate(feature_names) if " " not in str(term)]
        word_matrix = matrix[:, unigram_columns]
        unit = "unigram"
    distinct_terms = np.asarray((word_matrix > 0).sum(axis=1)).ravel()
    if distinct_terms.size == 0:
        return {
            "input_median_distinct_terms": 0.0,
            "input_short_response_share": 1.0,
            "input_evidence_sufficient": False,
            "input_term_count_unit": unit,
        }
    median_terms = float(np.median(distinct_terms))
    short_share = float(np.mean(distinct_terms < 3))
    return {
        "input_median_distinct_terms": round(median_terms, 3),
        "input_short_response_share": round(short_share, 3),
        "input_evidence_sufficient": short_share < 0.50,
        "input_term_count_unit": unit,
    }


def _penalty(labels: np.ndarray, topics: list[Topic], min_topic_size: int) -> float:
    counts = Counter(label for label in labels if int(label) != -1)
    if not counts:
        return 0.35
    small = sum(count < min_topic_size for count in counts.values()) / max(1, len(counts))
    largest = max(counts.values()) / max(1, len(labels))
    over_fragmentation = max(0.0, len(counts) / max(1, len(labels)) - 0.35)
    dominance = max(0.0, largest - 0.75)
    noise = sum(int(label) == -1 for label in labels) / max(1, len(labels))
    duplicate = max(0.0, 0.55 - _topic_diversity(topics))
    return min(0.35, small * 0.12 + over_fragmentation * 0.20 + dominance * 0.15 + noise * 0.18 + duplicate * 0.10)


def _topic_count_from_labels(labels: np.ndarray) -> int:
    return len({int(label) for label in labels if int(label) != -1})


def _composite_score(
    metrics: dict[str, float],
    penalty: float,
    weights: dict[str, float],
) -> float:
    weighted = sum(
        float(weights.get(metric, 0.0)) * float(metrics.get(metric, 0.0))
        for metric in SCORE_WEIGHTS
    )
    return max(0.0, min(1.0, weighted - float(penalty)))


def _attach_weight_sensitivity(
    candidates: list[CandidateSolution],
    seed: int,
    scenarios: int = WEIGHT_SENSITIVITY_SCENARIOS,
    multiplier_range: tuple[float, float] = WEIGHT_MULTIPLIER_RANGE,
) -> None:
    """Attach an SMAA-inspired weight-sensitivity diagnostic.

    The diagnostic does not learn or claim objective weights. It perturbs each
    documented base weight inside a declared range, normalizes the weight
    vector, and reports how often each structurally eligible candidate would be
    selected under the existing near-best/parsimony rule.
    """

    if not candidates:
        return
    passed = [
        candidate
        for candidate in candidates
        if candidate.params.get("quality_gate_passed") is True
    ]
    pool = passed or candidates
    scenarios = max(1, int(scenarios))
    low, high = multiplier_range
    if low <= 0 or high < low:
        raise ValueError("weight multiplier range must be positive and ordered")

    metric_names = list(SCORE_WEIGHTS)
    base = np.asarray([SCORE_WEIGHTS[name] for name in metric_names], dtype=float)
    rng = np.random.default_rng(seed + 7919)
    multipliers = rng.uniform(low, high, size=(scenarios, len(metric_names)))
    sampled_weights = multipliers * base
    sampled_weights /= sampled_weights.sum(axis=1, keepdims=True)
    values = np.asarray(
        [[float(candidate.metrics.get(name, 0.0)) for name in metric_names] for candidate in pool],
        dtype=float,
    )
    penalties = np.asarray(
        [float(candidate.metrics.get("penalty", 0.0)) for candidate in pool],
        dtype=float,
    )
    scenario_scores = np.clip(values @ sampled_weights.T - penalties[:, None], 0.0, 1.0)
    wins = np.zeros(len(pool), dtype=int)
    topic_counts = np.asarray([candidate.topic_count for candidate in pool])
    space = _rule_space(pool)
    for scenario_index in range(scenarios):
        scores = scenario_scores[:, scenario_index]
        wins[_near_best_position(scores, topic_counts, space)] += 1

    pool_indices = {id(candidate): index for index, candidate in enumerate(pool)}
    for candidate in candidates:
        candidate.params["base_score_weights"] = dict(SCORE_WEIGHTS)
        candidate.params["weight_sensitivity_profile"] = "bounded_monte_carlo_v2"
        candidate.params["near_tie_threshold"] = f"{NEAR_BEST_SHARE[space]:.0%} {'median' if space == 'semantic' else 'fewest'}"
        candidate.params["weight_sensitivity_scenarios"] = scenarios
        candidate.params["weight_multiplier_range"] = [float(low), float(high)]
        pool_index = pool_indices.get(id(candidate))
        if pool_index is None:
            candidate.params["weight_sensitivity_status"] = "excluded_by_quality_gate"
            candidate.metrics["weight_acceptability"] = 0.0
            continue
        candidate.params["weight_sensitivity_status"] = "evaluated"
        acceptability = float(wins[pool_index] / scenarios)
        candidate.metrics["weight_acceptability"] = round(acceptability, 3)
        candidate.metrics["weight_acceptability_mcse"] = round(
            math.sqrt(acceptability * (1.0 - acceptability) / scenarios), 4
        )
        candidate.metrics["weight_score_p10"] = round(
            float(np.quantile(scenario_scores[pool_index], 0.10)), 3
        )
        candidate.metrics["weight_score_p90"] = round(
            float(np.quantile(scenario_scores[pool_index], 0.90)), 3
        )


def _rule_space(candidates: list[CandidateSolution]) -> str:
    spaces = {candidate.params.get("evaluation_space", "tfidf") for candidate in candidates}
    return "tfidf" if spaces == {"tfidf"} else "semantic"


def _near_best_position(scores: np.ndarray, topic_counts: np.ndarray, space: str) -> int:
    """점수가 비슷한 후보들에서 토픽 수를 정하고, 그 수에서 점수가 가장 높은 후보의 자리를 준다.

    낱말로만 묶을 때는 가장 적은 수를 고른다. 의미 모델을 쓰면 토픽을 잘게 나눌수록 점수가 조금씩 올라 최고점은 너무 많고,
    가장 적은 수는 두세 개로 뭉치기 쉬워 중간 값(짝수면 적은 쪽)을 고른다.
    """
    best = float(scores.max())
    near = scores >= best - max(0.005, best * NEAR_BEST_SHARE[space])
    counts = np.unique(topic_counts[near])
    count = counts[(len(counts) - 1) // 2 if space == "semantic" else 0]
    return int(np.argmax(np.where(near & (topic_counts == count), scores, -np.inf)))


def _select_recommended(candidates: list[CandidateSolution]) -> CandidateSolution:
    passed = [candidate for candidate in candidates if candidate.params.get("quality_gate_passed") is True]
    pool = passed or candidates
    best_score = max(candidate.score for candidate in pool)
    threshold = max(0.01, best_score * NEAR_BEST_SHARE[_rule_space(pool)])
    near_best = [candidate for candidate in pool if best_score - candidate.score <= threshold + 1e-12]
    near_best.sort(
        key=lambda candidate: (
            -candidate.metrics.get("weight_acceptability", 0.0),
            candidate.topic_count,
            -candidate.score,
        )
    )
    return near_best[0]


def _prefer_bertopic_candidate(
    candidates: list[CandidateSolution], current: CandidateSolution
) -> tuple[CandidateSolution, str | None]:
    """Prefer valid BERTopic chat clusters when their separation is materially clearer."""

    eligible = [
        candidate
        for candidate in candidates
        if candidate.params.get("engine") == "bertopic"
        and candidate.params.get("quality_gate_passed") is True
        and candidate.metrics.get("coverage", 0.0) >= 0.70
    ]
    if not eligible:
        return current, None
    bertopic = max(
        eligible,
        key=lambda candidate: (candidate.metrics.get("semantic_quality", 0.0), candidate.score),
    )
    current_separation = current.metrics.get("semantic_quality", 0.0)
    bertopic_separation = bertopic.metrics.get("semantic_quality", 0.0)
    if bertopic_separation < 0.05 or bertopic_separation - current_separation < 0.05:
        return current, None
    return (
        bertopic,
        "카카오 대화 특화 규칙에 따라 구조 관문을 통과하고 군집 분리도가 "
        f"{current_separation:.2f}에서 {bertopic_separation:.2f}로 개선된 BERTopic 후보를 우선했습니다.",
    )


def release_unused_assignments(recommendation: Recommendation) -> None:
    """대안으로 고를 수 없는 후보의 응답 배정을 비운다. 점수와 토픽은 후보 비교표에 그대로 남는다.

    후보가 100개를 넘으면 배정이 저장 크기의 97%를 차지해, 응답 1,000건 분석 하나가 50MB가 넘는다.
    담당자가 고를 수 있는 것은 토픽 수마다 가장 나은 하나씩이다(_select_alternative).
    """
    keep = {id(item) for item in (recommendation.recommended, recommendation.wider, recommendation.detailed) if item}
    best: dict[tuple[int, bool], CandidateSolution] = {}
    for candidate in recommendation.candidates:
        key = (candidate.topic_count, candidate.params.get("quality_gate_passed") is True)
        if key not in best or candidate.score > best[key].score:
            best[key] = candidate
    keep.update(id(candidate) for (count, passed), candidate in best.items() if passed or (count, True) not in best)
    for candidate in recommendation.candidates:
        if id(candidate) not in keep:
            candidate.assignments = []


def _select_alternative(
    candidates: list[CandidateSolution], recommended_k: int, direction: int
) -> CandidateSolution | None:
    candidates = [candidate for candidate in candidates if candidate.assignments] or candidates
    if direction < 0:
        pool = [candidate for candidate in candidates if candidate.topic_count < recommended_k]
        pool.sort(key=lambda candidate: (-candidate.topic_count, -candidate.score))
    else:
        pool = [candidate for candidate in candidates if candidate.topic_count > recommended_k]
        pool.sort(key=lambda candidate: (candidate.topic_count, -candidate.score))
    passed = [candidate for candidate in pool if candidate.params.get("quality_gate_passed") is True]
    return (passed or pool)[0] if pool else None


def _attach_resampling_diagnostic(
    candidate: CandidateSolution,
    documents: list[TextDocument],
    tfidf_matrix: Any,
    count_matrix: Any,
    embedding_matrix: np.ndarray | None,
    seed: int,
    repeats: int = 5,
    fraction: float = 0.80,
) -> str | None:
    """Attach a post-selection subsample agreement diagnostic.

    This is deliberately not part of the product heuristic score. It measures
    how often the selected partition is recovered on deterministic stratified
    partial samples and must not be described as proof of statistical
    stability.
    """

    candidate.params["resampling_fraction"] = fraction
    candidate.params["resampling_repeats"] = repeats
    engine = str(candidate.params.get("engine", ""))
    if candidate.topic_count <= 1:
        candidate.params["resampling_status"] = "not_informative_single_topic"
        return None
    if "dbscan" in engine or engine == "bertopic":
        candidate.params["resampling_status"] = "unsupported_for_density_candidate"
        return "선정 후보가 밀도 기반 군집이어서 부분표본 일치도를 계산하지 않았습니다."

    reference = _labels_from_assignments(candidate, documents)
    scores: list[float] = []
    for repeat in range(repeats):
        indices = _stratified_subsample_indices(reference, fraction, seed + 1009 * (repeat + 1))
        if len(indices) <= candidate.topic_count:
            continue
        fitted = _refit_candidate_labels(
            engine,
            tfidf_matrix[indices],
            count_matrix[indices],
            embedding_matrix[indices] if embedding_matrix is not None else None,
            candidate.topic_count,
            seed + repeat + 1,
            use_minibatch=tfidf_matrix.shape[0] > LARGE_DATASET_THRESHOLD,
        )
        if fitted is None or len(fitted) != len(indices):
            continue
        score = adjusted_rand_score(reference[indices], fitted)
        scores.append(max(0.0, min(1.0, float(score))))

    candidate.params["resampling_successful_repeats"] = len(scores)
    if len(scores) < 2:
        candidate.params["resampling_status"] = "insufficient_successful_repeats"
        return "부분표본 반복 적합이 충분히 성공하지 않아 토픽 구성을 추가로 검토해야 합니다."

    stability = round(sum(scores) / len(scores), 3)
    candidate.metrics["resampling_stability"] = stability
    candidate.metrics["resampling_stability_p10"] = round(float(np.quantile(scores, 0.10)), 3)
    candidate.metrics["resampling_stability_p90"] = round(float(np.quantile(scores, 0.90)), 3)
    candidate.params["resampling_scores"] = [round(score, 3) for score in scores]
    candidate.params["resampling_status"] = "evaluated"
    if stability < 0.60:
        candidate.warnings.append("부분표본 일치도가 0.60 미만입니다.")
        return f"부분표본 일치도가 {stability:.2f}로 낮아 토픽 수와 대표 응답을 재검토해야 합니다."
    return None


def _attach_assignment_bootstrap(
    candidate: CandidateSolution,
    documents: list[TextDocument],
    seed: int,
    repeats: int = ASSIGNMENT_BOOTSTRAP_REPEATS,
) -> str | None:
    """Estimate assignment-conditional structural uncertainty by bootstrap.

    Documents are sampled with replacement while their selected assignments
    stay fixed. This measures uncertainty in observed topic shares and quality
    gate support conditional on this fitted solution. It does not refit the
    model and is not a confidence interval for topic correctness.
    """

    repeats = max(1, int(repeats))
    candidate.params["bootstrap_repeats"] = repeats
    candidate.params["bootstrap_profile"] = "assignment_conditional_percentile_v1"
    if not documents or candidate.topic_count <= 0:
        candidate.params["bootstrap_status"] = "not_informative"
        return None

    labels = _labels_from_assignments(candidate, documents)
    topic_labels = sorted(int(value) for value in set(labels) if int(value) != -1)
    if not topic_labels:
        candidate.params["bootstrap_status"] = "not_informative"
        return None

    min_topic_size = int(candidate.params.get("min_topic_size", 1))
    rng = np.random.default_rng(seed + 15401)
    coverage_values: list[float] = []
    balance_values: list[float] = []
    minimum_share_values: list[float] = []
    topic_share_values = {label: [] for label in topic_labels}
    gate_passes = 0
    n = len(labels)
    for _ in range(repeats):
        sampled = labels[rng.integers(0, n, size=n)]
        counts = [int(np.count_nonzero(sampled == label)) for label in topic_labels]
        included = sum(counts)
        coverage = included / n
        coverage_values.append(coverage)
        balance_values.append(_balance(counts) if included else 0.0)
        minimum_share_values.append(min(counts) / n)
        for label, count in zip(topic_labels, counts):
            topic_share_values[label].append(count / n)
        if coverage >= 0.70 and all(count >= min_topic_size for count in counts):
            gate_passes += 1

    intervals = []
    topic_id_by_number = {
        index: topic.topic_id for index, topic in enumerate(candidate.topics)
    }
    for label in topic_labels:
        values = topic_share_values[label]
        intervals.append(
            {
                "topic_id": topic_id_by_number.get(label, f"T{label + 1:02d}"),
                "estimate": round(float(np.mean(labels == label)), 3),
                "p025": round(float(np.quantile(values, 0.025)), 3),
                "p975": round(float(np.quantile(values, 0.975)), 3),
            }
        )

    gate_pass_rate = gate_passes / repeats
    candidate.params["bootstrap_topic_share_intervals"] = intervals
    candidate.params["bootstrap_status"] = "evaluated"
    candidate.metrics["bootstrap_gate_pass_rate"] = round(float(gate_pass_rate), 3)
    candidate.metrics["bootstrap_coverage_p025"] = round(
        float(np.quantile(coverage_values, 0.025)), 3
    )
    candidate.metrics["bootstrap_coverage_p975"] = round(
        float(np.quantile(coverage_values, 0.975)), 3
    )
    candidate.metrics["bootstrap_balance_p025"] = round(
        float(np.quantile(balance_values, 0.025)), 3
    )
    candidate.metrics["bootstrap_min_topic_share_p025"] = round(
        float(np.quantile(minimum_share_values, 0.025)), 3
    )
    if gate_pass_rate < 0.80:
        candidate.warnings.append("Bootstrap 구조 관문 통과율이 0.80 미만입니다.")
        return (
            f"{repeats}회 assignment-conditional bootstrap의 구조 관문 통과율이 {gate_pass_rate:.0%}로 낮아 "
            "토픽 비율과 작은 토픽을 재검토해야 합니다."
        )
    return None


def _labels_from_assignments(candidate: CandidateSolution, documents: list[TextDocument]) -> np.ndarray:
    assignment_by_document = {assignment.document_id: assignment for assignment in candidate.assignments}
    topic_numbers = {topic.topic_id: index for index, topic in enumerate(candidate.topics)}
    return np.asarray(
        [
            -1
            if assignment_by_document[document.id].is_outlier
            else topic_numbers[assignment_by_document[document.id].topic_id]
            for document in documents
        ],
        dtype=int,
    )


def _stratified_subsample_indices(labels: np.ndarray, fraction: float, seed: int) -> np.ndarray:
    rng = np.random.default_rng(seed)
    selected: list[int] = []
    for label in sorted(set(int(value) for value in labels if int(value) != -1)):
        group = np.flatnonzero(labels == label)
        sample_size = max(1, min(len(group), int(math.ceil(len(group) * fraction))))
        selected.extend(int(index) for index in rng.choice(group, size=sample_size, replace=False))
    return np.asarray(sorted(selected), dtype=int)


def _refit_candidate_labels(
    engine: str,
    tfidf_matrix: Any,
    count_matrix: Any,
    embedding_matrix: np.ndarray | None,
    topic_count: int,
    seed: int,
    *,
    use_minibatch: bool | None = None,
) -> np.ndarray | None:
    if engine == "kmeans":
        return _cluster(tfidf_matrix, topic_count, seed, use_minibatch=use_minibatch)
    if engine == "agglomerative":
        return _cluster_agglomerative(tfidf_matrix, topic_count)
    if engine in {"nmf", "nmf_minibatch"}:
        solution = _fit_nmf(tfidf_matrix, topic_count, seed,
                            use_minibatch=True if engine == "nmf_minibatch" else use_minibatch)
        return solution[0] if solution is not None else None
    if engine == "nmf_kl":
        solution = _fit_nmf(tfidf_matrix, topic_count, seed, objective="kullback-leibler")
        return solution[0] if solution is not None else None
    if engine == "lda":
        solution = _fit_lda(count_matrix, topic_count, seed)
        return solution[0] if solution is not None else None
    if engine.endswith("_kmeans") and embedding_matrix is not None:
        return _cluster_embeddings_kmeans(embedding_matrix, topic_count, seed, use_minibatch=use_minibatch)
    if engine.endswith("_agglomerative") and embedding_matrix is not None:
        return _cluster_agglomerative(embedding_matrix, topic_count)
    return None


def _single_topic_candidate(
    documents: list[TextDocument], vectorizer: TfidfVectorizer, matrix: Any, min_topic_size: int
) -> CandidateSolution:
    labels = np.zeros(len(documents), dtype=int)
    return _candidate_from_labels(documents, vectorizer, matrix, labels, 1, min_topic_size, "single-topic")


def _empty_candidate() -> CandidateSolution:
    return CandidateSolution(
        candidate_id=new_id("candidate"),
        topic_count=0,
        params={"engine": "none"},
        metrics={
            "stability": 0.0,
            "coherence": 0.0,
            "semantic_quality": 0.0,
            "coverage": 0.0,
            "diversity": 0.0,
            "labelability": 0.0,
            "balance": 0.0,
            "penalty": 0.0,
        },
        score=0.0,
    )
