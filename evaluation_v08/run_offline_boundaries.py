import json
import os
import sqlite3
from concurrent.futures import ThreadPoolExecutor
from itertools import count
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from fastapi.testclient import TestClient
from httpx2 import MockTransport, ReadTimeout, Response
from openai import DefaultHttpx2Client, OpenAI

from api_v08 import main as api
from graph_v06 import rag_agent_v08 as graph
from tracing_v08 import trace

from .check_trace import DIRECTORY, check_case, load_trace


def function_call(call_id, name, arguments):
    return {
        "type": "function_call",
        "id": f"fc_{call_id}",
        "call_id": call_id,
        "name": name,
        "arguments": json.dumps(arguments),
        "status": "completed",
    }


def message(text):
    return {
        "type": "message",
        "id": "msg_fixture",
        "role": "assistant",
        "status": "completed",
        "content": [{"type": "output_text", "text": text, "annotations": []}],
    }


def mock_openai_client(cases):
    question_ids = {case["question"]: case["id"] for case in cases.values()}
    response_ids = count(1)

    def respond(request):
        history = json.loads(request.content)["input"]
        question = history[0]["content"]
        case_id = question_ids.get(question)
        outputs = [item for item in history if item.get("type") == "function_call_output"]

        if case_id == "edge-003":
            if not outputs:
                item = function_call("call_db_error", "query_by_dataset", {"dataset": "Books"})
            else:
                error_data = json.loads(outputs[-1]["output"])
                if error_data.get("error") != "database_query_failed":
                    raise AssertionError("数据库错误没有进入模型历史。")
                item = message("实验数据库读取失败。")
        elif case_id == "edge-004":
            raise ReadTimeout("offline fixture timeout", request=request)
        elif case_id == "edge-005":
            item = function_call(f"call_limit_{len(outputs)}", "subtract", {"a": 4, "b": 9})
        elif question in ("offline-isolation-a", "offline-isolation-b"):
            if len(history) != 1:
                raise AssertionError("新请求读到了其他请求的历史。")
            item = message(question)
        else:
            raise AssertionError("测试收到未注册的问题。")

        return Response(
            200,
            json={
                "id": f"resp_fixture_{next(response_ids)}",
                "object": "response",
                "created_at": 0,
                "model": "deepseek-flash",
                "status": "completed",
                "output": [item],
            },
        )

    def create_client(**kwargs):
        kwargs["http_client"].close()
        kwargs["http_client"] = DefaultHttpx2Client(
            trust_env=False, transport=MockTransport(respond)
        )
        return OpenAI(**kwargs)

    return create_client


def check_boundary(client, case, trace_file):
    response = client.post("/chat", json={"question": case["question"]})
    request_id = response.headers["X-Request-ID"]
    events = load_trace(trace_file, request_id)
    if not events:
        raise AssertionError(f"{case['id']} 缺少追踪日志。")
    report = check_case(case, events, k=2)
    if "expected_validation_error" in case:
        details = response.json().get("detail", [])
        report["checks"]["validation_error_matched"] = (
            isinstance(details, list)
            and any(item.get("type") == case["expected_validation_error"] for item in details)
        )
        report["automatic_status"] = "pass" if all(report["checks"].values()) else "fail"
    report["http_status"] = response.status_code
    return report


def check_isolation(client):
    questions = ("offline-isolation-a", "offline-isolation-b")
    with ThreadPoolExecutor(max_workers=2) as pool:
        responses = list(pool.map(lambda question: client.post("/chat", json={"question": question}), questions))

    ids = [response.headers["X-Request-ID"] for response in responses]
    checks = {
        "two_distinct_request_ids": len(set(ids)) == len(questions),
        "independent_answers": all(
            response.status_code == 200
            and response.json().get("answer") == question
            and response.json().get("rounds") == 1
            for question, response in zip(questions, responses)
        ),
    }
    return {"status": "pass" if all(checks.values()) else "fail", "checks": checks}


def main():
    cases = {
        case["id"]: case
        for case in json.loads((DIRECTORY / "cases.json").read_text(encoding="utf-8-sig"))
        if case.get("execution") == "offline"
    }
    ids = ("edge-002", "edge-003", "edge-004", "edge-005")
    if any(case_id not in cases for case_id in ids):
        raise SystemExit("请先运行 evaluation_v08.add_final_cases 导入测试用例。")

    with TemporaryDirectory(prefix="dbagent-boundaries-") as directory:
        trace_file = Path(directory) / "events.jsonl"
        with (
            patch.object(trace, "TRACE_FILE", trace_file),
            patch.object(api, "OpenAI", mock_openai_client(cases)),
            patch.object(graph, "query_by_dataset", side_effect=sqlite3.OperationalError("offline fixture")),
            patch.dict(os.environ, {"DEEPSEEK_API_KEY": "offline-placeholder"}),
            TestClient(api.app) as client,
        ):
            reports = [check_boundary(client, cases[case_id], trace_file) for case_id in ids]
            isolation = check_isolation(client)

        (DIRECTORY / "offline_boundary_traces.jsonl").write_bytes(trace_file.read_bytes())

    output = DIRECTORY / "offline_boundary_report.json"
    output.write_text(
        json.dumps(
            {"execution": "offline", "reports": reports, "state_isolation": isolation},
            ensure_ascii=False,
            indent=2,
        ) + "\n",
        encoding="utf-8",
    )
    passed = sum(report["automatic_status"] == "pass" for report in reports)
    for report in reports:
        failed = [name for name, result in report["checks"].items() if not result]
        print(report["case_id"], f'HTTP {report["http_status"]}', report["automatic_status"], failed)
    print("状态隔离", isolation["status"])
    print("离线边界测试", f"{passed}/{len(reports)}")
    print("报告文件", output)
    return int(passed != len(reports) or isolation["status"] != "pass")


if __name__ == "__main__":
    raise SystemExit(main())
