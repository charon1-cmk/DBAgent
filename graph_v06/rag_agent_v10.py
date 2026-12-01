import argparse
import json
import os
import sqlite3

from langchain.tools import tool
from langchain_core.utils.function_calling import convert_to_openai_tool
from langgraph.graph import END, START, StateGraph
from openai import APIError, DefaultHttpx2Client, OpenAI

from experiments_db import query_by_dataset
from tracing_v08.trace import (
    record_model_result, record_tool_result, trace_event, trace_span,
    trace_tool, traced_node,
)
from db_perf_v10.agent_tools import DIAGNOSIS_INSTRUCTIONS, DIAGNOSIS_TOOLS
from rag_v09.service_search import retrieve
from .subtract_agent import INSTRUCTIONS as SUBTRACT_INSTRUCTIONS
from .subtract_agent import AgentState, subtract_tool
from .extra_tools import EXTRA_TOOLS

MAX_QUERY_ROWS = 20


@tool("query_by_dataset")
def query_dataset_tool(dataset: str) -> dict:
    """按数据集名称（例如 Books）查询 SQLite 模拟实验记录，返回索引名、延迟和记录数。"""
    dataset = dataset.strip()
    if not dataset:
        raise ValueError("dataset 不能为空")

    try:
        rows = query_by_dataset(dataset)
    except sqlite3.Error as error:
        trace_event("tool.exception", node="tools", tool="query_by_dataset",
                    location="experiments_db.query_by_dataset", status="error",
                    error_type=type(error).__name__)
        return {"error": "database_query_failed", "message": "无法读取实验数据库。"}

    result_rows = [
        {
            "id": experiment_id,
            "index_name": index_name,
            "dataset": row_dataset,
            "latency_ms": latency_ms,
            "records": records,
        }
        for experiment_id, index_name, row_dataset, latency_ms, records in rows[:MAX_QUERY_ROWS]
    ]
    return {
        "data_origin": "simulated",
        "dataset": dataset,
        "row_count": len(rows),
        "truncated": len(rows) > MAX_QUERY_ROWS,
        "rows": result_rows,
    }


@tool("retrieve")
def retrieve_tool(query: str) -> list[dict]:
    """从本地数据库技术知识库检索相关片段，返回正文、文件名、块编号和来源。"""
    try:
        return retrieve(query, top_k=3)
    except OSError as error:
        raise ValueError("无法读取本地知识库或模型缓存。") from error


tool_functions = {
    subtract_tool.name: subtract_tool,
    query_dataset_tool.name: query_dataset_tool,
    retrieve_tool.name: retrieve_tool,
}
tool_functions.update(DIAGNOSIS_TOOLS)
tool_functions.update(EXTRA_TOOLS)
# LangChain 生成函数描述，再整理成 Responses API 所需的格式。
response_tools = [
    {"type": "function", **convert_to_openai_tool(registered_tool)["function"]}
    for registered_tool in tool_functions.values()
]

INSTRUCTIONS = (   
    "用户要求整数加法或乘法时，分别调用 add 或 multiply。"
    "统计全部模拟实验记录的条数时，调用 count_experiments。"
    "查询平均延迟最低的索引时，调用 get_lowest_avg_latency。"
    "统计工具返回错误或没有可用结果时，明确说明。"
    "解释数据库技术原理，或用户要求根据本地知识库回答时，调用 retrieve。"
    "根据返回片段回答，用 [文件名，文本块 N] 标注依据。片段不能支持的部分说明资料不足。"
    "用户查询模拟实验数据时，先调用 query_by_dataset，再根据 rows 回答。"
    "比较两种索引的延迟时，等待查询结果，用 subtract 计算毫秒差。"
    "缺少所需记录、查询失败或结果为空时，说明原因。"
    "指出实验记录来自模拟数据，结果截断时说明只展示了部分记录。"
    + SUBTRACT_INSTRUCTIONS
)
INSTRUCTIONS += DIAGNOSIS_INSTRUCTIONS


def build_graph(client, max_rounds: int):
    def llm_node(state: AgentState) -> dict:
        rounds = state["rounds"] + 1
        print(f"\n[LLM] 第 {rounds}/{max_rounds} 轮", flush=True)

        try:
            with trace_span("model.finished", node="llm", location="client.responses.create", round=rounds) as model_outcome:
                response = client.responses.create(
                    model="deepseek-flash",
                    instructions=INSTRUCTIONS,
                    input=state["history"],
                    tools=response_tools,
                    tool_choice="auto",
                )
                record_model_result(model_outcome, response)
        except APIError as error:
            return {
                "rounds": rounds,
                "stop_reason": f"API 调用失败：{type(error).__name__}",
            }

        print("响应 ID", response.id)
        print("响应状态", response.status)

        if response.status != "completed":
            return {"rounds": rounds, "stop_reason": "模型响应未完成"}

        calls = [item for item in response.output if item.type == "function_call"]
        updates = {
            "history": state["history"] + list(response.output),
            "rounds": rounds,
            "pending_calls": calls,
        }

        if not calls:
            answer = response.output_text.strip()
            updates["answer"] = answer
            updates["stop_reason"] = "收到最终回答" if answer else "模型未返回文本"
        else:
            if rounds >= max_rounds:
                updates["stop_reason"] = f"达到最大模型调用轮数 {max_rounds}"

        return updates

    def tool_node(state: AgentState) -> dict:
        outputs = []
        for call in state["pending_calls"]:
            with trace_tool(call, state["rounds"], tool_functions) as tool_outcome:
                try:
                    selected_tool = tool_functions.get(call.name)
                    if selected_tool is None:
                        raise ValueError("未知工具")

                    arguments = json.loads(call.arguments)
                    expected_keys = selected_tool.args.keys()
                    if not isinstance(arguments, dict) or arguments.keys() != expected_keys:
                        raise ValueError(f"参数必须包含且仅包含 {', '.join(expected_keys)}")
                    selected_tool.args_schema.model_validate(arguments, strict=True)

                    result = selected_tool.invoke(arguments)
                except (TypeError, ValueError) as error:
                    result = {"error": str(error)}
                    tool_outcome["error_type"] = type(error).__name__

                record_tool_result(tool_outcome, call.name, result)
                outputs.append({
                    "type": "function_call_output",
                    "call_id": call.call_id,
                    "output": json.dumps(result, ensure_ascii=False),
                })

        return {"history": state["history"] + outputs, "pending_calls": []}

    def route_after_llm(state: AgentState) -> str:
        if state["pending_calls"] and not state["stop_reason"]:
            return "tools"
        return "end"

    graph = StateGraph(AgentState)
    graph.add_node("llm", traced_node("llm", llm_node))
    graph.add_node("tools", traced_node("tools", tool_node))
    graph.add_edge(START, "llm")
    graph.add_conditional_edges(
        "llm", route_after_llm, {"tools": "tools", "end": END}
    )
    graph.add_edge("tools", "llm")
    return graph.compile()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("question", nargs="?")
    parser.add_argument("--check-tool", action="store_true")
    parser.add_argument("--max-rounds", type=int, choices=range(1, 6), default=5)
    args = parser.parse_args()

    if args.check_tool:
        books = query_dataset_tool.invoke({"dataset": "Books"})
        print("[Tool]", query_dataset_tool.name, json.dumps(books, ensure_ascii=False))
        latencies = {row["index_name"]: row["latency_ms"] for row in books.get("rows", [])}
        if not {"Demo-A", "Demo-B"} <= latencies.keys():
            raise SystemExit("Books 查询没有返回 Demo-A 和 Demo-B 两条记录。")
        arguments = {"a": latencies["Demo-B"], "b": latencies["Demo-A"]}
        print("[Tool]", subtract_tool.name, "参数", arguments, "结果", subtract_tool.invoke(arguments))
        return

    api_key = os.getenv("DEEPSEEK_API_KEY")
    if not api_key:
        raise SystemExit("请在当前 PowerShell 窗口设置 DEEPSEEK_API_KEY。")

    question = args.question if args.question is not None else input("请输入你的问题：")
    question = question.strip()
    if not question:
        raise SystemExit("请输入非空问题。")

    initial_state: AgentState = {
        "history": [{"role": "user", "content": question}],
        "rounds": 0,
        "pending_calls": [],
        "answer": "",
        "stop_reason": "",
    }

    with OpenAI(
        api_key=api_key,
        base_url="https://api.deepseek.com",
        http_client=DefaultHttpx2Client(trust_env=False),
        max_retries=0,
    ) as client:
        graph = build_graph(client, args.max_rounds)
        final_state = graph.invoke(initial_state)

    print("\n结束原因", final_state["stop_reason"])
    if final_state["answer"]:
        print("最终回答", final_state["answer"])


if __name__ == "__main__":
    main()
