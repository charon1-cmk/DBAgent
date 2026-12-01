import json
import os

from openai import DefaultHttpx2Client, OpenAI

from add_tool import add, multiply, subtract


tool_functions = {
    "add": add,
    "subtract": subtract,
    "multiply": multiply,
}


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


parameters = {
    "type": "object",
    "properties": {
        "a": {"type": "integer"},
        "b": {"type": "integer"},
    },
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

model = "deepseek-flash"
question = input("请输入你的问题：")
client = OpenAI(
    api_key=os.environ["DEEPSEEK_API_KEY"],
    base_url="https://api.deepseek.com",
    http_client=DefaultHttpx2Client(trust_env=False),
)

print("发送问题", question, flush=True)
response = client.responses.create(
    model=model,
    instructions="对两个整数的加法、减法或乘法计算，使用对应的工具。其他问题直接回答。",
    input=question,
    tools=tools,
    tool_choice="auto",
)

print("响应 ID", response.id)
print("响应状态", response.status)

tool_outputs = []
for item in response.output:
    if item.type == "function_call":
        print("工具名称", item.name)
        print("调用 ID", item.call_id)
        print("工具参数", item.arguments)
        try:
            result = execute_tool(item.name, item.arguments)
        except ValueError as error:
            print("工具执行失败", error)
            output = f"工具执行失败：{error}"
        else:
            print("本地计算结果", item.name, result)
            output = str(result)

        tool_outputs.append({
            "type": "function_call_output",
            "call_id": item.call_id,
            "output": output,
        })
        print("准备回传", item.call_id, output)

if tool_outputs:
    followup_input = [{"role": "user", "content": question}]
    followup_input.extend(response.output)
    followup_input.extend(tool_outputs)

    final_response = client.responses.create(
        model=model,
        instructions="根据工具结果回答原问题并用中文写出算式。",
        input=followup_input,
        tools=tools,
        tool_choice="none",
    )
    print("最终响应 ID", final_response.id)
    print("最终响应状态", final_response.status)
else:
    final_response = response

if final_response.output_text:
    print("模型回答", final_response.output_text)
