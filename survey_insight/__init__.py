"""AI Survey Insight package."""

import os

# 문장 벡터 계산은 설문 행렬보다 커서 코어를 더 쓰는 편이 빠르다. 운영자가 OMP_NUM_THREADS를 정했으면 그 값을 따른다.
os.environ.setdefault("SURVEY_INSIGHT_EMBEDDING_THREADS",
                      os.environ.get("OMP_NUM_THREADS") or str(max(1, min((os.cpu_count() or 1) // 2, 8))))
# Small/medium survey matrices are slower with dozens of OpenMP workers.
# Respect explicit deployment settings while keeping local defaults bounded.
os.environ.setdefault("OMP_NUM_THREADS", "2")
os.environ.setdefault("LOKY_MAX_CPU_COUNT", str(max(1, min(os.cpu_count() or 1, 8))))

from .pipeline import analyze_file, analyze_table

__all__ = ["analyze_file", "analyze_table"]
