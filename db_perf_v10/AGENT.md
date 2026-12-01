# V1.0 第三阶段服务接入

V1.0 从本地 V0.9 入口生成 `graph_v06/rag_agent_v10.py` 与 `api_v10/main.py`。五个 LangChain 诊断工具加入同一个工具注册表，继续使用已有 FastAPI、LangGraph 和 Tracing 链路。服务端通过 `DBAGENT_DIAG_RUN_ID` 选择当前的 SQLite 实验运行，模型仅接收结构化的规模、方案、区间和测量次数参数。

## 首先验证本地接入

在 `C:\path\to\DBAgent` 解压阶段 ZIP，运行：

```powershell
.\.venv-service\Scripts\python.exe -m db_perf_v10.install_agent
.\.venv-service\Scripts\python.exe -m db_perf_v10.check_agent --run-id 20261130T111321924982Z --size 1000000
```

离线验证以真实 SQLite 和 BM25 为后端，使用模拟模型响应触发工具并回收结果。它验证五个诊断工具及原有工具的注册、实际比较结果、请求追踪和 RAG 回归。包在工作区以接口样例做过连通测试。Windows 的实际 V0.9 API 和图源码由本地安装检查验证。

## 真实模型请求

在已有 DeepSeek Key 的 PowerShell 窗口启动 V1.0，复用原来的服务依赖：

```powershell
$env:DBAGENT_DIAG_RUN_ID = "20261130T111321924982Z"
$env:DBAGENT_TRACE_FILE = "logs\traces_v10.jsonl"
.\.venv-service\Scripts\python.exe -m uvicorn api_v10.main:app --host 127.0.0.1 --port 8003
```

在 `http://127.0.0.1:8003/docs` 的 `POST /chat` 发一条请求：

```json
{"question":"请实测 100 万行 SQLite 实验库中 customer_bucket 在 [0,1000) 时有无索引的性能。比较执行计划，核对结果一致性，并用 P50 和 P95 给出诊断，附上证据编号。"}
```

调用成功时，追踪中会有 `diagnosis.completed`。用 API 回传的 `request_id` 查找该事件。报告中的 `evidence_id` 可以对应执行计划、实测耗时与结果一致性。模型报告需区分合成数据、已观察结论和待验证的解释。在此阶段，所有实际计时来自 SQLite 查询。
