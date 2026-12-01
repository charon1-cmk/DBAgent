import json
import os
import sqlite3

from openai import APIError, DefaultHttpx2Client, OpenAI

from add_tool import add, multiply, subtract
from experiments_db import count_experiments, get_lowest_avg_latency, query_by_dataset
from rag_v05.rag_retrieve import retrieve


MODEL = "deepseek-flash"
MAX_ROUNDS = 5
MAX_QUERY_ROWS = 20
INSTRUCTIONS = (
    "对两个整数的加法、减法和乘法，使用对应工具。"
    "如果后一步依赖前一步的结果，收到前一步的工具结果后，再请求后一步。"
    "所有步骤完成后，用中文给出算式和答案。工具失败时可以更正参数，"
    "无法继续时说明原因。查询某个数据集的实验记录时使用 query_by_dataset，"
    "根据工具返回的模拟数据回答。没有匹配记录时明确说明，查询失败时告知用户。"
    "如果结果被截断，说明只展示了部分记录。计算两条记录的延迟差时，先查询，再用 subtract。"
    "统计数据库中全部实验记录的条数时，使用 count_experiments。"
    "查询平均延迟最低的索引时，使用 get_lowest_avg_latency。"
    "如果该工具的 result 为 null，说明目前没有可供统计的实验记录。"
    "解释 B+Tree、Learned Index、LSM-Tree 或范围查询等数据库技术原理时，使用 retrieve 查本地知识库。"
    "用户指定按知识库资料回答时，也使用 retrieve。"
    "根据检索到的片段回答，并用 [文件名，文本块 N] 标注依据。"
    "片段无法支持结论时，说明资料不足。模拟实验数值以 SQLite 查询结果为准。"
    "其他问题直接回答。"
)

tool_functions = {
    "add": add,
    "subtract": subtract,
    "multiply": multiply,
    "query_by_dataset": query_by_dataset,
    "count_experiments": count_experiments,
    "get_lowest_avg_latency": get_lowest_avg_latency,
    "retrieve": retrieve,
}

arithmetic_parameters = {
    "type": "object",
    "properties": {"a": {"type": "integer"}, "b": {"type": "integer"}},
    "required": ["a", "b"],
    "additionalProperties": False,
}

no_parameters = {"type": "object", "properties": {}, "additionalProperties": False}

retrieval_parameters = {
    "type": "object",
    "properties": {"query": {"type": "string", "description": "要在文档中检索的问题"}},
    "required": ["query"],
    "additionalProperties": False,
}

database_parameters = {
    "query_by_dataset": {
        "type": "object",
        "properties": {"dataset": {"type": "string", "description": "数据集名称，例如 Books"}},
        "required": ["dataset"],
        "additionalProperties": False,
    },
    "count_experiments": no_parameters,
    "get_lowest_avg_latency": no_parameters,
}

tool_descriptions = {
    "add": "返回 a 加 b 的结果。",
    "subtract": "返回 a 减 b 的结果。a 是被减数，b 是减数。",
    "multiply": "返回 a 乘 b 的结果。",
    "query_by_dataset": "按数据集名称查询 SQLite 中的模拟实验记录，返回索引名、延迟和记录数。",
    "count_experiments": "统计 SQLite 中全部模拟实验记录的条数，返回总数。",
    "get_lowest_avg_latency": "对全部模拟实验记录按索引求平均延迟，返回平均延迟最低的索引和毫秒数。",
    "retrieve": "检索本地数据库技术文档，返回相关文本块、文件名、来源链接和相似度。",
}

tools = []
for name, description in tool_descriptions.items():
    parameters = retrieval_parameters if name == "retrieve" else database_parameters.get(name, arithmetic_parameters)
    tools.append({
        "type": "function",
        "name": name,
        "description": description,
        "parameters": parameters,
    })


def execute_tool(name, arguments_json):
    function = tool_functions.get(name)
    if function is None:
        raise ValueError(f"工具不存在：{name}")

    arguments = json.loads(arguments_json)
    if not isinstance(arguments, dict):
        raise ValueError("工具参数必须是 JSON 对象")

    if name == "retrieve":
        if set(arguments) != {"query"}:
            raise ValueError("检索工具参数必须只包含 query")
        try:
            return function(arguments["query"], top_k=2)
        except OSError as error:
            raise ValueError("无法读取本地知识库或模型缓存。") from error

    if name in database_parameters:
        try:
            if name in {"count_experiments", "get_lowest_avg_latency"}:
                if arguments:
                    raise ValueError("无参数工具的参数必须是空对象 {}")
                result = function()
                if name == "count_experiments":
                    return {"data_origin": "simulated", "row_count": result}
                if result is None:
                    return {"data_origin": "simulated", "result": None}
                index_name, avg_latency_ms = result
                return {
                    "data_origin": "simulated",
                    "result": {"index_name": index_name, "avg_latency_ms": avg_latency_ms},
                }

            if set(arguments) != {"dataset"}:
                raise ValueError("查询工具参数必须只包含 dataset")
            dataset = arguments["dataset"]
            rows = function(dataset)
        except sqlite3.Error as error:
            print("数据库异常", type(error).__name__, error)
            return {"error": "database_query_failed", "message": "无法读取实验数据库。"}

        result_rows = []
        for experiment_id, index_name, row_dataset, latency_ms, records in rows[:MAX_QUERY_ROWS]:
            result_rows.append({
                "id": experiment_id,
                "index_name": index_name,
                "dataset": row_dataset,
                "latency_ms": latency_ms,
                "records": records,
            })

        return {
            "data_origin": "simulated",
            "dataset": dataset.strip(),
            "row_count": len(rows),
            "truncated": len(rows) > MAX_QUERY_ROWS,
            "rows": result_rows,
        }

    if set(arguments) != {"a", "b"}:
        raise ValueError("工具参数必须只包含 a 和 b")

    a = arguments["a"]
    b = arguments["b"]
    if type(a) is not int or type(b) is not int:
        raise ValueError("a 和 b 必须是整数")

    return function(a, b)


def run_agent(client, question):
    history = [{"role": "user", "content": question}]
    seen_call_ids = set()

    for round_number in range(1, MAX_ROUNDS + 1):
        print(f"\n第 {round_number}/{MAX_ROUNDS} 轮", flush=True)
        try:
            response = client.responses.create(
                model=MODEL,
                instructions=INSTRUCTIONS,
                input=history,
                tools=tools,
                tool_choice="auto",
            )
        except APIError as error:
            status_code = getattr(error, "status_code", None)
            print("API 调用失败", type(error).__name__, status_code or "")
            return

        answer = response.output_text.strip()
        print("响应 ID", response.id)
        print("响应状态", response.status)
        print("模型响应", answer or "（本轮无文本）")
        if response.status != "completed":
            print("模型响应未完成，本次运行结束。")
            return

        tool_calls = [item for item in response.output if item.type == "function_call"]
        if not tool_calls:
            if not answer:
                print("本轮没有最终回答，也没有工具请求。")
            return

        call_ids = {call.call_id for call in tool_calls}
        if not all(call_ids) or len(call_ids) != len(tool_calls) or call_ids & seen_call_ids:
            print("工具调用 ID 缺失或重复，本次运行结束。")
            return
        seen_call_ids.update(call_ids)

        history.extend(response.output)
        for call in tool_calls:
            print("工具名称", call.name)
            print("工具参数", call.arguments)
            print("调用 ID", call.call_id)

            if round_number == MAX_ROUNDS:
                print("执行结果", "达到轮数上限，无法再回传。")
                continue

            try:
                result = execute_tool(call.name, call.arguments)
                output = json.dumps(result, ensure_ascii=False)
            except (TypeError, ValueError) as error:
                output = f"工具执行失败：{error}"

            print("执行结果", output)
            history.append({
                "type": "function_call_output",
                "call_id": call.call_id,
                "output": output,
            })

    print(f"达到最大 {MAX_ROUNDS} 轮，未收到最终回答。")


if __name__ == "__main__":
    api_key = os.getenv("DEEPSEEK_API_KEY")
    if not api_key:
        raise SystemExit("请在当前 PowerShell 窗口设置 DEEPSEEK_API_KEY。")

    question = input("请输入你的问题：")
    with OpenAI(
        api_key=api_key,
        base_url="https://api.deepseek.com",
        http_client=DefaultHttpx2Client(trust_env=False),
        max_retries=0,
    ) as client:
        run_agent(client, question)
