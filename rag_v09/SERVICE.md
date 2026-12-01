# V0.9 服务接入验收

V0.9 复用现有 FastAPI、LangGraph 和 Tracing。安装命令读取项目里实际运行的 V0.8 图与 API，定位检索调用、生成独立的 V0.9 图和入口，再做语法检查。现有版本文件继续使用原有名称。本地工作区缺少 Windows 上的实际 V0.8 入口，因此打包前用接口样例连接实际 FastAPI、LangGraph、BM25 和 Tracing 做了离线验证。应以 Windows 的本地校验结果作为服务接入验收。

Windows 上把 ZIP 解压到 `C:\path\to\DBAgent`，使用已有 `.venv-service`。

```powershell
.\.venv-service\Scripts\python.exe -m rag_v09.install_service
.\.venv-service\Scripts\python.exe -m rag_v09.check_service
```

安装生成 `graph_v06\rag_agent_v09.py` 和 `api_v09\main.py`。离线核验使用模拟的模型响应和实际的 BM25 索引，调用 `POST /chat` 后核对工具返回的前三条证据、最终回答和追踪 request_id。日志写在临时目录，运行结束后清理。安装时如提示旧入口的导入或调用形态不匹配，应先核对提示位置。

离线验收后，如需启动 V0.9 API，用下列独立端口和日志文件。使用真实模型的 `/chat` 请求复用当前窗口已有的 DeepSeek Key。

```powershell
$env:DBAGENT_TRACE_FILE = "logs\traces_v09.jsonl"
.\.venv-service\Scripts\python.exe -m uvicorn api_v09.main:app --host 127.0.0.1 --port 8002
```

可在 [Swagger UI](http://127.0.0.1:8002/docs) 请求 `/chat`。新增的 `retrieval.completed` 事件记录检索器、top_k 和返回数，沿用 V0.8 的请求 ID。V0.9 默认使用本地留出评测选出的 BM25，也可在启动窗口通过 `DBAGENT_RAG_MODE` 切换到 `faiss`、`rrf` 或 `rrf_rerank`。统一返回三个片段。带模型的检索模式使用先前安装的本地模型。

## Windows 留出集与回答核验记录

| 方法 | Hit@1 | Hit@3 | MRR@3 | 多证据题找齐 | P50 / P95（ms） |
|---|---:|---:|---:|---:|---:|
| BGE + FAISS | 14/18 | 16/18 | 0.8241 | 1/4 | 8.596 / 14.906 |
| BM25 | 16/18 | 17/18 | 0.9167 | 3/4 | 0.030 / 0.046 |
| RRF | 15/18 | 17/18 | 0.8889 | 1/4 | 8.898 / 10.599 |
| RRF + 重排 | 16/18 | 17/18 | 0.9167 | 3/4 | 402.339 / 445.332 |

从用户实际运行的模型日志核对了四个回答。test-05 正确引用完整证据，test-15 回答了有依据的部分并标记证据缺口，test-19 和 test-20 都没有编造运行记录。结果为 4/4。独立人工证据复核沿用 `benchmark\test_review.csv`。完整 Windows 原始记录在 `rag_v09\results\holdout`。
