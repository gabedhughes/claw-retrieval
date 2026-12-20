"""Metrics for the versioned M4 synthetic fixture."""

from collections.abc import Iterable, Sequence
from statistics import fmean


def ranking_metrics(
    cases: Iterable[tuple[Sequence[int | str], set[int | str]]], *, k: int
) -> tuple[float, float]:
    """Macro Recall@K and MRR@K over answerable queries."""
    recalls: list[float] = []
    reciprocal_ranks: list[float] = []
    for ranked, relevant in cases:
        if not relevant:
            raise ValueError("Ranking metrics require answerable queries.")
        top = ranked[:k]
        recalls.append(len(relevant.intersection(top)) / len(relevant))
        rank = next((i for i, point in enumerate(top, 1) if point in relevant), None)
        reciprocal_ranks.append(1.0 / rank if rank is not None else 0.0)
    return fmean(recalls), fmean(reciprocal_ranks)
