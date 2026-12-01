import json
from collections import defaultdict
from math import ceil
from statistics import mean, median

from check_trace import DIRECTORY, matches_call


def accuracy(correct, total):
    return {
        "correct": correct,
        "total": total,
        "rate": round(correct / total, 4) if total else None,
    }


def read_tool_events(request_ids):
    grouped = {request_id: [] for request_id in request_ids}
    observed = set()
    path = DIRECTORY.parent / "logs" / "traces.jsonl"
    with path.open(encoding="utf-8-sig") as stream:
        for line in stream:
            if line.strip():
                event = json.loads(line)
                request_id = event.get("request_id")
                if request_id in grouped:
                    observed.add(request_id)
                    if event.get("event") == "tool.finished":
                        grouped[request_id].append(event)
    missing = grouped.keys() - observed
    if missing:
        raise ValueError(f"找不到报告对应的追踪记录：{', '.join(sorted(missing))}")
    return grouped


def parameter_checks(case, tools):
    remaining = list(tools)
    for expected in case.get("expected_calls", []):
        arguments = expected.get("arguments", {})
        if expected["tool"] not in {"add", "subtract", "multiply"}:
            continue
        if arguments.keys() != {"a", "b"} or not all(type(v) is int for v in arguments.values()):
            continue

        target = {"tool": expected["tool"], "arguments": arguments}
        match = next((i for i, event in enumerate(remaining) if matches_call(event, target)), None)
        if match is not None:
            remaining.pop(match)
        yield expected["tool"], match is not None


def latency_summary(reports):
    times = sorted(
        report["elapsed_ms"] for report in reports
        if report["model_calls"] > 0 and report["elapsed_ms"] is not None
    )
    if not times:
        return {"requests": 0}
    return {
        "requests": len(times),
        "mean_ms": round(mean(times), 2),
        "p50_ms": round(median(times), 2),
        "p95_ms": times[ceil(0.95 * len(times)) - 1],
    }


def analyze(cases, batch, traces):
    reports = batch["reports"]
    categories = defaultdict(list)
    failures = []
    selection = []
    parameters = []
    review_pending = 0

    for report in reports:
        case = cases[report["case_id"]]
        categories[case["category"]].append(report["automatic_status"] == "pass")
        tools = traces[report["request_id"]]
        names = {event["tool"] for event in tools}
        required = set(case["required_tools"])
        allowed = set(case.get("allowed_tools", []))
        if report["model_calls"] > 0 and "allowed_tools" in case:
            selection.append(required <= names <= allowed)
        parameters.extend(matched for _, matched in parameter_checks(case, tools))

        review = report.get("manual_review", {})
        review_pending += bool(review.get("criteria")) and review.get("status") == "pending"
        if report["automatic_status"] != "pass":
            failures.append({
                "case_id": case["id"],
                "request_id": report["request_id"],
                "failed_checks": [key for key, passed in report["checks"].items() if not passed],
                "tool_order": report["tool_order"],
                "missing_tools": sorted(required - names),
                "extra_tools": sorted(names - allowed) if "allowed_tools" in case else None,
                "elapsed_ms": report["elapsed_ms"],
            })

    measured = {report["case_id"] for report in reports}
    pending = [
        case_id for case_id, case in cases.items()
        if case_id not in measured and case.get("execution") != "offline"
    ]
    source = batch["summary"]
    return {
        "defined_cases": len(cases),
        "service_requests": len(reports),
        "pending_service_case_ids": pending,
        "automatic_pass_rate": accuracy(sum(report["automatic_status"] == "pass" for report in reports), len(reports)),
        "tool_selection_accuracy": accuracy(sum(selection), len(selection)),
        "tool_parameter_accuracy": accuracy(sum(parameters), len(parameters)),
        "manual_review_pending": review_pending,
        "by_category": {name: accuracy(sum(outcomes), len(outcomes)) for name, outcomes in categories.items()},
        "retrieval": {
            "k": batch["k"],
            "cases": source["retrieval_cases"],
            "hit_rate": source.get("hit_rate_at_k"),
            "mrr": source.get("mrr_at_k"),
        },
        "latency_with_model": latency_summary(reports),
        "model_calls": source["model_calls"],
        "tool_calls": source["tool_calls"],
        "failures": failures,
    }


def main():
    try:
        cases = {
            case["id"]: case
            for case in json.loads((DIRECTORY / "cases.json").read_text(encoding="utf-8-sig"))
        }
        batch = json.loads((DIRECTORY / "batch_report.json").read_text(encoding="utf-8-sig"))
        traces = read_tool_events(report["request_id"] for report in batch["reports"])
        summary = analyze(cases, batch, traces)
        offline_file = DIRECTORY / "offline_boundary_report.json"
        if offline_file.exists():
            offline = json.loads(offline_file.read_text(encoding="utf-8-sig"))
            checks = offline["reports"]
            summary["offline"] = {
                "boundary_cases": accuracy(sum(r["automatic_status"] == "pass" for r in checks), len(checks)),
                "state_isolation": offline["state_isolation"]["status"],
            }
        output = DIRECTORY / "evaluation_summary.json"
        text = json.dumps(summary, ensure_ascii=False, indent=2)
        output.write_text(text + "\n", encoding="utf-8")
    except (OSError, ValueError, KeyError) as error:
        raise SystemExit(f"无法汇总评测：{error}") from error
    print(text)
    print("总结报告", output)


if __name__ == "__main__":
    main()
