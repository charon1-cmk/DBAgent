"""Expose the fixed SQLite lab operations as LangChain tools."""

import os
import sqlite3
from typing import Literal
from uuid import uuid4

from langchain.tools import tool

from db_perf_v10.diagnose import Diagnosis, QueryLimitExceeded
from tracing_v08.trace import trace_event


Size = Literal[100000, 500000, 1000000]
Variant = Literal["without_index", "with_index"]
RUN_SETTING = "DBAGENT_DIAG_RUN_ID"

DIAGNOSIS_INSTRUCTIONS = (
    "当用户要求实测 SQLite 索引性能、执行计划或表结构时，调用对应的诊断工具。"
    "这些工具读取服务端绑定的一组实验数据库。size 为 100000、500000 或 1000000。"
    "范围使用左闭右开的分桶区间，边界为 0 到 10000 的整数。"
    "如果用户只给选择率且未指定下界，可以从 0 开始，回答中说明所用区间。"
    "若区域或规模无法确定，应向用户澄清。比较是否有索引收益时优先调用 compare_performance；"
    "未指定重复次数时使用 5 次。"
    "报告中区分合成数据和 SQLite 实测耗时，写明实际匹配比例、结果一致性、计划、P50/P95 和 evidence_id。"
    "如果结果不一致、工具报错或数据不足，说明限制。可推测的原因或优化建议要标为待验证，"
    "不要把一次基准测试外推到真实生产库，也不要把使用索引当成一定更快。"
)


def _run(operation, size, **params):
    evidence_id = f"diag-{uuid4().hex}"
    run_id = os.getenv(RUN_SETTING, "")
    try:
        if not run_id:
            raise ValueError("服务端未配置诊断实验运行。")
        diagnosis = Diagnosis(run_id, size)
        result = getattr(diagnosis, operation)(**params)
    except QueryLimitExceeded:
        result = {"error": "diagnosis_timeout", "message": "诊断超过执行预算。"}
    except (OSError, ValueError, RuntimeError, sqlite3.Error, KeyError, TypeError):
        result = {
            "error": "diagnosis_failed",
            "message": "请确认服务端已配置有该记录规模的实验运行，且参数在工具范围内。",
        }

    result["evidence_id"] = evidence_id
    result["tool"] = operation
    trace_fields = {
        "tool": operation, "evidence_id": evidence_id,
        "status": "error" if "error" in result else "ok", "dataset_rows": size,
    }
    for key in ("run_id", "params", "variant", "results_equal", "indexed_over_unindexed_p50"):
        if key in result:
            trace_fields[key] = result[key]
    if "variants" in result:
        trace_fields["measurements"] = {
            variant: {
                "matched_rows": measurement["result"]["matched_rows"],
                "p50_ms": measurement["p50_ms"], "p95_ms": measurement["p95_ms"],
                "plans": [part["detail"] for part in measurement["plan"]],
            }
            for variant, measurement in result["variants"].items()
        }
    if "error" in result:
        trace_fields["error_code"] = result["error"]
    trace_event("diagnosis.completed", **trace_fields)
    return result


@tool
def get_table_schema(size: Size, variant: Variant) -> dict:
    """查询指定规模和方案的合成 orders 表结构。"""
    return _run("get_table_schema", size, variant=variant)


@tool
def list_indexes(size: Size, variant: Variant) -> dict:
    """查询指定规模和方案的 orders 表索引及其列。"""
    return _run("list_indexes", size, variant=variant)


@tool
def explain_query_plan(size: Size, variant: Variant, lower: int, upper: int) -> dict:
    """解释固定聚合查询的 SQLite 执行计划。lower 含下界，upper 不含上界。"""
    return _run("explain_query_plan", size, variant=variant, lower=lower, upper=upper)


@tool
def benchmark_query(size: Size, variant: Variant, lower: int, upper: int, trials: int) -> dict:
    """实测单方案的固定聚合查询，范围为 [lower, upper)，trials 为 1 到 20。"""
    return _run("benchmark_query", size, variant=variant, lower=lower, upper=upper, trials=trials)


@tool
def compare_performance(size: Size, lower: int, upper: int, trials: int) -> dict:
    """实测有无索引对半开范围聚合的影响，返回结果一致性、计划、P50 和 P95。trials 为 1 到 20。"""
    return _run("compare_performance", size, lower=lower, upper=upper, trials=trials)


DIAGNOSIS_TOOLS = {
    item.name: item for item in (
        get_table_schema, list_indexes, explain_query_plan, benchmark_query, compare_performance,
    )
}
