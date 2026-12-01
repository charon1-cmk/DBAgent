"""Time one fixed, parameterized workload on the two database variants."""

import math
import sqlite3
from contextlib import closing
from statistics import median
from time import perf_counter_ns

from db_perf_v10.dataset import BUCKET_COUNT


WORKLOADS = (
    ("0.01%", 0, 1),
    ("0.1%", 0, 10),
    ("1%", 0, 100),
    ("5%", 1000, 1500),
    ("10%", 0, 1_000),
    ("100%", 0, 10_000),
)
QUERY = """
SELECT COUNT(*), COALESCE(SUM(amount_cents), 0)
FROM orders
WHERE customer_bucket >= ? AND customer_bucket < ?
""".strip()
CACHE_KIB = 65_536
PLAIN = "without_index"
INDEXED = "with_index"


def open_readonly(path):
    connection = sqlite3.connect(f"{path.resolve().as_uri()}?mode=ro", uri=True)
    connection.execute("PRAGMA query_only = ON")
    connection.execute(f"PRAGMA cache_size = -{CACHE_KIB}")
    connection.execute("PRAGMA mmap_size = 0")
    return connection


def plans(connection, params):
    return [
        {"id": node, "parent": parent, "aux": aux, "detail": detail}
        for node, parent, aux, detail in connection.execute("EXPLAIN QUERY PLAN " + QUERY, params)
    ]


def summary(samples):
    ordered = sorted(samples)
    return {
        "p50_ms": median(ordered) / 1_000_000,
        "p95_ms": ordered[math.ceil(0.95 * len(ordered)) - 1] / 1_000_000,
        "samples_ns": samples,
    }


def measure(dataset, warmups, trials):
    paths = dataset["paths"]
    with closing(open_readonly(paths[PLAIN])) as plain, closing(open_readonly(paths[INDEXED])) as indexed:
        connections = {PLAIN: plain, INDEXED: indexed}
        schema = {}
        for mode, connection in connections.items():
            schema[mode] = {
                "indexes": [row[1] for row in connection.execute("PRAGMA index_list('orders')")],
                "size_bytes": paths[mode].stat().st_size,
                "row_count": connection.execute("SELECT COUNT(*) FROM orders").fetchone()[0],
            }
        if schema[PLAIN]["indexes"] or schema[INDEXED]["indexes"] != ["idx_orders_customer_bucket"]:
            raise RuntimeError("对照环境的 orders 索引与实验配置不一致。")
        if any(item["row_count"] != dataset["row_count"] for item in schema.values()):
            raise RuntimeError("对照环境记录数不一致。")

        results = []
        for number, (label, lower, upper) in enumerate(WORKLOADS):
            if not 0 <= lower < upper <= BUCKET_COUNT:
                raise ValueError(f"工作负载区间无效：{label}")
            params = (lower, upper)
            expected = (
                (upper - lower) * dataset["rows_per_bucket"],
                sum(dataset["amount_by_bucket"][lower:upper]),
            )
            query_plans = {mode: plans(db, params) for mode, db in connections.items()}
            samples = {PLAIN: [], INDEXED: []}
            for trial in range(warmups + trials):
                order = (PLAIN, INDEXED) if (trial + number) % 2 == 0 else (INDEXED, PLAIN)
                for mode in order:
                    started = perf_counter_ns()
                    result = connections[mode].execute(QUERY, params).fetchone()
                    elapsed = perf_counter_ns() - started
                    if result != expected:
                        raise RuntimeError(f"{dataset['row_count']} 条 / {label} / {mode} 查询结果不一致。")
                    if trial >= warmups:
                        samples[mode].append(elapsed)
            metrics = {
                mode: {"plan": query_plans[mode], **summary(samples[mode])}
                for mode in connections
            }
            results.append({
                "workload": label, "params": list(params),
                "selectivity": expected[0] / dataset["row_count"],
                "matched_rows": expected[0], "sum_amount_cents": expected[1],
                "results_equal": True,
                "p50_indexed_over_unindexed": metrics[INDEXED]["p50_ms"] / metrics[PLAIN]["p50_ms"],
                "variants": metrics,
            })
        return schema, results
