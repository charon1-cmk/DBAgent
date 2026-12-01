"""Local HTTP and Streamlit regression tests with scripted model responses."""

import json
import os
import tempfile
import unittest
from functools import partial
from pathlib import Path
from unittest.mock import patch
from uuid import uuid4

import httpx
from fastapi.testclient import TestClient
from httpx2 import MockTransport, Response
from openai import DefaultHttpx2Client, OpenAI
from streamlit.testing.v1 import AppTest

from api_v10 import main as legacy
from api_v12.main import app
from db_perf_v10 import agent_tools
from db_perf_v10.dataset import SCHEMA, build_pair
from db_perf_v10.diagnose import Diagnosis
from streamlit_app import SCENARIOS, fetch
from tracing_v08 import trace


RUN_ID = "20261130T000000000000Z"
SCENARIO_TOOLS = {
    "知识问答": [("retrieve", {"query": "PostgreSQL 怎么用 partition pruning 跳过无关分区？"})],
    "模拟实验分析": [("query_by_dataset", {"dataset": "Books"}), ("subtract", {"a": 13, "b": 8})],
    "SQLite 性能诊断": [
        ("compare_performance", {"size": 1_000_000, "lower": 0, "upper": 1000, "trials": 5})
    ],
}
SCENARIO_ANSWERS = {
    "知识问答": "分区裁剪会排除无关分区 [postgres_partition_pruning.md，文本块 1]。",
    "模拟实验分析": "Books 的模拟延迟差为 5 ms。",
    "SQLite 性能诊断": "已完成合成数据上的 SQLite 实测。",
}


def build_lab(root):
    build_pair(root / RUN_ID / "data" / "1000000", 1_000_000)
    (root / RUN_ID / "benchmark.json").write_text(
        json.dumps({"schema": SCHEMA, "data_origin": "synthetic",
                    "datasets": [{"row_count": 1_000_000}]}),
        encoding="utf-8",
    )


def mock_response(request):
    data = json.loads(request.content)
    history = data["input"]
    question = history[0]["content"]
    scenario = next(key for key, value in SCENARIOS.items() if value == question)
    calls = SCENARIO_TOOLS[scenario]
    outputs = [json.loads(item["output"]) for item in history if item.get("type") == "function_call_output"]
    count = len(outputs)
    if count < len(calls):
        name, arguments = calls[count]
        call_id = f"call_{uuid4().hex}"
        tool_names = {tool["name"] for tool in data["tools"]}
        if name not in tool_names:
            raise AssertionError(f"Missing tool: {name}")
        item = {
            "type": "function_call", "id": f"fc_{uuid4().hex}", "call_id": call_id,
            "name": name, "arguments": json.dumps(arguments), "status": "completed",
        }
    else:
        if scenario == "知识问答":
            assert outputs[0][0]["source"] == "postgres_partition_pruning.md"
        elif scenario == "模拟实验分析":
            assert [row["latency_ms"] for row in outputs[0]["rows"][:2]] == [8, 13]
            assert outputs[1] == 5
        else:
            assert outputs[0]["results_equal"] and outputs[0]["variants"]["with_index"]["result"]["matched_rows"] == 100_000

        item = {
            "type": "message", "id": f"msg_{uuid4().hex}", "role": "assistant",
            "status": "completed",
            "content": [{"type": "output_text", "text": SCENARIO_ANSWERS[scenario], "annotations": []}],
        }
    return Response(200, json={
        "id": f"resp_{uuid4().hex}", "object": "response", "created_at": 0,
        "model": "deepseek-flash", "status": "completed", "output": [item],
    })


def model_client(**kwargs):
    kwargs["http_client"].close()
    kwargs["http_client"] = DefaultHttpx2Client(trust_env=False, transport=MockTransport(mock_response))
    return OpenAI(**kwargs)


class DeliveryTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        folder = tempfile.TemporaryDirectory()
        cls.addClassCleanup(folder.cleanup)
        cls.root = Path(folder.name)
        build_lab(cls.root)

    def setUp(self):
        self.log = self.root / f"{uuid4().hex}.jsonl"
        self.enterContext(patch.object(trace, "TRACE_FILE", self.log))
        self.enterContext(patch.object(agent_tools, "Diagnosis", partial(Diagnosis, runs=self.root)))
        self.enterContext(patch.object(legacy, "OpenAI", model_client))
        self.enterContext(patch.dict(os.environ, {
            "DEEPSEEK_API_KEY": "offline-test-placeholder", "DBAGENT_RAG_MODE": "bm25",
            "DBAGENT_DIAG_RUN_ID": RUN_ID, "DBAGENT_API_URL": "http://127.0.0.1:8003",
        }))
        self.client = self.enterContext(TestClient(app, client=("127.0.0.1", 50000)))

    def test_three_scenarios(self):
        ids = set()
        self.assertEqual(self.client.get("/version").json(), {"version": "1.2"})
        self.assertTrue(self.client.get("/health").json()["chat_ready"])
        self.assertEqual(len(self.client.get("/tools").json()), 12)
        for scenario, question in SCENARIOS.items():
            with self.subTest(scenario=scenario):
                response = self.client.post("/chat", json={"question": question})
                response.raise_for_status()
                body = response.json()
                self.assertEqual(body["answer"], SCENARIO_ANSWERS[scenario])
                self.assertEqual(body["status"], "completed")
                self.assertEqual(body["request_id"], response.headers["X-Request-ID"])
                ids.add(body["request_id"])
                result = self.client.get(f"/requests/{body['request_id']}/evidence")
                result.raise_for_status()
                evidence = result.json()
                self.assertEqual(evidence["request_id"], body["request_id"])
                self.assertFalse(evidence["truncated"])
                self.assertEqual(
                    [step["tool"] for step in evidence["steps"]],
                    [name for name, _ in SCENARIO_TOOLS[scenario]],
                )
                if scenario == "知识问答":
                    self.assertEqual(body["sources"][0]["filename"], "postgres_partition_pruning.md")
                elif scenario == "模拟实验分析":
                    self.assertEqual(body["data_origin"], "simulated")
                else:
                    diag = evidence["diagnoses"][0]
                    self.assertTrue(diag["results_equal"])
                    self.assertEqual(diag["params"], [0, 1000])
                    self.assertEqual(diag["measurement_origin"], "measured_sqlite_execution")
                    indexed = diag["measurements"]["with_index"]
                    self.assertEqual(indexed["matched_rows"], 100_000)
                    self.assertGreater(indexed["p50_ms"], 0)
        self.assertEqual(len(ids), 3)

    def test_evidence_is_local_and_completed(self):
        request_id = uuid4()
        self.log.write_text(json.dumps({"request_id": str(request_id), "event": "request.started"}) + "\n")
        url = f"/requests/{request_id}/evidence"
        self.assertEqual(self.client.get(url).status_code, 404)
        self.assertEqual(self.client.get("/requests/invalid/evidence").status_code, 422)
        remote = TestClient(app, client=("192.0.2.1", 50000))
        self.assertEqual(remote.get(url).status_code, 403)

    def test_evidence_drops_private_fields(self):
        response = self.client.post("/chat", json={"question": SCENARIOS["知识问答"]}).json()
        text = self.log.read_text(encoding="utf-8")
        changed = []
        for line in text.splitlines():
            row = json.loads(line)
            row["private_path"] = "C:/example/home"
            row["question"] = "private-text"
            changed.append(json.dumps(row) + "\n")
        self.log.write_text("".join(changed), encoding="utf-8")
        result = self.client.get(f"/requests/{response['request_id']}/evidence")
        self.assertEqual(result.status_code, 200)
        self.assertNotIn("private-text", result.text)
        self.assertNotIn("private_path", result.text)
        self.assertNotIn("arguments", result.json()["steps"][0])

    def test_invalid_and_missing_model(self):
        self.assertEqual(self.client.post("/chat", json={"question": " "}).status_code, 422)
        with patch.object(app.state, "graph", None):
            self.assertEqual(self.client.post("/chat", json={"question": "问答"}).status_code, 503)

    def test_ui_rerun_and_missing_api(self):
        with patch("streamlit_app.fetch", return_value={"error": "后端测试提示", "request_id": None,
                                                         "chat": None, "notice": None}) as call:
            script = "from streamlit_app import main\nmain()"
            ui = AppTest.from_string(script).run()
            self.assertFalse(ui.exception)
            ui.selectbox[0].select("模拟实验分析").run()
            self.assertEqual(ui.text_area[0].value, SCENARIOS["模拟实验分析"])
            ui.button[0].click().run()
            self.assertEqual(ui.error[0].value, "后端测试提示")
            ui.run()
            call.assert_called_once_with(SCENARIOS["模拟实验分析"])

        for exception, message in (
            (httpx.ConnectError, "无法连接"),
            (httpx.ConnectTimeout, "等待响应超时"),
        ):
            with self.subTest(exception=exception.__name__):
                with patch("streamlit_app.httpx.Client.post", side_effect=exception("offline test")):
                    self.assertIn(message, fetch("问答")["error"])


if __name__ == "__main__":
    unittest.main()
