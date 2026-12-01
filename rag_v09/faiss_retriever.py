"""Run the V0.5 dense search method against the V0.9 corpus."""

from functools import lru_cache

import faiss
from fastembed import TextEmbedding

from rag_v05.rag_retrieve import (
    MODEL_CACHE,
    MODEL_NAME,
    QUERY_INSTRUCTION,
    embed_texts,
    read_documents,
    split_documents,
)
from rag_v09.audit import CORPUS


@lru_cache(maxsize=1)
def build_index():
    chunks = split_documents(read_documents(CORPUS))
    if not chunks:
        raise ValueError("V0.9 知识库为空。")

    model = TextEmbedding(
        model_name=MODEL_NAME,
        cache_dir=str(MODEL_CACHE),
        threads=2,
        providers=["CPUExecutionProvider"],
        local_files_only=True,
    )
    vectors = embed_texts(model, [chunk["text"] for chunk in chunks])
    index = faiss.IndexFlatIP(vectors.shape[1])
    index.add(vectors)
    return model, index, chunks


def retrieve(query, top_k=3):
    if not isinstance(query, str) or not query.strip():
        raise ValueError("查询不能为空。")
    if type(top_k) is not int or top_k < 1:
        raise ValueError("top_k 必须是正整数。")

    model, index, chunks = build_index()
    vector = embed_texts(model, [QUERY_INSTRUCTION + query.strip()])
    scores, positions = index.search(vector, min(top_k, len(chunks)))
    return [
        {**chunks[int(position)], "score": float(score)}
        for position, score in zip(positions[0], scores[0])
    ]
