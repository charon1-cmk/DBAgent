import sqlite3

from langchain.tools import tool

from add_tool import add, multiply
from experiments_db import count_experiments, get_lowest_avg_latency


@tool("add")
def add_tool(a: int, b: int) -> int:
    """计算两个整数之和。"""
    return add(a, b)


@tool("multiply")
def multiply_tool(a: int, b: int) -> int:
    """计算两个整数之积。"""
    return multiply(a, b)


@tool("count_experiments")
def count_experiments_tool() -> dict:
    """统计 SQLite 中全部模拟实验记录的条数。"""
    try:
        count = count_experiments()
    except sqlite3.Error as error:
        print("数据库异常", type(error).__name__, error)
        return {"error": "database_query_failed", "message": "无法读取实验数据库。"}
    return {"data_origin": "simulated", "row_count": count}


@tool("get_lowest_avg_latency")
def get_lowest_avg_latency_tool() -> dict:
    """查询平均延迟最低的索引，返回索引名和平均延迟毫秒数。"""
    try:
        row = get_lowest_avg_latency()
    except sqlite3.Error as error:
        print("数据库异常", type(error).__name__, error)
        return {"error": "database_query_failed", "message": "无法读取实验数据库。"}

    if row is None:
        return {"data_origin": "simulated", "result": None}

    index_name, avg_latency_ms = row
    return {
        "data_origin": "simulated",
        "result": {"index_name": index_name, "avg_latency_ms": avg_latency_ms},
    }


EXTRA_TOOLS = {
    wrapped_tool.name: wrapped_tool
    for wrapped_tool in (
        add_tool,
        multiply_tool,
        count_experiments_tool,
        get_lowest_avg_latency_tool,
    )
}