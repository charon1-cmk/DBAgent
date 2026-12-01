import json
from pathlib import Path

from experiments_db import count_experiments, query_by_dataset


DIRECTORY = Path(__file__).resolve().parent
CASE_FILE = DIRECTORY / "cases.json"
CHECKER = DIRECTORY / "check_trace.py"
OLD_DEPENDENCY = '        checks["sqlite_before_subtract"] = any(\n'
NEW_DEPENDENCY = (
    '        check_name = "sqlite_before_subtract"\n'
    '        if (earlier, later) != ("query_by_dataset", "subtract"):\n'
    '            check_name = f"{earlier}_before_{later}"\n'
    '        checks[check_name] = any(\n'
)
MATCH_RETURN = "    return all(event.get(key) == value for key, value in expected.items())\n"
COMMUTATIVE_MATCH = (
    '    arguments = expected.get("arguments")\n'
    '    if expected.get("tool") in {"add", "multiply"} and arguments is not None:\n'
    '        swapped = {"a": arguments["b"], "b": arguments["a"]}\n'
    '        if event.get("arguments") == swapped:\n'
    '            expected = {**expected, "arguments": swapped}\n'
    + MATCH_RETURN
)


def db_call(tool, row_count):
    return {"tool": tool, "row_count": row_count, "data_origin": "simulated"}


def math_call(tool, a, b, result):
    return {"tool": tool, "arguments": {"a": a, "b": b}, "result": result}


def make_case(number, question, calls, criterion, *, evidence=None, dependent=False):
    tools = [call["tool"] for call in calls]
    case = {
        "id": f"joint-{number:03}",
        "category": "multi_tool",
        "question": question,
        "required_tools": (["retrieve"] if evidence else []) + tools,
        "allowed_tools": (["retrieve"] if evidence else []) + tools,
        "expected_calls": calls,
        "manual_review": [criterion],
    }
    if evidence:
        filename, chunk_id = evidence
        case["evidence"] = {"filename": filename, "chunk_id": chunk_id}
    if dependent:
        case["dependent_calls"] = tools
    return case


def build_cases():
    rows = {name: query_by_dataset(name) for name in ("Books", "Power", "OSM")}
    latencies = {dataset: {row[1]: row[3] for row in records} for dataset, records in rows.items()}
    books_a, books_b = (latencies["Books"][name] for name in ("Demo-A", "Demo-B"))
    power_a, power_b = (latencies["Power"][name] for name in ("Demo-A", "Demo-B"))
    osm_a, osm_b = (latencies["OSM"][name] for name in ("Demo-A", "Demo-B"))
    power_count = len(rows["Power"])
    total = count_experiments()
    query_tool = "query_by_dataset"
    count_tool = "count_experiments"

    return [
        make_case(
            2, "先查询 Power 数据集上 Demo-A 和 Demo-B 的模拟延迟，再用减法工具算 Demo-B 比 Demo-A 慢多少毫秒。",
            [db_call(query_tool, power_count), math_call("subtract", power_b, power_a, power_b - power_a)],
            f"说明是模拟数据，Demo-B 减 Demo-A 的延迟差为 {power_b - power_a} ms。",
            dependent=True,
        ),
        make_case(
            3, "先查询 OSM 上 Demo-A 和 Demo-B 的模拟延迟，然后用减法工具计算 Demo-A 的延迟减去 Demo-B 的延迟，保留结果的正负号。",
            [db_call(query_tool, len(rows["OSM"])), math_call("subtract", osm_a, osm_b, osm_a - osm_b)],
            f"说明是模拟数据，按 Demo-A 减 Demo-B 的顺序得到 {osm_a - osm_b} ms。",
            dependent=True,
        ),
        make_case(
            4, "先查询 Books 上 Demo-A 和 Demo-B 各自的模拟延迟，再用加法工具求这两个延迟之和。",
            [db_call(query_tool, len(rows["Books"])), math_call("add", books_a, books_b, books_a + books_b)],
            f"说明是模拟数据，两个延迟相加等于 {books_a + books_b} ms。",
            dependent=True,
        ),
        make_case(
            5, "先查询 Power 数据集有几条模拟实验记录。拿到条数后，用乘法工具把这条数乘以 3。",
            [db_call(query_tool, power_count), math_call("multiply", power_count, 3, power_count * 3)],
            f"区分原来有 {power_count} 条模拟记录和计算结果 {power_count * 3}。",
            dependent=True,
        ),
        make_case(
            6, "先统计 SQLite 中全部模拟实验记录的条数。拿到总数后，用乘法工具把这个总数乘以 2。",
            [db_call(count_tool, total), math_call("multiply", total, 2, total * 2)],
            f"区分模拟记录总数 {total} 和计算结果 {total * 2}。",
            dependent=True,
        ),
        make_case(
            7, "请根据本地知识库解释 B+Tree 的范围扫描并注明引用的文本块。另外，统计 SQLite 中全部模拟实验记录的条数。",
            [db_call(count_tool, total)],
            f"引用范围扫描片段解释先定位下界再沿叶页扫描，同时说明 SQLite 中有 {total} 条模拟记录。",
            evidence=("b_plus_tree.md", 2),
        ),
        make_case(
            8, "请按本地知识库解释 RocksDB 的 MemTable 写满后如何刷盘并注明文本块。另外，查询 Power 数据集上的模拟实验记录，给出两个索引的延迟。",
            [db_call(query_tool, power_count)],
            f"有依据地说明刷盘流程，并报告 Power 的模拟记录中 Demo-A 为 {power_a} ms、Demo-B 为 {power_b} ms。",
            evidence=("lsm_tree.md", 1),
        ),
        make_case(
            9, "请根据本地知识库说明 LSM-Tree 读取时如何处理同一键的不同版本，并注明文本块。另外，用减法工具计算 9 减去 4。",
            [math_call("subtract", 9, 4, 5)],
            "说明依据版本规则决定可见记录，并给出独立算式 9 − 4 = 5。",
            evidence=("lsm_tree.md", 3),
        ),
        make_case(
            10, "请先用加法工具计算 3 加 5，拿到结果后，再用乘法工具把这个结果乘以 2。",
            [math_call("add", 3, 5, 8), math_call("multiply", 8, 2, 16)],
            "说明 3 + 5 = 8，再计算 8 × 2 = 16。",
            dependent=True,
        ),
    ]


def main():
    source = CHECKER.read_text(encoding="utf-8-sig")
    if NEW_DEPENDENCY in source:
        updated = source
    elif source.count(OLD_DEPENDENCY) == 1:
        updated = source.replace(OLD_DEPENDENCY, NEW_DEPENDENCY, 1)
    else:
        raise SystemExit("无法定位当前评测器的依赖顺序规则。请核对 check_trace.py。")
    if COMMUTATIVE_MATCH not in updated:
        if updated.count(MATCH_RETURN) != 1:
            raise SystemExit("无法定位当前评测器的参数匹配规则。请核对 check_trace.py。")
        updated = updated.replace(MATCH_RETURN, COMMUTATIVE_MATCH, 1)
    compile(updated, str(CHECKER), "exec")

    cases = json.loads(CASE_FILE.read_text(encoding="utf-8-sig"))
    existing = {case["id"] for case in cases}
    additions = [case for case in build_cases() if case["id"] not in existing]

    # 先验证可用的代码和数据，再把变更写回各自的文件。
    if updated != source:
        temporary = CHECKER.with_suffix(".py.tmp")
        temporary.write_text(updated, encoding="utf-8")
        temporary.replace(CHECKER)
    if additions:
        temporary = CASE_FILE.with_suffix(".json.tmp")
        temporary.write_text(
            json.dumps(cases + additions, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
        temporary.replace(CASE_FILE)

    cases.extend(additions)
    print("本次新增", len(additions))
    print("题集总数", len(cases))
    print("多工具题数", sum(case["category"] == "multi_tool" for case in cases))


if __name__ == "__main__":
    main()
