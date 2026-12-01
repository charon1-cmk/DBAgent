import json
from pathlib import Path

from experiments_db import get_lowest_avg_latency, query_by_dataset


CASE_FILE = Path(__file__).with_name("cases.json")


def make_case(case_id, question, tool, expected_result, criterion):
    return {
        "id": case_id,
        "category": "sqlite",
        "question": question,
        "required_tools": [tool],
        "allowed_tools": [tool],
        "expected_calls": [
            {"tool": tool, "data_origin": "simulated", **expected_result}
        ],
        "manual_review": [criterion],
    }


def build_sqlite_cases():
    rows = {
        dataset: query_by_dataset(dataset)
        for dataset in ("Books", "Power", "OSM")
    }
    for dataset, records in rows.items():
        if not records:
            raise ValueError(f"当前数据库没有 {dataset} 的记录，请先核对数据。")

    # 查询函数返回 (id, index_name, dataset, latency_ms, records)。
    by_index = {
        dataset: {row[1]: row for row in records}
        for dataset, records in rows.items()
    }
    books_a = by_index["Books"]["Demo-A"]
    osm_b = by_index["OSM"]["Demo-B"]

    if "Missing-Index" in by_index["Books"]:
        raise ValueError("Books 中已有 Missing-Index，请核对空结果用例。")

    lowest = get_lowest_avg_latency()
    if lowest is None:
        raise ValueError("数据库没有可统计的平均延迟。")
    lowest_name, lowest_ms = lowest

    books_delays = "、".join(f"{row[1]}：{row[3]} ms" for row in rows["Books"])
    power_names = "、".join(row[1] for row in rows["Power"])
    osm_records = "、".join(f"{row[1]}：{row[4]} 条" for row in rows["OSM"])

    query_specs = [
        (
            "sqlite-003", "Books",
            "请查询 Books 数据集的模拟实验记录，列出索引名和各自的延迟。",
            f"正确列出 {books_delays}，并说明是模拟数据。",
        ),
        (
            "sqlite-004", "Power",
            "请查询 Power 数据集的模拟实验记录，只列出索引名。",
            f"正确列出 {power_names}，并说明是模拟数据。",
        ),
        (
            "sqlite-005", "OSM",
            "请查询 OSM 数据集的模拟实验记录，列出每个索引对应的记录数量。",
            f"正确列出 {osm_records}，并说明是模拟数据。",
        ),
        (
            "sqlite-006", "Books",
            "请查询 Books 数据集上 Demo-A 的模拟延迟，单位用毫秒。",
            f"给出 Demo-A 的记录延迟 {books_a[3]} ms，标注为模拟数据。",
        ),
        (
            "sqlite-007", "Power",
            "请查询 Power 数据集有几条模拟实验记录。只统计 Power 这个数据集。",
            f"给出 Power 的实验记录条数 {len(rows['Power'])}。",
        ),
        (
            "sqlite-008", "OSM",
            "请查询 OSM 数据集上 Demo-B 这条模拟实验记录的 records 字段。",
            f"给出 Demo-B 对应的 records 值 {osm_b[4]}。",
        ),
        (
            "sqlite-009", "Books",
            "请查询 Books 数据集，看看其中是否有一个叫 Missing-Index 的索引。",
            "说明 Books 有模拟实验记录，但其中没有名为 Missing-Index 的索引。",
        ),
    ]

    cases = [
        make_case(
            case_id,
            question,
            "query_by_dataset",
            {"row_count": len(rows[dataset])},
            criterion,
        )
        for case_id, dataset, question, criterion in query_specs
    ]

    cases.append(
        make_case(
            "sqlite-010",
            "请查询全部模拟实验记录中平均延迟最低的索引，并给出它的平均延迟。",
            "get_lowest_avg_latency",
            {},
            f"给出 {lowest_name} 和 {lowest_ms} ms，并明确这是模拟记录的平均延迟。",
        )
    )
    return cases


def main():
    cases = json.loads(CASE_FILE.read_text(encoding="utf-8-sig"))
    existing_ids = {case["id"] for case in cases}
    new_cases = [
        case for case in build_sqlite_cases()
        if case["id"] not in existing_ids
    ]

    if new_cases:
        cases.extend(new_cases)
        temporary_file = CASE_FILE.with_suffix(".json.tmp")
        temporary_file.write_text(
            json.dumps(cases, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
        temporary_file.replace(CASE_FILE)

    print("本次新增", len(new_cases))
    print("题集总数", len(cases))
    print("SQLite 题数", sum(case["category"] == "sqlite" for case in cases))


if __name__ == "__main__":
    main()