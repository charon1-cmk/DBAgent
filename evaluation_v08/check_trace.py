import argparse
import json
from pathlib import Path


DIRECTORY = Path(__file__).resolve().parent


def load_trace(path, request_id):
    events = []

    with path.open(encoding="utf-8-sig") as log_file:
        for line_number, line in enumerate(log_file, start=1):
            if not line.strip():
                continue

            try:
                event = json.loads(line)
            except json.JSONDecodeError as error:
                raise ValueError(
                    f"日志第 {line_number} 行不是有效 JSON。"
                ) from error

            if not isinstance(event, dict):
                raise ValueError(f"日志第 {line_number} 行应为 JSON 对象。")

            if event.get("request_id") == request_id:
                events.append(event)

    return events


def matches_call(event, expected):
    arguments = expected.get("arguments")
    if expected.get("tool") in {"add", "multiply"} and arguments is not None:
        swapped = {"a": arguments["b"], "b": arguments["a"]}
        if event.get("arguments") == swapped:
            expected = {**expected, "arguments": swapped}
    return all(event.get(key) == value for key, value in expected.items())


def check_case(case, events, k):
    tools = [event for event in events if event["event"] == "tool.finished"]
    successful = [event for event in tools if event.get("status") == "ok"]
    actual_names = {event["tool"] for event in tools}
    successful_names = {event["tool"] for event in successful}
    model_calls = sum(event["event"] == "model.finished" for event in events)

    agent_end = next(
        (event for event in events if event["event"] == "agent.finished"),
        None,
    )
    request_end = next(
        (event for event in events if event["event"] == "request.finished"),
        {},
    )

    expected_http_status = case.get("expected_http_status", 200)
    expected_agent_status = case.get("expected_agent_status", "completed")

    if expected_agent_status is None:
        agent_matches = agent_end is None
    else:
        agent_matches = (
            agent_end is not None
            and agent_end.get("status") == expected_agent_status
        )

    checks = {
        "request_completed": (
            events[0]["event"] == "request.started"
            and events[-1]["event"] == "request.finished"
            and request_end.get("http_status") == expected_http_status
            and agent_matches
        ),
        "required_tools_seen": set(case["required_tools"]) <= successful_names,
    }

    if "expected_model_calls" in case:
        checks["model_calls_matched"] = model_calls == case["expected_model_calls"]

    if "expected_tool_calls" in case:
        checks["tool_calls_matched"] = len(tools) == case["expected_tool_calls"]

    if "expected_events" in case:
        checks["expected_events_matched"] = all(
            any(matches_call(event, expected) for event in events)
            for expected in case["expected_events"]
        )

    if "allowed_tools" in case:
        checks["only_allowed_tools"] = actual_names <= set(case["allowed_tools"])

    matched_calls = {
        expected["tool"]: [
            event for event in successful if matches_call(event, expected)
        ]
        for expected in case.get("expected_calls", [])
    }

    if matched_calls:
        checks["expected_calls_matched"] = all(matched_calls.values())

    if "dependent_calls" in case:
        earlier, later = case["dependent_calls"]
        check_name = "sqlite_before_subtract"
        if (earlier, later) != ("query_by_dataset", "subtract"):
            check_name = f"{earlier}_before_{later}"
        checks[check_name] = any(
            first["round"] < second["round"]
            for first in matched_calls[earlier]
            for second in matched_calls[later]
        )

    retrieval_metrics = {}

    if "evidence" in case:
        retrieval = next(
            (event for event in tools if event["tool"] == "retrieve"),
            {},
        )
        rank = next(
            (
                hit["rank"]
                for hit in retrieval.get("retrieved", [])
                if matches_call(hit, case["evidence"])
            ),
            None,
        )
        hit_at_k = rank is not None and rank <= k
        checks["evidence_in_top_k"] = hit_at_k
        retrieval_metrics = {
            "retrieval_k": k,
            "evidence_rank": rank,
            "hit_at_k": int(hit_at_k),
            "reciprocal_rank_at_k": round(1 / rank, 4) if hit_at_k else 0,
        }

    return {
        "case_id": case["id"],
        "request_id": events[0]["request_id"],
        "automatic_status": "pass" if all(checks.values()) else "fail",
        "checks": checks,
        "tool_order": [event["tool"] for event in tools],
        **retrieval_metrics,
        "model_calls": model_calls,
        "tool_calls": len(tools),
        "elapsed_ms": request_end.get("duration_ms"),
        "manual_review": {
            "status": "pending",
            "criteria": case["manual_review"],
        },
    }


def main():
    parser = argparse.ArgumentParser(description="按 request_id 检查一条 DBAgent 调用链")
    parser.add_argument("--request-id", required=True)
    parser.add_argument("--case-id", default="joint-001")
    parser.add_argument("--k", type=int, choices=(1, 2), default=2)
    parser.add_argument(
        "--trace",
        type=Path,
        default=DIRECTORY.parent / "logs" / "traces.jsonl",
    )
    args = parser.parse_args()

    try:
        cases = json.loads((DIRECTORY / "cases.json").read_text(encoding="utf-8-sig"))
        case = next((item for item in cases if item["id"] == args.case_id), None)
        if case is None:
            parser.error(f"找不到测试用例 {args.case_id}。")

        events = load_trace(args.trace, args.request_id)
        if not events:
            parser.error(f"找不到 request_id {args.request_id} 对应的日志。")
    except (OSError, ValueError) as error:
        parser.error(str(error))

    report = check_case(case, events, args.k)
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0 if report["automatic_status"] == "pass" else 1


if __name__ == "__main__":
    raise SystemExit(main())