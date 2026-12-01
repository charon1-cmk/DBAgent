"""Local UI for the DBAgent delivery API."""

import os
from urllib.parse import urlsplit
from uuid import UUID

import httpx
import streamlit as st


SCENARIOS = {
    "知识问答": "请先检索本地知识库，解释 PostgreSQL 的分区裁剪如何跳过无关分区，并注明引用的文本块。",
    "模拟实验分析": "请查询 Books 的 Demo-A 和 Demo-B 模拟延迟，再用减法工具计算 Demo-B 慢多少毫秒。",
    "SQLite 性能诊断": (
        "请实测 100 万行合成订单中 customer_bucket 在 [0,1000) 时有无索引的性能，各测量 5 次。"
        "比较执行计划、P50 和 P95，核对结果一致性，并附上证据编号。"
    ),
}
STATUS = {
    "completed": "已完成",
    "tool_error": "工具执行异常",
    "round_limit": "已达到模型调用轮数上限",
    "timeout": "模型调用超时",
    "model_error": "模型处理失败",
}
HTTP_ERRORS = {
    401: "模型认证失败，请检查后端凭据。",
    422: "问题或参数无效，请修改后重试。",
    429: "服务暂时限流，请稍后重试。",
    503: "对话服务尚未就绪，请检查后端配置。",
}


def local_api_url():
    url = os.getenv("DBAGENT_API_URL", "http://127.0.0.1:8003").rstrip("/")
    parsed = urlsplit(url)
    if (
        parsed.scheme != "http" or parsed.hostname not in {"127.0.0.1", "localhost", "::1"}
        or parsed.username or parsed.password or parsed.path or parsed.query or parsed.fragment
    ):
        raise ValueError("请将 DBAGENT_API_URL 设置为本机 FastAPI 地址。")
    return url


def fetch(question):
    result = {"chat": None, "evidence": None, "error": None, "notice": None, "request_id": None}
    try:
        url = local_api_url()
        with httpx.Client(base_url=url, trust_env=False, timeout=httpx.Timeout(210, connect=2)) as client:
            response = client.post("/chat", json={"question": question})
            request_id = response.headers.get("X-Request-ID")
            result["request_id"] = request_id
            try:
                body = response.json()
            except ValueError:
                body = None
            if isinstance(body, dict) and {"status", "answer", "sources", "elapsed_ms", "rounds"} <= body.keys():
                result["chat"] = body
                request_id = request_id or body.get("request_id")
                result["request_id"] = request_id
            elif response.is_error:
                result["error"] = HTTP_ERRORS.get(response.status_code, f"后端请求失败（HTTP {response.status_code}）。")
            else:
                result["error"] = "对话服务返回了无法识别的响应。"

            if result["chat"] is not None:
                try:
                    clean_id = UUID(str(request_id))
                    response = client.get(f"/requests/{clean_id}/evidence", timeout=5)
                    response.raise_for_status()
                    evidence = response.json()
                    if not isinstance(evidence, dict) or evidence.get("request_id") != str(clean_id):
                        raise ValueError("证据与请求不匹配。")
                    result["evidence"] = evidence
                except (ValueError, httpx.HTTPError):
                    result["notice"] = "本次请求的追踪证据暂不可用。"
    except httpx.TimeoutException:
        result["error"] = "等待响应超时。请检查后端状态后再提交。"
    except (httpx.NetworkError, httpx.ProtocolError):
        result["error"] = "无法连接 FastAPI。请检查服务进程和本机端口。"
    except (ValueError, httpx.InvalidURL):
        result["error"] = "FastAPI 地址无效。请检查 DBAGENT_API_URL。"
    return result


def show_result(result):
    if result["request_id"]:
        st.caption(f"请求 ID  ·  {result['request_id']}")
    if result["error"]:
        st.error(result["error"])
    if result["notice"]:
        st.info(result["notice"])

    chat = result["chat"]
    if chat is None:
        return

    latency, rounds = st.columns(2)
    latency.metric("Agent 总耗时", f"{chat['elapsed_ms']:,.2f} ms")
    rounds.metric("模型调用轮数", chat["rounds"])
    if chat["status"] != "completed":
        st.warning(STATUS.get(chat["status"], "请求未正常完成。"))
    if chat.get("data_origin") == "simulated":
        st.info("本次回答使用了模拟实验记录。")

    if chat.get("answer"):
        st.subheader("回答")
        st.markdown(chat["answer"])
    if chat["sources"]:
        with st.expander("文档引用", expanded=True):
            for source in chat["sources"]:
                st.text(f"{source['filename']} · 文本块 {source['chunk_id']}")
                url = source.get("url")
                if isinstance(url, str) and urlsplit(url).scheme in {"http", "https"}:
                    st.link_button("打开来源", url)

    evidence = result["evidence"]
    if not evidence:
        return
    if evidence.get("truncated"):
        st.caption("追踪只显示当前可读的部分。")
    if evidence.get("steps"):
        with st.expander("工具调用链", expanded=True):
            st.table([
                {
                    "轮次": step["round"],
                    "工具": step["tool"],
                    "状态": "成功" if step["status"] == "ok" else "异常",
                    "工具耗时 (ms)": step["duration_ms"],
                }
                for step in evidence["steps"]
            ])

    for diagnosis in evidence.get("diagnoses", []):
        if diagnosis["status"] != "ok":
            message = (
                "诊断达到查询预算，已中止。"
                if diagnosis["error_code"] == "diagnosis_timeout"
                else "诊断工具未返回有效结果。"
            )
            st.warning(message)
            st.caption(diagnosis["evidence_id"])
            continue
        if not diagnosis["measurements"]:
            continue
        st.subheader("SQLite 实测")
        start, end = diagnosis["params"] or (None, None)
        bounds = f"区间 [{start}, {end}) · " if start is not None else ""
        size = diagnosis["dataset_rows"]
        size_label = f"{size:,} 行 · " if size is not None else ""
        st.caption(f"合成数据 · {size_label}{bounds}证据编号 {diagnosis['evidence_id']}")
        st.table([
            {
                "方案": "无索引" if variant == "without_index" else "有索引",
                "匹配行数": item["matched_rows"],
                "P50 (ms)": round(item["p50_ms"], 4),
                "P95 (ms)": round(item["p95_ms"], 4),
            }
            for variant, item in diagnosis["measurements"].items()
        ])
        if diagnosis["results_equal"] is not None:
            sameness = "一致" if diagnosis["results_equal"] else "不一致"
            st.write(f"查询结果{sameness}")
        ratio = diagnosis["indexed_over_unindexed_p50"]
        if ratio is not None:
            st.caption(f"有索引 / 无索引 P50 · {ratio:.3f} 倍")
        with st.expander("执行计划"):
            for variant, item in diagnosis["measurements"].items():
                st.text("无索引" if variant == "without_index" else "有索引")
                for plan in item["plans"]:
                    st.code(plan, language="text")


def update_example():
    st.session_state.question = SCENARIOS[st.session_state.scenario]
    st.session_state.pop("result", None)


def main():
    st.set_page_config(page_title="DBAgent", layout="centered")
    st.title("DBAgent")
    st.selectbox("选择场景", SCENARIOS.keys(), key="scenario", on_change=update_example)
    if "question" not in st.session_state:
        st.session_state.question = SCENARIOS[st.session_state.scenario]
    with st.form("chat", enter_to_submit=False):
        question = st.text_area("问题", key="question", max_chars=2000, height=115)
        submitted = st.form_submit_button("运行", type="primary")
    if submitted:
        st.session_state.pop("result", None)
        if not question.strip():
            st.warning("请输入问题。")
        else:
            with st.spinner("正在等待 Agent 返回…", show_time=True):
                st.session_state.result = fetch(question.strip())
    if "result" in st.session_state:
        show_result(st.session_state.result)


if __name__ == "__main__":
    main()
