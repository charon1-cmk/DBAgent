# DBAgent V1.2

DBAgent 是面向数据库场景的 Agent 项目。它可以检索数据库知识、分析 SQLite 模拟实验记录，并在隔离的合成订单库上执行查询计划检查和性能对照。V1.2 提供统一的本地启动入口与三个可演示场景。

## 架构

```mermaid
flowchart TD
    UI[Streamlit] -->|POST /chat| API[FastAPI]
    API --> Graph[LangGraph]
    Graph -->|请求工具或生成回答| Model[DeepSeek]
    Graph --> Tools[Python 工具]
    Tools --> Retrieval[数据库知识库]
    Tools --> SQLite[模拟实验库与性能测试库]
    Graph --> Trace[JSONL 追踪]
    UI -->|按请求 ID 读取证据| API
    API --> Trace
```

FastAPI 复用 V1.0 的请求校验、模型初始化和 LangGraph。Python 执行模型选中的工具，再把结果交回图中的模型节点。界面先取回答，再用同一个 `request_id` 获取工具调用和诊断证据。性能表读取诊断事件中的结构化计时，Agent 总耗时则来自 `/chat`。

技术栈包括 Python 3.13、DeepSeek、OpenAI SDK、LangChain、LangGraph、FastAPI、Pydantic、Uvicorn、Streamlit 和 SQLite。检索默认使用 V0.9 实验中的 BM25，已有 BGE + FAISS、RRF 和重排实现供对比实验复现。

## Windows 启动

在完整项目的根目录执行以下命令。使用交付补丁时，先将补丁解压至既有项目目录。使用完整仓库时，在克隆目录执行。下面使用 Windows 的 Python 3.13 启动器创建独立环境，并安装依赖。

```powershell
py -3.13 -m venv .venv-v12
.\.venv-v12\Scripts\python.exe -m pip install -r .\requirements.txt
.\.venv-v12\Scripts\python.exe -m pip check
```

随后生成两类本地数据。已有 `experiments.db` 时保留原库。新环境使用 `init_demo_db.py` 提供的模拟种子，并指定输出为 Agent 读取的 `experiments.db`。种子保证 Books 展示数据可重建，历史评测仍以原模拟库及归档为准。SQLite 性能诊断另用独立的合成订单库，已有 100 万行对照运行时可以跳过生成实验库。

```powershell
if (-not (Test-Path -LiteralPath .\experiments.db)) {
    .\.venv-v12\Scripts\python.exe -c "import init_demo_db as seed; from pathlib import Path; seed.DATABASE_PATH = Path('experiments.db').resolve(); seed.create_demo_database()"
    if ($LASTEXITCODE -ne 0) { throw '模拟数据库生成失败。' }
}
.\.venv-v12\Scripts\python.exe -m db_perf_v10.run_experiment --sizes 1000000
```

记下实验脚本输出的运行目录名。已有当前会话的 `DEEPSEEK_API_KEY` 时，可以跳过输入密钥的命令。

```powershell
$env:DEEPSEEK_API_KEY = [System.Net.NetworkCredential]::new('', (Read-Host 'DeepSeek API Key' -AsSecureString)).Password
.\scripts\start.ps1 -RunId '<运行目录名>'
```

打开 `http://127.0.0.1:8501`。FastAPI 文档在 `http://127.0.0.1:8003/docs`。脚本默认在本机启动两个进程，Ctrl+C 可结束。通过 `-ApiPort` 和 `-UiPort` 可指定其他端口，通过 `-PythonPath` 可使用已有兼容环境中的 Python。环境变量示例见 `.env.example`，在 PowerShell 会话中配置。密钥由 FastAPI 进程使用。首次运行非 BM25 的检索模式时，按 V0.9 文档准备对应模型文件。

如 Windows 拦截 `.ps1`，在设置好密钥的项目终端启动 FastAPI，并保留该窗口。

```powershell
$env:DBAGENT_DIAG_RUN_ID = '<运行目录名>'
$env:DBAGENT_TRACE_FILE = 'logs\traces_v12.jsonl'
.\.venv-v12\Scripts\python.exe -m uvicorn api_v12.main:app --host 127.0.0.1 --port 8003 --no-proxy-headers
```

在另一个项目终端启动界面。

```powershell
$env:DBAGENT_API_URL = 'http://127.0.0.1:8003'
.\.venv-v12\Scripts\python.exe -m streamlit run streamlit_app.py --server.address 127.0.0.1 --server.port 8501 --server.headless true --browser.gatherUsageStats false
```

## 三个演示场景

| 场景 | 问题 | 核对内容 |
|---|---|---|
| 知识问答 | PostgreSQL 的分区裁剪如何跳过无关分区？ | `retrieve`，引用 `postgres_partition_pruning.md` 的相关文本块 |
| 模拟实验分析 | 查 Books 的 Demo-A 和 Demo-B 延迟并计算差值 | `query_by_dataset` → `subtract`。原模拟记录为 8 ms、13 ms，差值 5 ms |
| SQLite 性能诊断 | 对比 100 万行合成数据上 `[0,1000)` 区间有无索引的性能 | `compare_performance`，匹配 100,000 行，核对结果一致性、查询计划、P50、P95 和证据编号 |

界面提供提交中的加载状态、输入错误、连接失败和模型超时提示。追踪暂不可用时，已收到的回答仍可查看。每次诊断的延迟以当次测量为准。

## 评测与局限

| 来源 | 已验证结果 |
|---|---|
| V0.8 自动评测 | 40 道题中，真实服务请求自动检查 35/36 通过，离线边界 4/4 通过。原 `joint-008` 因额外调用 `subtract` 失败 |
| V0.9 BM25 留出集 | 可回答题 Hit@3 为 17/18，MRR@3 为 0.9167。4 道多证据题有 3 道找齐。另有 2 道资料不足题 |
| V1.0 实测验收 | 100 万行、10% 选择率的原线上请求中，扫描 P50/P95 为 46.8150/51.8885 ms，索引方案为 68.3290/74.2772 ms。两个聚合结果一致 |
| V1.0 回归 | 复核 15 组历史规模与选择率组合，16 项异常与恢复检查通过，复现 40 个原始评测判定 |

相关记录见 [V0.9 留出集报告](rag_v09/HOLDOUT.md)。V1.0 验收原件位于本机 `db_perf_v10/phase4/REPORT.md`，其中包含本机路径。合成数据上的 SQLite 计时受机器、缓存和工作负载影响。五次正式采样时，本项目所用的最近秩 P95 等于最大样本。

V0.8 最初有 35 道最终回答待人工复核，已知完成 `joint-001`。剩余以本机 `manual_review_results.json` 为准。V0.9 留出集的证据标注仍待独立人工复核。异常注入和固定模型回归用于验证工程链路，模型回答质量仍需结合真实模型与人工抽查评估。

## 回归与发布

```powershell
.\.venv-v12\Scripts\python.exe -m unittest discover -s tests -v
```

脚本使用固定模型响应、临时合成数据和实际业务函数检查 API、工具和界面。测试需要原项目的 Books 模拟记录及 V0.9 知识库。测试使用的临时追踪与基准库会单独创建。真实模型验收可在页面依次提交三个预设，并用 `logs/traces_v12.jsonl` 按请求 ID 核对。V1.2 与旧版本的 trace 路径分开。

交付验证中，Linux 上的 5 项回归测试通过，三个 Streamlit 场景通过真实本机 HTTP 测试。该组测试使用固定模型响应，并为缺失的旧工具文件提供临时适配。在完整 Windows 项目上，使用两个终端启动服务并完成三个真实模型演示。`.ps1` 一键入口的实机验证受本机执行策略限制。

公开仓库提交前检查暂存区和 Git 历史中的凭据、个人路径、完整请求追踪与原始模型输出。`.gitignore` 仅对未被 Git 跟踪的文件生效。历史报告保存在本机，公开展示时可引用验收结果表及脱敏证据。若已提交真实凭据，先撤销或轮换密钥。

## 文件结构与面试学习顺序

| 文件或目录 | 职责 | 练习问题 |
|---|---|---|
| `scripts/start.ps1`、`requirements.txt`、`.env.example` | 启动两个本机服务，声明依赖和环境参数 | 两个服务分别需要哪些环境变量？ |
| `streamlit_app.py` | 场景表单、HTTP 请求与结果展示 | 修改选项时为什么无需再次触发工具？ |
| `api_v12/main.py`、`api_v12/evidence.py` | 复用原 API，按请求 ID 投影近期追踪 | 怎样核实工具链和答案来自同一次请求？ |
| `api_v10/main.py`、`graph_v06/rag_agent_v10.py` | 请求校验、客户端生命周期、模型与工具路由 | Python 执行工具后，模型为什么还要再调用一轮？ |
| `rag_v09/`、`evaluation_v08/`、`tracing_v08/` | 检索、历史评测和结构化追踪 | Hit@3 与多证据覆盖率各自回答什么问题？ |
| `db_perf_v10/diagnose.py`、`db_perf_v10/phase4/` | 受控查询、原始实验与验收报告 | 为什么计划中出现 `SEARCH ... USING INDEX` 时延迟仍可能更高？ |
| `tests/test_delivery_v12.py` | 三个场景及接口回归 | 固定模型响应测到了哪些行为？ |
