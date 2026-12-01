import json
import os

from openai import APIError, DefaultHttpx2Client, OpenAI

from add_tool import add, multiply, subtract


MODEL = "deepseek-flash"
MAX_ROUNDS = 5
INSTRUCTIONS = (
    "对两个整数的加法、减法和乘法，使用对应工具。"
    "如果后一步依赖前一步的结果，收到前一步的工具结果后，再请求后一步。"
    "所有步骤完成后，用中文给出算式和答案。工具失败时可以更正参数，"
    "无法继续时说明原因。其他问题直接回答。"
)

tool_functions = {
    "add": add,
    "subtract": subtract,
    "multiply": multiply,
}

parameters = {
    "type": "object",
    "properties": {"a": {"type": "integer"}, "b": {"type": "integer"}},
    "required": ["a", "b"],
    "additionalProperties": False,
}

tool_descriptions = {
    "add": "返回 a 加 b 的结果。",
    "subtract": "返回 a 减 b 的结果。a 是被减数，b 是减数。",
    "multiply": "返回 a 乘 b 的结果。",
}

tools = []
for name, description in tool_descriptions.items():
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
    if not isinstance(arguments, dict) or set(arguments) != {"a", "b"}:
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
                output = str(execute_tool(call.name, call.arguments))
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
