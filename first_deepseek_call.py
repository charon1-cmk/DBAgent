import os

from openai import DefaultHttpx2Client, OpenAI

model = "deepseek-flash"
question = input("请输入你的问题：")

client = OpenAI(
    api_key=os.environ["DEEPSEEK_API_KEY"],
    base_url="https://api.deepseek.com",
    http_client=DefaultHttpx2Client(trust_env=False),
)

print("请求模型", model, flush=True)
print("发送问题", question, flush=True)

response = client.responses.create(model=model, input=question)

print("响应 ID", response.id)
print("响应状态", response.status)
print("模型回答", response.output_text)
