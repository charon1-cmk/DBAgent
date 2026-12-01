"""Exercise the installed V0.9 API, agent tool and trace using an offline model."""

import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from fastapi.testclient import TestClient
from httpx2 import MockTransport, Response
from openai import DefaultHttpx2Client, OpenAI

from api_v09 import main as api
from tracing_v08 import trace


QUERY = "PostgreSQL 怎么用 partition pruning 跳过无关的分区？"
FIXTURE_ANSWER = "V0.9 离线服务连通"


def mock_response(request):
    history = json.loads(request.content)["input"]
    outputs = [item for item in history if item.get("type") == "function_call_output"]
    if not outputs:
        item = {
            "type": "function_call", "id": "fc_v09_smoke", "call_id": "v09_smoke",
            "name": "retrieve", "arguments": json.dumps({"query": QUERY}, ensure_ascii=False),
            "status": "completed",
        }
    else:
        hits = json.loads(outputs[-1]["output"])
        if len(hits) != 3 or hits[0]["source"] != "postgres_partition_pruning.md":
            raise AssertionError("LangGraph 没有把 V0.9 的 BM25 前三条传回模型。")
        item = {
            "type": "message", "id": "msg_v09_smoke", "role": "assistant",
            "status": "completed",
            "content": [{"type": "output_text", "text": FIXTURE_ANSWER, "annotations": []}],
        }
    return Response(200, json={
        "id": "resp_v09_smoke", "object": "response", "created_at": 0,
        "model": "deepseek-flash", "status": "completed", "output": [item],
    })


def offline_client(**kwargs):
    kwargs["http_client"].close()
    kwargs["http_client"] = DefaultHttpx2Client(
        trust_env=False, transport=MockTransport(mock_response),
    )
    return OpenAI(**kwargs)


def main():
    with TemporaryDirectory(prefix="dbagent-v09-smoke-") as folder:
        trace_path = Path(folder) / "requests.jsonl"
        with (
            patch.object(trace, "TRACE_FILE", trace_path),
            patch.dict(os.environ, {"DEEPSEEK_API_KEY": "offline-placeholder", "DBAGENT_RAG_MODE": "bm25"}),
            patch.object(api, "OpenAI", offline_client),
            TestClient(api.app) as client,
        ):
            result = client.post("/chat", json={"question": QUERY})
            result.raise_for_status()
            if result.json().get("answer") != FIXTURE_ANSWER:
                raise AssertionError("V0.9 API 没有返回预期的离线回答。")
        request_id = result.headers["X-Request-ID"]
        events = [json.loads(line) for line in trace_path.read_text(encoding="utf-8").splitlines()]
        related = [event for event in events if event["request_id"] == request_id]
        if not any(
            event["event"] == "retrieval.completed" and event["retriever"] == "bm25"
            and event["top_k"] == 3 and event["returned"] == 3
            for event in related
        ):
            raise AssertionError("同一请求的 BM25 追踪记录缺失。")
    print("通过：FastAPI → LangGraph → BM25 Top-3 → 模型回传，追踪 request_id 一致。")


if __name__ == "__main__":
    main()
