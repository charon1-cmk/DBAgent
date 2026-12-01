import json
import logging
import math
import os
import re
from contextlib import contextmanager
from contextvars import ContextVar
from datetime import datetime, timezone
from functools import wraps
from pathlib import Path
from threading import Lock
from time import perf_counter


TRACE_FILE = Path(
    os.getenv(
        "DBAGENT_TRACE_FILE",
        str(Path(__file__).resolve().parents[1] / "logs" / "traces.jsonl"),
    )
)
_request_id = ContextVar("dbagent_request_id", default=None)
_write_lock = Lock()
_logger = logging.getLogger("uvicorn.error")

_math_tools = {"add", "subtract", "multiply"}
_known_error_codes = {"database_query_failed"}
_token_fields = ("input_tokens", "output_tokens", "total_tokens")


def _safe_label(value, limit=120):
    if not isinstance(value, str):
        return None
    api_key = os.getenv("DEEPSEEK_API_KEY")
    if api_key and api_key in value:
        return "[redacted]"
    if re.search(r"\b(?:sk|ds)-[A-Za-z0-9_-]{8,}", value, re.IGNORECASE):
        return "[redacted]"
    return value[:limit]


def trace_event(event, **fields):
    request_id = _request_id.get()
    if request_id is None:
        return
    record = {
        "timestamp": datetime.now(timezone.utc).isoformat(timespec="milliseconds"),
        "request_id": request_id,
        "event": event,
        **fields,
    }
    try:
        line = json.dumps(record, ensure_ascii=False, allow_nan=False)
        with _write_lock:
            TRACE_FILE.parent.mkdir(parents=True, exist_ok=True)
            with TRACE_FILE.open("a", encoding="utf-8") as handle:
                handle.write(line + "\n")
    except OSError as error:
        _logger.error("trace_write_failed request_id=%s error_type=%s",
                      request_id, type(error).__name__)


@contextmanager
def trace_span(event, **fields):
    started = perf_counter()
    outcome = {"status": "ok"}
    try:
        yield outcome
    except Exception as error:
        outcome.update(status="error", error_type=type(error).__name__)
        raise
    finally:
        trace_event(
            event,
            **fields,
            **outcome,
            duration_ms=round((perf_counter() - started) * 1000, 2),
        )


@contextmanager
def trace_http(request, request_id):
    if request.method != "POST" or request.url.path != "/chat":
        yield {}
        return
    token = _request_id.set(request_id)
    try:
        trace_event("request.started", method="POST", path="/chat")
        with trace_span("request.finished", method="POST", path="/chat") as outcome:
            yield outcome
    finally:
        _request_id.reset(token)


def record_http_status(outcome, status_code):
    outcome["http_status"] = status_code
    if status_code >= 500:
        outcome["status"] = "error"
    elif status_code >= 400:
        outcome["status"] = "rejected"


def traced_node(name, function):
    @wraps(function)
    def run(state):
        round_number = state["rounds"] + (name == "llm")
        with trace_span("node.finished", node=name, round=round_number) as outcome:
            updates = function(state)
            reason = updates.get("stop_reason", "")
            if reason.startswith("达到最大模型调用轮数"):
                outcome["status"] = "round_limit"
            elif reason and reason != "收到最终回答":
                outcome["status"] = "error"
            return updates

    return run


def record_model_result(outcome, response):
    status = getattr(response, "status", None)
    if status in {"completed", "incomplete", "failed", "cancelled", "queued", "in_progress"}:
        outcome["response_status"] = status
    if status != "completed":
        outcome["status"] = "error"
    outcome["response_id"] = _safe_label(getattr(response, "id", None))
    usage = getattr(response, "usage", None)
    counts = {}
    for field in _token_fields:
        value = getattr(usage, field, None)
        if type(value) is int and value >= 0:
            counts[field] = value
    if counts:
        outcome["usage"] = counts


def trace_tool(call, round_number, registered_tools):
    name = call.name if call.name in registered_tools else "unregistered"
    try:
        arguments = json.loads(call.arguments)
    except (TypeError, ValueError):
        arguments = None

    summary = {}
    if isinstance(arguments, dict):
        if name in _math_tools:
            for key in ("a", "b"):
                value = arguments.get(key)
                if type(value) is int and value.bit_length() <= 64:
                    summary[key] = value
        elif name in {"query_by_dataset", "retrieve"}:
            key = "query" if name == "retrieve" else "dataset"
            value = arguments.get(key)
            if isinstance(value, str):
                summary[key] = {"redacted": True, "chars": len(value)}

    return trace_span(
        "tool.finished",
        node="tools",
        location="tool_node",
        round=round_number,
        tool=name,
        call_id=_safe_label(call.call_id),
        arguments=summary,
    )


def record_tool_result(outcome, name, result):
    if isinstance(result, dict):
        if "error" in result:
            outcome["status"] = "error"
            code = result["error"]
            outcome["error_code"] = (
                code if isinstance(code, str) and code in _known_error_codes else "tool_error"
            )
        if result.get("data_origin") == "simulated":
            outcome["data_origin"] = "simulated"
        count = result.get("row_count")
        if type(count) is int:
            outcome["row_count"] = count
    elif name in _math_tools and type(result) is int and result.bit_length() <= 64:
        outcome["result"] = result
    elif name == "retrieve" and isinstance(result, list):
        hits = []
        for rank, chunk in enumerate(result[:10], start=1):
            score = chunk.get("score")
            filename = str(chunk.get("source") or "").replace("\\", "/").rsplit("/", 1)[-1]
            hits.append({
                "rank": rank,
                "filename": _safe_label(filename),
                "chunk_id": chunk.get("chunk_id") if type(chunk.get("chunk_id")) is int else None,
                "score": float(score) if type(score) in {int, float} and math.isfinite(score) else None,
            })
        outcome["retrieved"] = hits
