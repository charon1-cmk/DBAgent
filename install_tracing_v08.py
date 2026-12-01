from pathlib import Path
from textwrap import indent


def replace_once(source, old, new):
    if source.count(old) != 1:
        raise ValueError(f"找不到唯一的安装位置：{old.splitlines()[0].strip()}")
    return source.replace(old, new, 1)


def instrument_graph(source):
    source = replace_once(
        source,
        "from experiments_db import query_by_dataset\n",
        "from experiments_db import query_by_dataset\n"
        "from tracing_v08.trace import (\n"
        "    record_model_result, record_tool_result, trace_event, trace_span,\n"
        "    trace_tool, traced_node,\n"
        ")\n",
    )

    model_call_start = "            response = client.responses.create(\n"
    model_call_end = "\n        except APIError as error:"
    start = source.index(model_call_start)
    end = source.index(model_call_end, start)
    source = (
        source[:start]
        + '            with trace_span("model.finished", node="llm", '
        + 'location="client.responses.create", round=rounds) as model_outcome:\n'
        + indent(source[start:end], "    ")
        + "\n                record_model_result(model_outcome, response)"
        + source[end:]
    )

    tool_loop = '        for call in state["pending_calls"]:\n'
    start = source.index(tool_loop) + len(tool_loop)
    end = source.index('\n        return {"history":', start)
    body = source[start:end]
    body = replace_once(
        body,
        '                result = {"error": str(error)}\n',
        '                result = {"error": str(error)}\n'
        '                tool_outcome["error_type"] = type(error).__name__\n',
    )
    body = replace_once(
        body,
        "            outputs.append({\n",
        "            record_tool_result(tool_outcome, call.name, result)\n"
        "            outputs.append({\n",
    )
    body = body.replace('            print("[Tool]", call.name, call.arguments, "结果", result)\n', "")
    body = body.replace('            print("调用 ID", call.call_id)\n', "")
    source = (
        source[:start]
        + '            with trace_tool(call, state["rounds"], tool_functions) as tool_outcome:\n'
        + indent(body, "    ")
        + source[end:]
    )
    source = source.replace('            print("请求的工具", [call.name for call in calls])\n', "")
    source = source.replace(
        '        print("数据库异常", type(error).__name__, error)\n',
        '        trace_event("tool.exception", node="tools", tool="query_by_dataset",\n'
        '                    location="experiments_db.query_by_dataset", status="error",\n'
        '                    error_type=type(error).__name__)\n',
    )
    for name, function in (("llm", "llm_node"), ("tools", "tool_node")):
        source = replace_once(
            source,
            f'    graph.add_node("{name}", {function})',
            f'    graph.add_node("{name}", traced_node("{name}", {function}))',
        )
    return source


def instrument_api(source):
    source = replace_once(
        source,
        "from graph_v06.rag_agent import ",
        "from tracing_v08.trace import record_http_status, trace_event, trace_http\n"
        "from graph_v06.rag_agent_v08 import ",
    )
    source = replace_once(
        source,
        "    response = await call_next(request)\n",
        "    with trace_http(request, request.state.request_id) as request_outcome:\n"
        "        response = await call_next(request)\n"
        "        record_http_status(request_outcome, response.status_code)\n",
    )
    source = replace_once(
        source,
        "    except Exception as error:\n",
        "    except Exception as error:\n"
        '        trace_event("agent.error", location="api.chat", status="error",\n'
        '                    error_type=type(error).__name__)\n',
    )
    source = replace_once(
        source,
        "    return ChatResponse(\n",
        '    trace_event("agent.finished", location="api.chat", status=status,\n'
        '                rounds=state["rounds"],\n'
        '                duration_ms=round((perf_counter() - started) * 1000, 2))\n'
        "    return ChatResponse(\n",
    )
    return source.replace('version="0.7"', 'version="0.8"', 1).replace(
        'return {"version": "0.7"}', 'return {"version": "0.8"}', 1
    )


def main():
    root = Path(__file__).resolve().parent
    inputs = (
        (root / "graph_v06/rag_agent.py", root / "graph_v06/rag_agent_v08.py", instrument_graph),
        (root / "api_v07/main.py", root / "api_v08/main.py", instrument_api),
    )
    outputs = []
    try:
        for source_path, target_path, instrument in inputs:
            updated = instrument(source_path.read_text(encoding="utf-8-sig"))
            compile(updated, str(target_path), "exec")
            if target_path.exists() and target_path.read_text(encoding="utf-8-sig") != updated:
                raise ValueError(f"已有不同内容的目标文件：{target_path.relative_to(root)}")
            outputs.append((target_path, updated))
    except (OSError, ValueError, SyntaxError) as error:
        raise SystemExit(f"V0.8 安装检查未通过：{error}") from error

    for path, updated in outputs:
        if not path.exists():
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(updated, encoding="utf-8")
        print("V0.8 文件", path.relative_to(root))


if __name__ == "__main__":
    main()
