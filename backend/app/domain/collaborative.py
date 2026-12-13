from collections.abc import Iterable, Sequence, Set
from dataclasses import dataclass
from datetime import timedelta
from math import log2

ALGORITHM_VERSION = "itemcf-hybrid-v1"
HISTORY_WINDOW = timedelta(days=180)
HISTORY_LIMIT = 100
NEIGHBOR_LIMIT = 20
MIN_PEERS = 3
SAVE_WEIGHT = 1
APPLICATION_WEIGHTS = {"preparing": 2, "submitted": 3, "assessment": 3, "interview": 3, "offer": 3}


@dataclass(frozen=True)
class RankingMetrics:
    evaluated_users: int
    recall_at_k: float
    ndcg_at_k: float


def evaluate_rankings[Item](
    rankings: Iterable[tuple[Sequence[Item], Set[Item]]], k: int
) -> RankingMetrics | None:
    """Macro-average binary-relevance metrics for users with held-out positives."""
    if k < 1:
        raise ValueError("k must be positive")
    users = 0
    recall = ndcg = 0.0
    for ranked, relevant in rankings:
        if not relevant:
            continue
        found = [index for index, item in enumerate(ranked[:k], 2) if item in relevant]
        ideal = sum(1 / log2(index) for index in range(2, min(k, len(relevant)) + 2))
        recall += len(found) / len(relevant)
        ndcg += sum(1 / log2(index) for index in found) / ideal
        users += 1
    return RankingMetrics(users, recall / users, ndcg / users) if users else None
