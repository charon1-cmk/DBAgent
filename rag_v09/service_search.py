"""Use the selected V0.9 retriever from the existing agent tool."""

import os

from rag_v09.retrieval import retrieve as search
from tracing_v08.trace import trace_event


def retrieve(query, top_k=3):
    mode = os.getenv("DBAGENT_RAG_MODE", "bm25")
    if mode != "bm25":
        import onnxruntime as ort

        ort.disable_telemetry_events()

    hits = search(query, top_k=top_k, mode=mode)
    trace_event("retrieval.completed", retriever=mode, top_k=top_k, returned=len(hits))
    return hits
