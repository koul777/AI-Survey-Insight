from __future__ import annotations

import json
import os
import sys
from contextlib import contextmanager
from functools import lru_cache
from pathlib import Path
from threading import RLock
from typing import Any, Iterator, Sequence

import numpy as np

from .embeddings import EmbeddingResult

MODEL_ID = "intfloat/multilingual-e5-small"
GROUPING_AXES = 10
_MODEL_LOCK = RLock()
# 같은 응답을 다시 분석할 때 쓰려고 최근 벡터를 기억한다. 384차원 float32라 2만 개가 35MB 안팎이다.
_VECTOR_LIMIT = 20_000
_vectors: dict[str, np.ndarray] = {}
_vectors_model: Any = None


def local_model_path() -> Path:
    return Path(os.environ.get("SURVEY_INSIGHT_LOCAL_MODEL_PATH", "out_models/multilingual-e5-small")).resolve()


def local_embedding_status() -> dict[str, Any]:
    path = local_model_path()
    ready = all((path / name).is_file() for name in (
        "config.json", "model.safetensors", "tokenizer.json", "modules.json", "1_Pooling/config.json", "survey_insight_model.json"))
    return {"available": ready, "model": MODEL_ID, "runtime_network": False}


def download_local_model() -> Path:
    """Explicit setup operation. Analysis never initiates model downloads."""
    if os.environ.get("SURVEY_INSIGHT_DISABLE_NETWORK", "").lower() in {"1", "true", "yes"}:
        raise RuntimeError("Model download is disabled by SURVEY_INSIGHT_DISABLE_NETWORK.")
    from huggingface_hub import HfApi, snapshot_download

    revision = HfApi().model_info(MODEL_ID).sha
    path = local_model_path()
    snapshot_download(
        repo_id=MODEL_ID, revision=revision, local_dir=str(path),
        allow_patterns=["*.json", "*.txt", "*.model", "model.safetensors", "1_Pooling/*", "README.md"],
    )
    (path / "survey_insight_model.json").write_text(
        json.dumps({"model_id": MODEL_ID, "revision": revision, "license": "MIT"}, indent=2), encoding="utf-8")
    return path


@lru_cache(maxsize=1)
def _load_model(path: str) -> Any:
    from sentence_transformers import SentenceTransformer

    model = SentenceTransformer(path, local_files_only=True, trust_remote_code=False, device="cpu")
    model.max_seq_length = 512
    return model


def prepare_local_model() -> bool:
    """모델을 미리 읽는다. 담당자가 열을 고르는 동안 끝나면 첫 분석에서 10초 넘게 기다리지 않는다."""
    if not local_embedding_status()["available"]:
        return False
    try:
        with _MODEL_LOCK:
            _load_model(str(local_model_path()))
    except Exception:
        return False  # 까닭은 분석할 때 경고로 알린다.
    return True


def forget_vectors() -> None:
    """메모리에 남은 응답 문장과 그 벡터를 지운다."""
    with _MODEL_LOCK:
        _vectors.clear()


@contextmanager
def _embedding_threads() -> Iterator[None]:
    torch = sys.modules.get("torch")
    if torch is None:
        yield
        return
    before = torch.get_num_threads()
    torch.set_num_threads(max(1, int(os.environ.get("SURVEY_INSIGHT_EMBEDDING_THREADS", "2"))))
    try:
        yield
    finally:
        torch.set_num_threads(before)


def _encode(model: Any, chunks: list[str]) -> np.ndarray:
    """같은 글은 한 번만 계산한다."""
    global _vectors_model
    if _vectors_model is not model:
        _vectors.clear()
        _vectors_model = model
    fresh = [chunk for chunk in dict.fromkeys(chunks) if chunk not in _vectors]
    if fresh:
        with _embedding_threads():
            encoded = np.asarray(model.encode(fresh, batch_size=64, normalize_embeddings=True,
                                              show_progress_bar=False, convert_to_numpy=True))
        if encoded.ndim != 2 or len(encoded) != len(fresh) or not np.isfinite(encoded).all():
            raise ValueError("Invalid local embedding output")
        _vectors.update((chunk, vector.copy()) for chunk, vector in zip(fresh, encoded))
    result = np.stack([_vectors[chunk] for chunk in chunks])
    for old in list(_vectors)[:max(0, len(_vectors) - _VECTOR_LIMIT)]:
        del _vectors[old]
    return result


def grouping_space(vectors: np.ndarray, word_texts: Sequence[str], seed: int) -> np.ndarray:
    """묶기에 쓸 좌표. 응답 문장과 주제 단어의 벡터에서 모두에게 공통인 성분을 빼고, 차이가 큰 축만 남긴다.

    E5 벡터는 내용이 달라도 서로 비슷한 쪽을 가리켜(코사인 0.8 안팎), 그대로 묶으면 주제보다 말투로 갈린다.
    """
    from sklearn.decomposition import PCA
    from sklearn.preprocessing import normalize

    def centred(matrix: np.ndarray) -> np.ndarray:
        return normalize(matrix - matrix.mean(axis=0))

    combined = centred(vectors)
    words = embed_texts_locally(word_texts)
    if words.vectors.size:
        combined = normalize(combined + centred(words.vectors))
    axes = min(GROUPING_AXES, combined.shape[1], len(combined) - 1)
    if axes < 2 or not combined.any():
        return vectors
    space = PCA(axes, random_state=seed).fit_transform(combined)
    # 좌표가 0인 응답이 있으면 방향을 정할 수 없어 처음 벡터를 그대로 쓴다.
    return normalize(space) if np.linalg.norm(space, axis=1).min() > 1e-9 else vectors


def embed_texts_locally(texts: Sequence[str]) -> EmbeddingResult:
    if not local_embedding_status()["available"]:
        return EmbeddingResult(np.empty((0, 0)), "local_model_unavailable", MODEL_ID,
                               ["로컬 의미 모델이 설치되지 않아 형태소 기반 토픽모델만 실행했습니다. setup-local-model 명령으로 설치할 수 있습니다."])
    try:
        with _MODEL_LOCK:
            model = _load_model(str(local_model_path()))
            chunks: list[str] = []
            owners: list[int] = []
            weights: list[int] = []
            for index, text in enumerate(texts):
                ids = model.tokenizer.encode(text, add_special_tokens=False, truncation=False, verbose=False)
                if len(ids) <= 480:
                    chunks.append("query: " + text)
                    owners.append(index)
                    weights.append(max(1, len(ids)))
                else:
                    for start in range(0, len(ids), 480):
                        part = ids[start:start + 480]
                        chunks.append("query: " + model.tokenizer.decode(part, skip_special_tokens=True))
                        owners.append(index)
                        weights.append(len(part))
            # E5's documented clustering prefix. Long responses retain all
            # token chunks instead of silently discarding everything after 512.
            encoded = _encode(model, chunks)
            vectors = np.zeros((len(texts), encoded.shape[1]), dtype=float)
            for owner, weight, vector in zip(owners, weights, encoded):
                vectors[owner] += weight * vector
            norms = np.linalg.norm(vectors, axis=1, keepdims=True)
            if np.any(norms == 0):
                raise ValueError("Zero local embedding")
            vectors /= norms
        if vectors.ndim != 2 or len(vectors) != len(texts) or not np.isfinite(vectors).all():
            raise ValueError("Invalid local embedding output")
        manifest_path = local_model_path() / "survey_insight_model.json"
        manifest = json.loads(manifest_path.read_text(encoding="utf-8")) if manifest_path.is_file() else {}
        return EmbeddingResult(vectors, "local_sentence_transformer", MODEL_ID, [],
                               {"input_documents": len(texts), "encoded_chunks": len(chunks),
                                "model_revision": manifest.get("revision", "unknown"),
                                "long_text_strategy": "480_token_weighted_pooling", "max_sequence_length": 512})
    except Exception:
        return EmbeddingResult(np.empty((0, 0)), "local_model_unavailable", MODEL_ID,
                               ["로컬 의미 모델을 실행하지 못해 형태소 기반 토픽모델만 사용했습니다. 모델 설치와 sentence-transformers 의존성을 확인하세요."])
