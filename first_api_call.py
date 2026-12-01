from openai import OpenAI

model = "gpt-6.2-astra"
question = "请用一句中文解释数据库索引的作用。"
client = OpenAI()

print("请求模型", model, flush=True)
print("发送问题", question, flush=True)

response = client.responses.create(model=model, input=question)
answer = response.output_text

print("响应 ID", response.id)
print("响应状态", response.status)
print("模型回答", answer)
