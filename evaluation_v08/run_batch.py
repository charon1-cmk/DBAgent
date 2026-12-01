import argparse
import json
from statistics import mean

from check_trace import DIRECTORY, check_case


def load_event_groups(path, request_ids):
    groups = {request_id: [] for request_id in request_ids}

    with path.open(encoding="utf-8-sig") as log_file:
        for line in log_file:
            if not line.strip():
                continue
            event = json.loads(line)
            request_id = event.get("request_id")
            if request_id in groups:
                groups[request_id].append(event)

    missing = [request_id for request_id, events in groups.items() if not events]
    if missing:
        raise ValueError(f"日志里找不到这些请求：{', '.join(missing)}")

    return groups


def summarize(reports):
    passed = sum(report["automatic_status"] == "pass" for report in reports)
    retrieval_reports = [report for report in reports if "hit_at_k" in report]
    elapsed = [
        report["elapsed_ms"]
        for report in reports
        if report["elapsed_ms"] is not None
    ]

    summary = {
        "cases": len(reports),
        "automatic_passed": passed,
        "automatic_failed": len(reports) - passed,
        "model_calls": sum(report["model_calls"] for report in reports),
        "tool_calls": sum(report["tool_calls"] for report in reports),
        "mean_elapsed_ms": round(mean(elapsed), 2) if elapsed else None,
        "retrieval_cases": len(retrieval_reports),
    }

    if retrieval_reports:
        summary["hit_rate_at_k"] = mean(
            report["hit_at_k"] for report in retrieval_reports
        )
        summary["mrr_at_k"] = mean(
            report["reciprocal_rank_at_k"] for report in retrieval_reports
        )

    return summary


def main():
    parser = argparse.ArgumentParser(description="批量回放已有的 DBAgent 请求日志")
    parser.add_argument("runs", nargs="+", metavar="CASE_ID=REQUEST_ID")
    parser.add_argument("--k", type=int, choices=(1, 2), default=2)
    args = parser.parse_args()

    try:
        case_list = json.loads(
            (DIRECTORY / "cases.json").read_text(encoding="utf-8-sig")
        )
        cases = {case["id"]: case for case in case_list}

        runs = []
        for item in args.runs:
            case_id, _, request_id = item.partition("=")
            if case_id not in cases or not request_id:
                raise ValueError(f"用例或请求编号无效：{item}")
            runs.append((case_id, request_id))

        groups = load_event_groups(
            DIRECTORY.parent / "logs" / "traces.jsonl",
            [request_id for _, request_id in runs],
        )

        reports = []
        for case_id, request_id in runs:
            report = check_case(cases[case_id], groups[request_id], args.k)
            report["failed_checks"] = [
                name for name, passed in report["checks"].items() if not passed
            ]
            reports.append(report)

        summary = summarize(reports)
        output = DIRECTORY / "batch_report.json"
        output.write_text(
            json.dumps(
                {"k": args.k, "summary": summary, "reports": reports},
                ensure_ascii=False,
                indent=2,
            ),
            encoding="utf-8",
        )
    except (OSError, ValueError) as error:
        parser.error(str(error))

    for report in reports:
        print(
            report["case_id"],
            report["automatic_status"],
            f'{report["elapsed_ms"]} ms',
            report["failed_checks"],
        )

    print(json.dumps(summary, ensure_ascii=False, indent=2))
    print("报告文件", output)
    return 1 if summary["automatic_failed"] else 0


if __name__ == "__main__":
    raise SystemExit(main())