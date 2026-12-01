import os

from openai import DefaultHttpx2Client, OpenAI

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

question = input("请输入你的问题：")
client = OpenAI(
    api_key=os.environ["DEEPSEEK_API_KEY"],
    base_url="https://api.deepseek.com",
    http_client=DefaultHttpx2Client(trust_env=False),
)

print("发送问题", question, flush=True)
response = client.responses.create(
    model="deepseek-flash",
    instructions="对两个整数的加法、减法或乘法计算，使用对应的工具。其他问题直接回答。",
    input=question,
    tools=tools,
    tool_choice="auto",
)

print("响应 ID", response.id)
print("响应状态", response.status)

for item in response.output:
    if item.type == "function_call":
        print("工具名称", item.name)
        print("调用 ID", item.call_id)
        print("工具参数", item.arguments)

if response.output_text:
    print("模型回答", response.output_text)
