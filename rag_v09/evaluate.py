"""Evaluate retrieval methods with a common split and metrics."""

import argparse
import json
import math
import platform
from dataclasses import asdict
from functools import partial
from importlib.metadata import version
from pathlib import Path
from statistics import mean, median
from time import perf_counter

import onnxruntime as ort

from rag_v05.rag_retrieve import CHUNK_CHARS, MODEL_NAME, QUERY_INSTRUCTION
from rag_v09 import bm25_retriever, rerank_retriever, rrf_retriever
from rag_v09.audit import BENCHMARK, CORPUS, DIRECTORY, sha256
from rag_v09.retrieval import BACKENDS, retrieve
from rag_v09.metrics import score_case


DEV_FILE = BENCHMARK / "dev.json"
RESULTS = DIRECTORY / "results"


def run(method, *, split="dev", candidate_k=None, rank_constant=None, rerank_k=None):
    if split not in {"dev", "test"}:
        raise ValueError("题集划分必须是 dev 或 test。")
    ort.disable_telemetry_events()
    backend = BACKENDS[method]
    case_file = DEV_FILE if split == "dev" else BENCHMARK / "test.json"
    cases = json.loads(case_file.read_text(encoding="utf-8-sig"))
    options = {}
    uses_rrf = method in {"rrf", "rrf_rerank"}
    if uses_rrf:
        options = {
            "candidate_k": rrf_retriever.CANDIDATE_K if candidate_k is None else candidate_k,
            "rank_constant": rrf_retriever.RANK_CONSTANT if rank_constant is None else rank_constant,
        }
    elif candidate_k is not None or rank_constant is not None:
        raise ValueError("candidate_k 和 rank_constant 仅用于 RRF。")
    if method == "rrf_rerank":
        options["rerank_k"] = rerank_retriever.RERANK_K if rerank_k is None else rerank_k
    elif rerank_k is not None:
        raise ValueError("rerank_k 仅用于 rrf_rerank。")
    search = partial(retrieve, top_k=3, mode=method, **options)

    started = perf_counter()
    if uses_rrf:
        chunks = backend.prepare()
    elif method == "faiss":
        _, _, chunks = backend.build_index()
    else:
        chunks = backend.build_index().chunks
    startup_ms = (perf_counter() - started) * 1000
    corpus_files = sorted({chunk["source"] for chunk in chunks})

    # One warm-up query, excluded from the per-query timings and counts.
    search(cases[0]["question"])

    rows = []
    for case in cases:
        started = perf_counter()
        results = search(case["question"])
        elapsed_ms = (perf_counter() - started) * 1000

        keys = [(result["source"], result["chunk_id"]) for result in results]
        at_1 = score_case(case, keys, k=1)
        at_3 = score_case(case, keys, k=3)
        ranking = []
        for rank, item in enumerate(results, start=1):
            entry = {
                "rank": rank, "filename": item["source"],
                "chunk_id": item["chunk_id"], "score": item["score"],
            }
            if "component_ranks" in item:
                entry["component_ranks"] = item["component_ranks"]
            if "rrf_rank" in item:
                entry["rrf_rank"] = item["rrf_rank"]
                entry["rrf_score"] = item["rrf_score"]
            ranking.append(entry)
        rows.append({
            "id": case["id"],
            "type": case["type"],
            "question": case["question"],
            "targets": case["targets"],
            "retrieval_ms": round(elapsed_ms, 3),
            "ranking": ranking,
            "at_1": asdict(at_1) if at_1 is not None else None,
            "at_3": asdict(at_3) if at_3 is not None else None,
        })

    answerable = [row for row in rows if row["at_3"] is not None]
    multi = [row for row in answerable if row["type"] == "multi_evidence"]
    latencies = sorted(row["retrieval_ms"] for row in rows)
    summary = {
        "total_cases": len(rows),
        "answerable_cases": len(answerable),
        "insufficient_cases": len(rows) - len(answerable),
        "hit_at_1_count": sum(row["at_1"]["hit"] for row in answerable),
        "hit_at_3_count": sum(row["at_3"]["hit"] for row in answerable),
        "hit_rate_at_1": mean(row["at_1"]["hit"] for row in answerable),
        "hit_rate_at_3": mean(row["at_3"]["hit"] for row in answerable),
        "mrr_at_3": mean(row["at_3"]["reciprocal_rank"] for row in answerable),
        "multi_evidence_cases": len(multi),
        "multi_coverage_at_1": mean(row["at_1"]["coverage"] for row in multi),
        "multi_coverage_at_3": mean(row["at_3"]["coverage"] for row in multi),
        "multi_complete_at_3_count": sum(row["at_3"]["all_targets_found"] for row in multi),
        "latency_p50_ms": round(median(latencies), 3),
        "latency_p95_ms": latencies[math.ceil(len(latencies) * 0.95) - 1],
    }
    if method == "bm25":
        model_details = {
            "method": "bm25", "k1": backend.K1, "b": backend.B, "tokenizer": backend.TOKENIZER,
        }
        packages = {}
        query_processing = "query tokenization"
    else:
        model_details = {
            "method": "bge_faiss", "model": MODEL_NAME, "query_prefix": QUERY_INSTRUCTION,
        }
        packages = {
            name: version(name) for name in ("faiss-cpu", "fastembed", "onnxruntime")
        }
        query_processing = "query encoding"
        if uses_rrf:
            model_details.update({
                "method": method,
                **options,
                "bm25": {
                    "k1": bm25_retriever.K1, "b": bm25_retriever.B,
                    "tokenizer": bm25_retriever.TOKENIZER,
                },
            })
            query_processing = "both retrievers and rank fusion"
        if method == "rrf_rerank":
            model_details["reranker"] = {
                "model": rerank_retriever.MODEL_NAME,
                "revision": rerank_retriever.REVISION,
                "onnx_file": rerank_retriever.ONNX_FILE,
                "max_tokens": rerank_retriever.MAX_TOKENS,
            }
            packages["tokenizers"] = version("tokenizers")
            query_processing += " and cross-encoder reranking"

    return {
        **model_details,
        "split": split,
        f"{split}_sha256": sha256(case_file),
        "report_depth": 3,
        "corpus_documents": len(corpus_files),
        "corpus_chunks": len(chunks),
        "chunk_chars": CHUNK_CHARS,
        "corpus_sha256_by_file": {name: sha256(CORPUS / name) for name in corpus_files},
        "runtime": {
            "system": platform.system(),
            "architecture": platform.machine(),
            "python": platform.python_version(),
            "packages": packages,
        },
        "build_index_ms": round(startup_ms, 3),
        "latency_scope": f"top-3 retrieval including {query_processing}, after initialization",
        "summary": summary,
        "cases": rows,
    }


def main(method=None):
    parser = argparse.ArgumentParser(description="运行 V0.9 检索评测")
    if method is None:
        parser.add_argument("--method", choices=BACKENDS, required=True)
    parser.add_argument("--candidate-k", type=int, help="RRF 每路候选数")
    parser.add_argument("--rank-constant", type=int, help="RRF 排名平滑常数")
    parser.add_argument("--rerank-k", type=int, help="送入重排器的 RRF 候选数")
    parser.add_argument("--split", choices=("dev", "test"), default="dev")
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    method = method or args.method
    output = args.output or RESULTS / f"{method}_{args.split}.json"
    try:
        report = run(
            method, split=args.split, candidate_k=args.candidate_k, rank_constant=args.rank_constant,
            rerank_k=args.rerank_k,
        )
    except (FileNotFoundError, ValueError) as error:
        parser.error(str(error))
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(
        json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8",
    )
    print(f"{method.upper()} {args.split} | {report['corpus_chunks']} 个文本块")
    print(json.dumps(report["summary"], ensure_ascii=False, indent=2))
    for row in report["cases"]:
        if row["at_3"] is not None and not row["at_3"]["all_targets_found"]:
            print(f"前三证据未找齐 {row['id']} | 覆盖 {row['at_3']['coverage']:.0%}")
    print(f"报告 {output}")


if __name__ == "__main__":
    main()
