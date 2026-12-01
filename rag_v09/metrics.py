"""Score one ranked list against the V0.9 evidence labels."""

from collections.abc import Sequence
from dataclasses import dataclass
from typing import NotRequired, TypedDict


class Target(TypedDict):
    filename: str
    chunk_id: int
    supports: str


class Case(TypedDict):
    id: str
    type: str
    question: str
    answerable: bool
    targets: list[Target]
    insufficiency_reason: NotRequired[str]


@dataclass(frozen=True)
class RetrievalScore:
    first_rank: int | None
    hit: int
    reciprocal_rank: float
    coverage: float
    all_targets_found: bool


def score_case(
    case: Case, ranked_chunks: Sequence[tuple[str, int]], k: int
) -> RetrievalScore | None:
    """Return no retrieval score for questions that lack corpus evidence."""
    if type(k) is not int or k < 1:
        raise ValueError("k 必须是正整数。")
    if not case["answerable"]:
        return None

    targets = {(item["filename"], item["chunk_id"]) for item in case["targets"]}
    if not targets:
        raise ValueError("有答案的题必须标注目标证据。")

    matches = [
        (rank, chunk)
        for rank, chunk in enumerate(ranked_chunks[:k], start=1)
        if chunk in targets
    ]
    first_rank = matches[0][0] if matches else None
    found = {chunk for _, chunk in matches}
    return RetrievalScore(
        first_rank=first_rank,
        hit=int(first_rank is not None),
        reciprocal_rank=1 / first_rank if first_rank is not None else 0.0,
        coverage=len(found) / len(targets),
        all_targets_found=found == targets,
    )
