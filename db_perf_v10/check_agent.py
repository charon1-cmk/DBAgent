"""Verify the installed API and graph with a fake model and real SQLite queries."""

import argparse
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from fastapi.testclient import TestClient
from httpx2 import MockTransport, Response
from openai import DefaultHttpx2Client, OpenAI

from api_v10 import main as api
from db_perf_v10.agent_tools import RUN_SETTING
from db_perf_v10.dataset import SIZES
from db_perf_v10.diagnose import Diagnosis
from tracing_v08 import trace


DIAG_QUESTION = "离线检查 SQLite 的索引性能。"
RAG_QUESTION = "离线检查 PostgreSQL 的分区裁剪。"
FIXTURE_ANSWER = "V1.0 离线链路已验证"
RAG_QUERY = "PostgreSQL 怎么用 partition pruning 跳过无关分区？"


def mock_factory(size):
    def respond(request):
        data = json.loads(request.content)
        history = data["input"]
        name = "compare_performance" if history[0]["content"] == DIAG_QUESTION else "retrieve"
        outputs = [item for item in history if item.get("type") == "function_call_output"]
        if not outputs:
            provided = {item["name"] for item in data["tools"]}
            assert {"compare_performance", "get_table_schema", "list_indexes",
                    "explain_query_plan", "benchmark_query", "retrieve",
                    "query_by_dataset", "subtract"} <= provided
            args = (
                {"size": size, "lower": 1000, "upper": 1500, "trials": 3}
                if name == "compare_performance" else {"query": RAG_QUERY}
            )
            item = {
                "type": "function_call", "id": f"fc_{name}", "call_id": name, "name": name,
                "arguments": json.dumps(args, ensure_ascii=False), "status": "completed",
            }
        else:
            result = json.loads(outputs[-1]["output"])
            if name == "compare_performance":
                assert result["results_equal"] and result["evidence_id"].startswith("diag-")
                assert result["measurement_origin"] == "measured_sqlite_execution"
                for variant in ("without_index", "with_index"):
                    row = result["variants"][variant]
                    assert row["result"]["matched_rows"] == size // 20
                    assert len(row["samples_ns"]) == 3 and row["plan"]
            else:
                assert result and result[0]["source"] == "postgres_partition_pruning.md"

            item = {
                "type": "message", "id": f"msg_{name}", "role": "assistant", "status": "completed",
                "content": [{"type": "output_text", "text": FIXTURE_ANSWER, "annotations": []}],
            }
        return Response(200, json={
            "id": "resp_v10_fixture", "object": "response", "created_at": 0,
            "model": "deepseek-flash", "status": "completed", "output": [item],
        })

    def offline_client(**kwargs):
        kwargs["http_client"].close()
        kwargs["http_client"] = DefaultHttpx2Client(trust_env=False, transport=MockTransport(respond))
        return OpenAI(**kwargs)

    return offline_client


def main():
    parser = argparse.ArgumentParser(description="V1.0 API 离线接入检查")
    parser.add_argument("--run-id", required=True)
    parser.add_argument("--size", type=int, choices=SIZES, required=True)
    args = parser.parse_args()
    Diagnosis(args.run_id, args.size)

    env = {RUN_SETTING: args.run_id, "DEEPSEEK_API_KEY": "offline-placeholder", "DBAGENT_RAG_MODE": "bm25"}
    with TemporaryDirectory(prefix="dbagent-v10-smoke-") as directory:
        log = Path(directory) / "traces.jsonl"
        with (
            patch.object(trace, "TRACE_FILE", log),
            patch.dict(os.environ, env),
            patch.object(api, "OpenAI", mock_factory(args.size)),
            TestClient(api.app) as client,
        ):
            diagnosis = client.post("/chat", json={"question": DIAG_QUESTION})
            rag = client.post("/chat", json={"question": RAG_QUESTION})
            for response in (diagnosis, rag):
                response.raise_for_status()
                assert response.json()["answer"] == FIXTURE_ANSWER
        events = [json.loads(line) for line in log.read_text(encoding="utf-8").splitlines()]
        request_id = diagnosis.headers["X-Request-ID"]
        matching = [event for event in events if event["request_id"] == request_id]
        measured = next(
            event for event in matching
            if event["event"] == "diagnosis.completed" and event["tool"] == "compare_performance"
        )
        assert measured["results_equal"] and len(measured["measurements"]) == 2
        assert measured["run_id"] == args.run_id
        assert request_id != rag.headers["X-Request-ID"]
        print(json.dumps(measured, ensure_ascii=False, indent=2))
    print("通过：真实 SQLite 诊断、证据回传、请求追踪和原 RAG 调用。模型响应为模拟。")


if __name__ == "__main__":
    main()
