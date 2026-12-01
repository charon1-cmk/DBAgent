import argparse
import json
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from check_trace import DIRECTORY, check_case, load_trace


URL = "http://127.0.0.1:8001/chat"
RUNS_FILE = DIRECTORY / "recorded_runs.txt"
TRACE_FILE = DIRECTORY.parent / "logs" / "traces.jsonl"


def send_question(question):
    request = Request(
        URL,
        data=json.dumps({"question": question}, ensure_ascii=False).encode("utf-8"),
        headers={"Content-Type": "application/json; charset=utf-8"},
        method="POST",
    )
    try:
        response = urlopen(request, timeout=180)
    except HTTPError as error:
        response = error

    with response:
        request_id = response.headers.get("X-Request-ID")
        if not request_id:
            raise ValueError(f"HTTP {response.code} 的响应中没有 X-Request-ID。")
        return request_id


def save_runs(runs):
    temporary = RUNS_FILE.with_suffix(".txt.tmp")
    temporary.write_text(
        "".join(f"{case_id}={request_id}\n" for case_id, request_id in runs.items()),
        encoding="utf-8",
    )
    temporary.replace(RUNS_FILE)


def main():
    parser = argparse.ArgumentParser(description="在线运行指定用例并立即保存请求编号")
    parser.add_argument("case_ids", nargs="+")
    args = parser.parse_args()
    try:
        cases = {
            case["id"]: case
            for case in json.loads((DIRECTORY / "cases.json").read_text(encoding="utf-8-sig"))
        }
        ids = list(dict.fromkeys(args.case_ids))
        unknown = [case_id for case_id in ids if case_id not in cases]
        if unknown:
            raise ValueError(f"找不到用例：{', '.join(unknown)}")

        offline = [case_id for case_id in ids if cases[case_id].get("execution") == "offline"]
        if offline:
            raise ValueError(f"这些用例应使用离线测试脚本：{', '.join(offline)}")

        runs = {}
        if RUNS_FILE.exists():
            for line in RUNS_FILE.read_text(encoding="utf-8-sig").splitlines():
                if line.strip():
                    case_id, request_id = line.strip().split("=", 1)
                    runs[case_id] = request_id

        failures = 0
        for case_id in ids:
            case = cases[case_id]
            if case_id in runs:
                print(case_id, "回放已有请求", runs[case_id])
            else:
                runs[case_id] = send_question(case["question"])
                save_runs(runs)
                print(case_id, "已保存在线请求", runs[case_id])

            events = load_trace(TRACE_FILE, runs[case_id])
            if not events:
                raise ValueError(f"找不到请求 {runs[case_id]} 的本机日志。")
            report = check_case(case, events, k=2)
            print(json.dumps(report, ensure_ascii=False, indent=2))
            failures += report["automatic_status"] != "pass"
    except (OSError, ValueError, URLError) as error:
        parser.error(str(error))
    return int(failures > 0)


if __name__ == "__main__":
    raise SystemExit(main())
