import json
import logging
import os
from contextlib import asynccontextmanager
from time import perf_counter
from uuid import uuid4

from fastapi import FastAPI, HTTPException, Request, Response
from openai import DefaultHttpx2Client, OpenAI
from pydantic import BaseModel, ConfigDict, Field

from tracing_v08.trace import record_http_status, trace_event, trace_http
from graph_v06.rag_agent_v08 import AgentState, build_graph, response_tools


logger = logging.getLogger("uvicorn.error")


class ChatRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    question: str = Field(strict=True, min_length=1, max_length=2000)


class Source(BaseModel):
    filename: str
    chunk_id: int
    url: str | None


class ChatResponse(BaseModel):
    request_id: str
    status: str
    answer: str | None
    rounds: int
    elapsed_ms: float
    stop_reason: str
    sources: list[Source]
    data_origin: str | None


@asynccontextmanager
async def lifespan(app: FastAPI):
    app.state.graph = None
    api_key = os.getenv("DEEPSEEK_API_KEY")

    if not api_key:
        yield
        return

    with OpenAI(
        api_key=api_key,
        base_url="https://api.deepseek.com",
        http_client=DefaultHttpx2Client(trust_env=False),
        timeout=30.0,
        max_retries=0,
    ) as client:
        app.state.graph = build_graph(client, max_rounds=5)
        yield


app = FastAPI(title="DBAgent API", version="0.8", lifespan=lifespan)


@app.middleware("http")
async def add_request_id(request: Request, call_next):
    request.state.request_id = str(uuid4())
    with trace_http(request, request.state.request_id) as request_outcome:
        response = await call_next(request)
        record_http_status(request_outcome, response.status_code)
    response.headers["X-Request-ID"] = request.state.request_id
    return response


@app.get("/version")
def version():
    return {"version": "0.8"}


@app.get("/health")
def health(request: Request):
    return {
        "status": "ok",
        "chat_ready": request.app.state.graph is not None,
        "request_id": request.state.request_id,
    }
class ToolInfo(BaseModel):
    name: str
    description: str
    parameters: dict


@app.get("/tools", response_model=list[ToolInfo])
def list_tools():
    return response_tools
def run_agent(graph, question: str) -> AgentState:
    initial_state: AgentState = {
        "history": [{"role": "user", "content": question}],
        "rounds": 0,
        "pending_calls": [],
        "answer": "",
        "stop_reason": "",
    }
    return graph.invoke(initial_state)


def read_tool_metadata(history: list):
    sources = {}
    data_origin = None
    had_tool_error = False

    for item in history:
        if not isinstance(item, dict) or item.get("type") != "function_call_output":
            continue

        result = json.loads(item["output"])

        if isinstance(result, list):
            # V0.6 中返回列表的工具是 retrieve。
            for chunk in result:
                source = Source(
                    filename=chunk["source"],
                    chunk_id=chunk["chunk_id"],
                    url=chunk["source_url"],
                )
                sources[(source.filename, source.chunk_id)] = source

        elif isinstance(result, dict):
            if result.get("data_origin") == "simulated":
                data_origin = "simulated"
            if "error" in result:
                had_tool_error = True

    return list(sources.values()), data_origin, had_tool_error


@app.post("/chat", response_model=ChatResponse)
def chat(body: ChatRequest, request: Request, response: Response) -> ChatResponse:
    graph = request.app.state.graph
    if graph is None:
        raise HTTPException(status_code=503, detail="对话服务尚未配置 API Key。")

    started = perf_counter()

    try:
        state = run_agent(graph, body.question)
        sources, data_origin, had_tool_error = read_tool_metadata(state["history"])
    except Exception as error:
        trace_event("agent.error", location="api.chat", status="error",
                    error_type=type(error).__name__)
        logger.error(
            "chat_failed request_id=%s error_type=%s",
            request.state.request_id,
            type(error).__name__,
        )
        raise HTTPException(
            status_code=500, detail="Agent 执行失败，请根据请求 ID 检查服务日志。"
        ) from error

    reason = state["stop_reason"]

    if reason.endswith("APITimeoutError"):
        status = "timeout"
        response.status_code = 504
    elif reason.startswith("达到最大模型调用轮数"):
        status = "round_limit"
    elif reason != "收到最终回答":
        status = "model_error"
        response.status_code = 502
    elif had_tool_error:
        status = "tool_error"
    else:
        status = "completed"

    trace_event("agent.finished", location="api.chat", status=status,
                rounds=state["rounds"],
                duration_ms=round((perf_counter() - started) * 1000, 2))
    return ChatResponse(
        request_id=request.state.request_id,
        status=status,
        answer=state["answer"] or None,
        rounds=state["rounds"],
        elapsed_ms=round((perf_counter() - started) * 1000, 2),
        stop_reason=reason,
        sources=sources,
        data_origin=data_origin,
    )