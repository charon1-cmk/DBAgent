import argparse
import json
from datetime import datetime, timezone
from pathlib import Path
from urllib.request import Request, urlopen


DIRECTORY = Path(__file__).resolve().parent
BASELINE = DIRECTORY / "batch_report.json"
SEED = DIRECTORY / "review_seed.json"
SAMPLES = DIRECTORY / "review_samples.json"
REVIEWS = DIRECTORY / "manual_review_results.json"
CHAT_URL = "http://127.0.0.1:8001/chat"


def read_json(path, default=None):
    if default is not None and not path.exists():
        return default
    return json.loads(path.read_text(encoding="utf-8-sig"))


def write_json(path, value):
    temporary = path.with_suffix(".json.tmp")
    temporary.write_text(
        json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    temporary.replace(path)


def capture_sample(case, baseline_id):
    request = Request(
        CHAT_URL,
        data=json.dumps({"question": case["question"]}, ensure_ascii=False).encode("utf-8"),
        headers={"Content-Type": "application/json; charset=utf-8"},
        method="POST",
    )
    with urlopen(request, timeout=180) as response:
        payload = json.load(response)
        request_id = response.headers.get("X-Request-ID")

    if not request_id or request_id != payload.get("request_id"):
        raise ValueError("补采样响应的请求编号缺失或不一致。")
    if not isinstance(payload.get("answer"), str) or not payload["answer"].strip():
        raise ValueError(f"补采样请求 {request_id} 没有返回可复核的回答。")

    return {
        "case_id": case["id"],
        "request_id": request_id,
        "baseline_request_id": baseline_id,
        "origin": "review_resample",
        "answer": payload["answer"],
        "sources": payload.get("sources", []),
    }


def pick_sample(case, baseline_id, allow_capture):
    captured = read_json(SAMPLES, [])
    candidates = [
        sample for sample in read_json(SEED, []) + captured
        if sample["case_id"] == case["id"]
    ]
    baseline_sample = next(
        (sample for sample in candidates if sample["request_id"] == baseline_id), None
    )
    if baseline_sample is not None:
        return baseline_sample
    if candidates:
        return candidates[-1]
    if not allow_capture:
        raise ValueError("没有可复核的回答正文。如需补采一次，请显式传入 --capture。")
    sample = capture_sample(case, baseline_id)
    write_json(SAMPLES, captured + [sample])
    return sample


def read_judgment():
    choices = {"p": "pass", "f": "fail", "s": "pending", "": "pending"}
    while True:
        entered = input("[p] 通过 / [f] 未通过 / [s 或回车] 暂缓： ").strip().lower()
        if entered in choices:
            return choices[entered]
        print("请输入 p、f 或 s。")


def review(case, sample, baseline_id, criteria):
    print("题目", case["question"])
    print("本次复核的请求", sample["request_id"])
    print("是否为原始基线回答", "是" if sample["request_id"] == baseline_id else "否，这是补采样")
    print("\n回答正文\n" + sample["answer"] + "\n")
    judgments = []
    for number, criterion in enumerate(criteria, start=1):
        print(f"第 {number} 项  {criterion}")
        status = read_judgment()
        note = input("简要记录原由，回车可跳过： ").strip() if status == "fail" else ""
        judgments.append({"criterion": criterion, "status": status, "note": note})

    statuses = {item["status"] for item in judgments}
    status = "pending" if "pending" in statuses else ("fail" if "fail" in statuses else "pass")
    return {
        "case_id": case["id"],
        "request_id": sample["request_id"],
        "baseline_request_id": baseline_id,
        "sample_kind": "baseline" if sample["request_id"] == baseline_id else "resample",
        "reviewed_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "status": status,
        "judgments": judgments,
    }


def main():
    parser = argparse.ArgumentParser(description="逐项人工复核已保存的 DBAgent 回答")
    parser.add_argument("--case-id", required=True)
    parser.add_argument("--capture", action="store_true", help="本机无样本时允许发出一条新请求")
    args = parser.parse_args()

    try:
        cases = {case["id"]: case for case in read_json(DIRECTORY / "cases.json")}
        if args.case_id not in cases:
            raise ValueError(f"找不到用例 {args.case_id}。")
        case = cases[args.case_id]
        baseline = {
            item["case_id"]: item
            for item in read_json(BASELINE)["reports"]
            if item.get("manual_review", {}).get("criteria")
        }
        if args.case_id not in baseline:
            raise ValueError("该用例没有已保存且需要人工复核的服务评价。")
        base = baseline[args.case_id]
        baseline_id = base["request_id"]
        criteria = base["manual_review"]["criteria"]
        sample = pick_sample(case, baseline_id, args.capture)
        result = review(case, sample, baseline_id, criteria)

        results = read_json(REVIEWS, {})
        results[result["request_id"]] = result
        write_json(REVIEWS, results)
    except (OSError, ValueError, KeyError) as error:
        parser.error(str(error))

    baseline_reviewed = sum(
        results.get(item["request_id"], {}).get("status") in {"pass", "fail"}
        for item in baseline.values()
    )
    print("本次人工复核", result["status"])
    print(f"原始基线完整复核 {baseline_reviewed}/{len(baseline)}")
    print("人工复核记录", REVIEWS)


if __name__ == "__main__":
    main()
