"""Build and measure the full V1.0 SQLite experiment."""

import argparse
import csv
import json
import platform
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

from db_perf_v10.benchmark import CACHE_KIB, INDEXED, PLAIN, QUERY, measure
from db_perf_v10.dataset import AMOUNT_CENTS, BUCKET_COUNT, CHANNELS, DAY_COUNT, INDEX, SCHEMA, SEED, SIZES, build_pair


ROOT = Path(__file__).resolve().parent


def run(output: Path, sizes, warmups: int, trials: int):
    if warmups < 1 or trials < 1:
        raise ValueError("预热和正式测量次数都至少为 1。")
    if not sizes or len(set(sizes)) != len(sizes) or any(size not in SIZES for size in sizes):
        raise ValueError("请选择互不重复的记录规模。")
    output.mkdir(parents=True)
    report = {
        "schema": SCHEMA,
        "indexed_variant_ddl": INDEX,
        "data_origin": "synthetic",
        "measurement_origin": "measured_sqlite_execution",
        "seed": SEED,
        "distribution": {
            "customer_bucket": {"type": "exact_uniform_shuffled", "distinct": BUCKET_COUNT},
            "amount_cents": {"type": "discrete_uniform", "min": AMOUNT_CENTS[0], "max": AMOUNT_CENTS[1]},
            "created_day": {"type": "discrete_uniform", "start": 0, "stop_exclusive": DAY_COUNT},
            "channel": {"type": "discrete_uniform", "values": list(CHANNELS)},
        },
        "query": QUERY,
        "measurement": {
            "warmups_per_variant_per_workload": warmups,
            "trials_per_variant_per_workload": trials,
            "p50": "median",
            "p95": "nearest_rank",
            "clock": "perf_counter_ns",
            "scope": "execute and fetch one aggregate row on a warmed read-only connection",
            "trial_order": "alternate variants in each workload, alternate starting variant across workloads",
            "sqlite_cache_kib_per_connection": CACHE_KIB,
            "mmap_size": 0,
        },
        "runtime": {
            "platform": platform.system(), "machine": platform.machine(),
            "python": platform.python_version(), "sqlite": sqlite3.sqlite_version,
        },
        "datasets": [],
    }

    rows = []
    for size in sizes:
        print(f"生成并测量 {size:,} 行", flush=True)
        dataset = build_pair(output / "data" / str(size), size)
        schema, results = measure(dataset, warmups, trials)
        for mode, item in schema.items():
            item["database"] = dataset["paths"][mode].relative_to(output).as_posix()
        report["datasets"].append({
            "row_count": size, "rows_per_bucket": dataset["rows_per_bucket"],
            "logical_rows_sha256": dataset["logical_rows_sha256"],
            "variants": schema, "workloads": results,
        })
        for result in results:
            variants = result["variants"]
            row = {
                "dataset_rows": size, "selectivity_pct": result["selectivity"] * 100,
                "matched_rows": result["matched_rows"], "sum_amount_cents": result["sum_amount_cents"],
                "results_equal": result["results_equal"],
                "p50_indexed_over_unindexed": result["p50_indexed_over_unindexed"],
            }
            for mode, metric in variants.items():
                row[f"{mode}_plan"] = " | ".join(part["detail"] for part in metric["plan"])
                for percentile in ("p50_ms", "p95_ms"):
                    row[f"{mode}_{percentile}"] = metric[percentile]
            rows.append(row)
            print(f"  {result['workload']:>5}  P50 {variants[PLAIN]['p50_ms']:.3f} → "
                  f"{variants[INDEXED]['p50_ms']:.3f} ms  结果一致", flush=True)

    (output / "benchmark.json").write_text(
        json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8",
    )
    with (output / "comparison.csv").open("w", encoding="utf-8-sig", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    print(f"报告目录 {output}")
    return report


def main():
    parser = argparse.ArgumentParser(description="DBAgent V1.0 SQLite 性能实验")
    parser.add_argument("--sizes", type=int, choices=SIZES, nargs="+", default=SIZES)
    parser.add_argument("--warmups", type=int, default=5, help="每组预热次数")
    parser.add_argument("--trials", type=int, default=20, help="每组正式测量次数")
    parser.add_argument("--output-dir", type=Path, help="用于本次实验的新目录")
    args = parser.parse_args()
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
    output = args.output_dir or ROOT / "runs" / stamp
    try:
        run(output, args.sizes, args.warmups, args.trials)
    except (OSError, ValueError, RuntimeError, sqlite3.Error) as error:
        parser.exit(1, f"{error}\n")


if __name__ == "__main__":
    main()
