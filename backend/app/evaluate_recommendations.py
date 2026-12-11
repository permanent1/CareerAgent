"""Time-based ItemCF evaluation over real, currently consenting shared interactions."""

import argparse
import json
from dataclasses import asdict
from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.db.engine import create_database_engine
from app.domain.collaborative import ALGORITHM_VERSION, evaluate_rankings
from app.repositories.collaborative import (
    consenting_users,
    itemcf_scores,
    positive_interactions,
    shared_catalogue,
    user_history,
)


def evaluate(db: Session, cutoff: datetime, at: datetime, *, k: int, max_users: int) -> dict:
    if cutoff.tzinfo is None or at.tzinfo is None or cutoff >= at:
        raise ValueError("Require timezone-aware cutoff before evaluation time")
    if not 1 <= k <= 100 or not 1 <= max_users <= 10_000:
        raise ValueError("k must be 1..100 and max_users 1..10000")
    held = positive_interactions(shared_catalogue(cutoff), cutoff, at).subquery()
    users = db.scalars(
        consenting_users()
        .where(consenting_users().selected_columns.id.in_(select(held.c.user_id)))
        .order_by(consenting_users().selected_columns.id)
        .limit(max_users)
    ).all()
    rankings = []
    for owner in users:
        history = user_history(owner, cutoff).subquery()
        relevant = set(
            db.scalars(
                select(held.c.job_id).where(
                    held.c.user_id == owner,
                    held.c.job_id.not_in(select(history.c.job_id)),
                )
            )
        )
        if not relevant or not db.scalar(select(history.c.job_id).limit(1)):
            continue
        scores = itemcf_scores(owner, cutoff)
        ranked = db.scalars(
            select(scores.c.job_id)
            .order_by(
                scores.c.prediction.desc(),
                scores.c.job_id,
            )
            .limit(k)
        ).all()
        rankings.append((ranked, relevant))
    metrics = evaluate_rankings(rankings, k)
    result = {
        "status": "evaluated" if metrics else "unavailable",
        "algorithm": ALGORITHM_VERSION,
        "scope": "itemcf_only_temporal_holdout",
        "cutoff": cutoff.isoformat(),
        "evaluated_at": at.isoformat(),
        "k": k,
        "sampled_users": len(users),
        "limitations": [
            "仅评估当前授权用户、当前可共享且截止时间前已发现的岗位。",
            "不包含已删除交互，当前归档/可见性可能影响样本；不是生产推荐提升证明。",
        ],
    }
    if metrics:
        result.update(asdict(metrics))
    else:
        result["reason"] = "没有具备历史种子及时间留出正反馈的授权用户，无法评估。"
    return result


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cutoff", required=True, help="ISO-8601 with timezone")
    parser.add_argument("--k", type=int, default=10)
    parser.add_argument("--max-users", type=int, default=1000)
    args = parser.parse_args()
    settings = Settings()
    if not settings.database_url:
        parser.error("DATABASE_URL is required")
    engine = create_database_engine(settings.database_url.get_secret_value(), 4)
    try:
        with Session(engine) as db:
            result = evaluate(
                db,
                datetime.fromisoformat(args.cutoff),
                datetime.now(UTC),
                k=args.k,
                max_users=args.max_users,
            )
            print(json.dumps(result, ensure_ascii=False, indent=2))
    finally:
        engine.dispose()


if __name__ == "__main__":
    main()
