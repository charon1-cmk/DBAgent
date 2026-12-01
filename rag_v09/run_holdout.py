"""Run the fixed V0.9 holdout comparison and export a summary."""

import argparse
import csv
import json
import os
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

from rag_v05.rag_retrieve import CHUNK_CHARS, read_documents
from rag_v09.audit import BENCHMARK, CORPUS, DIRECTORY, sha256
from rag_v09.evaluate import RESULTS


PLAN = DIRECTORY / "holdout_plan.json"


def read_json(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


def verify_inputs(plan):
    test_digest = sha256(BENCHMARK / "test.json")
    corpus_digests = {
        item["source"]: sha256(CORPUS / item["source"]) for item in read_documents(CORPUS)
    }
    if plan["test_sha256"] != test_digest:
        raise ValueError("测试集与已冻结的哈希不一致。")
    if plan["corpus_sha256_by_file"] != corpus_digests or plan["chunk_chars"] != CHUNK_CHARS:
        raise ValueError("语料或切分长度与已冻结的配置不一致。")


def run(output_dir):
    output_dir = output_dir.resolve()
    if output_dir.exists():
        raise FileExistsError(f"报告目录已存在 {output_dir}，请用 --output-dir 指定新目录。")
    plan = read_json(PLAN)
    verify_inputs(plan)
    env = {**os.environ, "HF_HUB_OFFLINE": "1"}
    output_dir.parent.mkdir(parents=True, exist_ok=True)

    with TemporaryDirectory(prefix="holdout-", dir=output_dir.parent) as staging:
        output = Path(staging) / "results"
        output.mkdir()
        methods = []
        for method, config in plan["methods"].items():
            output_file = output / f"{method}_test.json"
            subprocess.run(
                [sys.executable, "-m", "rag_v09.evaluate", "--method", method, "--split", "test",
                 *config["args"], "--output", str(output_file)],
                cwd=DIRECTORY.parent, env=env, check=True,
            )
            report = read_json(output_file)
            if (
                report["split"] != plan["split"]
                or report["test_sha256"] != plan["test_sha256"]
                or report["corpus_sha256_by_file"] != plan["corpus_sha256_by_file"]
                or report["chunk_chars"] != plan["chunk_chars"]
                or report["report_depth"] != plan["report_depth"]
                or any(report[key] != value for key, value in config["settings"].items())
            ):
                raise ValueError(f"{method} 报告与已冻结的评测配置不一致。")

            methods.append({
                "method": method,
                **report["summary"],
                "missed_at_3": [
                    row["id"] for row in report["cases"]
                    if row["at_3"] is not None and not row["at_3"]["hit"]
                ],
                "incomplete_multi_at_3": [
                    row["id"] for row in report["cases"]
                    if row["type"] == "multi_evidence" and not row["at_3"]["all_targets_found"]
                ],
            })

        summary = {
            "plan_sha256": sha256(PLAN),
            "test_sha256": plan["test_sha256"],
            "corpus_chunks": report["corpus_chunks"],
            "scope": plan["scope"],
            "insufficient_answer_evaluated": False,
            "methods": methods,
        }
        (output / "comparison.json").write_text(
            json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8",
        )
        with (output / "comparison.csv").open("w", encoding="utf-8-sig", newline="") as file:
            writer = csv.DictWriter(file, fieldnames=list(methods[0]))
            writer.writeheader()
            for result in methods:
                writer.writerow({
                    **result,
                    "missed_at_3": ", ".join(result["missed_at_3"]),
                    "incomplete_multi_at_3": ", ".join(result["incomplete_multi_at_3"]),
                })
        output.rename(output_dir)

    for result in methods:
        total = result["answerable_cases"]
        print(
            f"{result['method']} | Hit@1 {result['hit_at_1_count']}/{total} | "
            f"Hit@3 {result['hit_at_3_count']}/{total} | MRR@3 {result['mrr_at_3']:.4f} | "
            f"完整证据 {result['multi_complete_at_3_count']}/{result['multi_evidence_cases']} | "
            f"P50 {result['latency_p50_ms']:.3f} ms"
        )
    print(f"报告目录 {output_dir}")


def main():
    parser = argparse.ArgumentParser(description="按固定配置运行 V0.9 留出集对比")
    parser.add_argument("--output-dir", type=Path, default=RESULTS / "holdout")
    args = parser.parse_args()
    try:
        run(args.output_dir)
    except (OSError, ValueError, subprocess.CalledProcessError) as error:
        parser.exit(1, f"{error}\n")


if __name__ == "__main__":
    main()
