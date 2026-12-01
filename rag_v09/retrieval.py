"""Select a retrieval method with a common result format."""

from rag_v09 import bm25_retriever, faiss_retriever, rerank_retriever, rrf_retriever


BACKENDS = {
    "faiss": faiss_retriever,
    "bm25": bm25_retriever,
    "rrf": rrf_retriever,
    "rrf_rerank": rerank_retriever,
}


def retrieve(query, top_k=3, *, mode="faiss", **options):
    if mode not in BACKENDS:
        raise ValueError(f"未知检索方法：{mode}")
    return BACKENDS[mode].retrieve(query, top_k, **options)
