"""Run the V1.0 diagnosis tools on completed, local SQLite lab runs."""

import argparse
import json
import re
import sqlite3
from contextlib import ExitStack, closing, contextmanager
from pathlib import Path
from time import monotonic, perf_counter_ns

from db_perf_v10.benchmark import CACHE_KIB, INDEXED, PLAIN, QUERY, summary
from db_perf_v10.dataset import BUCKET_COUNT, SCHEMA, SIZES


RUNS = Path(__file__).resolve().parent / "runs"
VARIANTS = (PLAIN, INDEXED)
MAX_TRIALS = 20
MAX_WARMUPS = 5
MAX_METADATA_ROWS = 24
REQUEST_SECONDS = 15.0
STATEMENT_SECONDS = 3.0
PROGRESS_INTERVAL = 1_000
MAX_VM_STEPS = 20_000_000
RUN_ID = re.compile(r"[0-9]{8}T[0-9]{6}[0-9]{6}Z")


class QueryLimitExceeded(RuntimeError):
    pass


class Budget:
    def __init__(self, request_seconds=REQUEST_SECONDS, statement_seconds=STATEMENT_SECONDS):
        self.end = monotonic() + request_seconds
        self.statement_seconds = statement_seconds

    def read(self, db, sql, params=(), limit=MAX_METADATA_ROWS):
        deadline = min(self.end, monotonic() + self.statement_seconds)
        if monotonic() >= deadline:
            raise QueryLimitExceeded("诊断已达到执行时间预算。")
        steps = 0

        def stop():
            nonlocal steps
            steps += PROGRESS_INTERVAL
            return steps >= MAX_VM_STEPS or monotonic() >= deadline

        db.set_progress_handler(stop, PROGRESS_INTERVAL)
        try:
            rows = db.execute(sql, params).fetchmany(limit + 1)
        except sqlite3.OperationalError as error:
            if getattr(error, "sqlite_errorcode", None) == sqlite3.SQLITE_INTERRUPT:
                raise QueryLimitExceeded("SQLite 查询超过时间或指令预算，已中断。") from None
            raise
        finally:
            db.set_progress_handler(None, 0)
        if monotonic() >= deadline:
            raise QueryLimitExceeded("诊断已达到执行时间预算。")
        if len(rows) > limit:
            raise ValueError("返回行数超过诊断上限。")
        return rows


def params_for(lower, upper):
    if type(lower) is not int or type(upper) is not int or not 0 <= lower < upper <= BUCKET_COUNT:
        raise ValueError(f"查询区间须满足 0 <= lower < upper <= {BUCKET_COUNT}，边界为整数。")
    return lower, upper


class Diagnosis:
    def __init__(self, run_id, size, *, runs=RUNS):
        if (
            not isinstance(run_id, str) or not RUN_ID.fullmatch(run_id)
            or type(size) is not int or size not in SIZES
        ):
            raise ValueError("只能选择已生成的实验运行 ID 和记录规模。")
        self.run = runs.resolve() / run_id
        self.size = size
        self.run_id = run_id
        report_path = self.run / "benchmark.json"
        if report_path.resolve() != report_path or self.run.resolve() != self.run:
            raise ValueError("实验运行或报告路径重定向到了其他位置。")
        report = json.loads(report_path.read_text(encoding="utf-8-sig"))
        if (
            report.get("data_origin") != "synthetic"
            or report.get("schema") != SCHEMA
            or not any(entry.get("row_count") == size for entry in report["datasets"])
        ):
            raise ValueError("当前运行没有所选规模的已完成实验。")

    @contextmanager
    def open_variant(self, variant, budget):
        if variant not in VARIANTS:
            raise ValueError("未知实验方案。")
        target = self.run / "data" / str(self.size) / f"{variant}.sqlite3"
        if target.resolve() != target or not target.is_file():
            raise ValueError("只能打开本次运行中已生成的实验数据库。")
        uri = target.as_uri() + "?mode=ro"
        with closing(sqlite3.connect(uri, uri=True, timeout=0.25)) as db:
            db.execute("PRAGMA query_only = ON")
            db.execute(f"PRAGMA cache_size = -{CACHE_KIB}")
            db.execute("PRAGMA mmap_size = 0")
            definition = budget.read(
                db, "SELECT sql FROM sqlite_schema WHERE type = 'table' AND name = ?",
                ("orders",), limit=1,
            )
            if not definition or " ".join(definition[0][0].split()) != " ".join(SCHEMA.split()):
                raise ValueError("数据库的 orders 表与实验定义不一致。")
            yield db

    def metadata(self):
        return {"run_id": self.run_id, "dataset_rows": self.size, "data_origin": "synthetic"}

    def get_table_schema(self, variant):
        budget = Budget()
        with self.open_variant(variant, budget) as db:
            columns = budget.read(db, "PRAGMA table_info('orders')")
        return {
            **self.metadata(), "variant": variant, "table": "orders",
            "columns": [
                {"name": name, "type": kind, "not_null_flag": bool(required),
                 "default": default, "primary_key_position": pk}
                for _, name, kind, required, default, pk in columns
            ],
        }

    def list_indexes(self, variant):
        budget = Budget()
        indexes = []
        with self.open_variant(variant, budget) as db:
            for _, name, unique, origin, partial in budget.read(db, "PRAGMA index_list('orders')"):
                columns = budget.read(db, "SELECT name FROM pragma_index_info(?) ORDER BY seqno", (name,))
                indexes.append({
                    "name": name, "unique": bool(unique), "origin": origin,
                    "partial": bool(partial), "columns": [column[0] for column in columns],
                })
        return {**self.metadata(), "variant": variant, "table": "orders", "indexes": indexes}

    def explain_query_plan(self, variant, lower, upper):
        params = params_for(lower, upper)
        budget = Budget()
        with self.open_variant(variant, budget) as db:
            plan = query_plan(db, budget, params)
        return {**self.metadata(), "variant": variant, "params": list(params), "plan": plan}

    def benchmark_query(self, variant, lower, upper, *, warmups=1, trials=5):
        return self.measure((variant,), lower, upper, warmups, trials)

    def compare_performance(self, lower, upper, *, warmups=1, trials=5):
        report = self.measure(VARIANTS, lower, upper, warmups, trials)
        without_index = report["variants"][PLAIN]
        with_index = report["variants"][INDEXED]
        report["results_equal"] = without_index["result"] == with_index["result"]
        if report["results_equal"] and without_index["p50_ms"] > 0:
            report["indexed_over_unindexed_p50"] = (
                with_index["p50_ms"] / without_index["p50_ms"]
            )
        return report

    def measure(self, variants, lower, upper, warmups, trials):
        params = params_for(lower, upper)
        if any(variant not in VARIANTS for variant in variants):
            raise ValueError("未知实验方案。")
        if type(warmups) is not int or not 1 <= warmups <= MAX_WARMUPS:
            raise ValueError(f"预热次数须在 1 到 {MAX_WARMUPS} 之间。")
        if type(trials) is not int or not 1 <= trials <= MAX_TRIALS:
            raise ValueError(f"正式测量次数须在 1 到 {MAX_TRIALS} 之间。")
        budget = Budget()
        samples = {variant: [] for variant in variants}
        answers = {}

        with ExitStack() as stack:
            connections = {
                variant: stack.enter_context(self.open_variant(variant, budget))
                for variant in variants
            }
            plans = {variant: query_plan(db, budget, params) for variant, db in connections.items()}
            for trial in range(warmups + trials):
                order = variants if trial % 2 == 0 else variants[::-1]
                for variant in order:
                    started = perf_counter_ns()
                    (result,) = budget.read(connections[variant], QUERY, params, limit=1)
                    elapsed = perf_counter_ns() - started
                    if variant in answers and answers[variant] != result:
                        raise RuntimeError("测量期间查询结果发生变化。")
                    answers[variant] = result
                    if trial >= warmups:
                        samples[variant].append(elapsed)

        results = {
            variant: {
                "plan": plans[variant],
                "result": {"matched_rows": answers[variant][0], "sum_amount_cents": answers[variant][1]},
                "observed_selectivity": answers[variant][0] / self.size,
                **summary(samples[variant]),
            }
            for variant in variants
        }
        return {
            **self.metadata(), "measurement_origin": "measured_sqlite_execution",
            "sqlite_version": sqlite3.sqlite_version, "params": list(params),
            "warmups_per_variant": warmups, "trials_per_variant": trials, "variants": results,
        }


def query_plan(db, budget, params):
    return [
        {"id": node, "parent": parent, "aux": aux, "detail": detail}
        for node, parent, aux, detail in budget.read(db, "EXPLAIN QUERY PLAN " + QUERY, params)
    ]


def main():
    parser = argparse.ArgumentParser(description="DBAgent V1.0 本地 SQLite 诊断工具")
    parser.add_argument("--run-id", required=True)
    parser.add_argument("--size", type=int, choices=SIZES, required=True)
    tools = parser.add_subparsers(dest="tool", required=True)
    for name in ("get_table_schema", "list_indexes", "explain_query_plan",
                 "benchmark_query", "compare_performance"):
        tool = tools.add_parser(name)
        if name != "compare_performance":
            tool.add_argument("--variant", choices=VARIANTS, required=True)
        if name in {"explain_query_plan", "benchmark_query", "compare_performance"}:
            tool.add_argument("--lower", type=int, required=True)
            tool.add_argument("--upper", type=int, required=True)
        if name in {"benchmark_query", "compare_performance"}:
            tool.add_argument("--warmups", type=int, default=1)
            tool.add_argument("--trials", type=int, default=5)

    args = vars(parser.parse_args())
    name = args.pop("tool")
    try:
        diagnosis = Diagnosis(args.pop("run_id"), args.pop("size"))
        report = getattr(diagnosis, name)(**args)
    except (OSError, ValueError, RuntimeError, sqlite3.Error, KeyError, TypeError) as error:
        parser.exit(1, f"{error}\n")
    print(json.dumps(report, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
