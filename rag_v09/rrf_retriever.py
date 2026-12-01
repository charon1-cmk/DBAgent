"""Fuse FAISS and BM25 rankings with reciprocal rank fusion."""

from rag_v09 import bm25_retriever, faiss_retriever


CANDIDATE_K = 10
RANK_CONSTANT = 60


def prepare():
    _, _, chunks = faiss_retriever.build_index()
    bm25_retriever.build_index()
    return chunks


def fuse_rankings(rankings, rank_constant):
    """Deduplicate by source and chunk id while retaining each retriever's rank."""
    hits = {}
    component_ranks = {}
    for method, ranking in rankings.items():
        for rank, hit in enumerate(ranking, start=1):
            key = hit["source"], hit["chunk_id"]
            hits.setdefault(key, hit)
            component_ranks.setdefault(key, {}).setdefault(method, rank)

    fused = []
    for key, ranks in component_ranks.items():
        score = sum(1 / (rank_constant + rank) for rank in ranks.values())
        fused.append({**hits[key], "score": score, "component_ranks": ranks})

    return sorted(fused, key=lambda hit: (-hit["score"], hit["source"], hit["chunk_id"]))


def retrieve(query, top_k=3, *, candidate_k=CANDIDATE_K, rank_constant=RANK_CONSTANT):
    if not isinstance(query, str) or not query.strip():
        raise ValueError("查询不能为空。")
    if type(top_k) is not int or top_k < 1:
        raise ValueError("top_k 必须是正整数。")
    if type(candidate_k) is not int or candidate_k < top_k:
        raise ValueError("candidate_k 必须是大于或等于 top_k 的整数。")
    if type(rank_constant) is not int or rank_constant < 1:
        raise ValueError("rank_constant 必须是正整数。")

    rankings = {
        "faiss": faiss_retriever.retrieve(query, candidate_k),
        "bm25": bm25_retriever.retrieve(query, candidate_k),
    }
    return fuse_rankings(rankings, rank_constant)[:top_k]
