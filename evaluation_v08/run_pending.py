import argparse
import json
import subprocess
import sys
from pathlib import Path


DIRECTORY = Path(__file__).resolve().parent
CASE_FILE = DIRECTORY / "cases.json"
RUNS_FILE = DIRECTORY / "recorded_runs.txt"


def read_saved_runs():
    if not RUNS_FILE.exists():
        return {}

    runs = {}
    for line in RUNS_FILE.read_text(encoding="utf-8-sig").splitlines():
        if not line.strip():
            continue
        case_id, separator, request_id = line.strip().partition("=")
        if not separator or not case_id or not request_id:
            raise ValueError(f"无法识别请求记录：{line}")
        if case_id in runs:
            raise ValueError(f"请求记录中有重复的用例编号：{case_id}")
        runs[case_id] = request_id
    return runs


def pending_cases(cases, runs, category=None):
    return [
        case for case in cases
        if case.get("execution") != "offline"
        and case["id"] not in runs
        and (category is None or case["category"] == category)
    ]


def run_script(name, arguments):
    return subprocess.run(
        [sys.executable, str(DIRECTORY / name), *arguments],
        cwd=DIRECTORY.parent,
        check=False,
    ).returncode


def main():
    parser = argparse.ArgumentParser(description="分批运行尚无在线记录的用例")
    parser.add_argument("--limit", type=int, default=5)
    parser.add_argument("--category", choices=("rag", "sqlite", "multi_tool", "direct", "edge"))
    parser.add_argument("--plan", action="store_true", help="只查看本批计划")
    args = parser.parse_args()
    if args.limit < 1:
        parser.error("--limit 必须大于 0。")

    try:
        cases = json.loads(CASE_FILE.read_text(encoding="utf-8-sig"))
        ids = {case["id"] for case in cases}
        if len(ids) != len(cases):
            raise ValueError("题集里有重复的编号。")
        runs = read_saved_runs()
        if unknown := runs.keys() - ids:
            raise ValueError(f"请求记录含有题集里不存在的编号：{', '.join(sorted(unknown))}")

        total_pending = pending_cases(cases, runs)
        category_pending = pending_cases(cases, runs, args.category)
        selected = category_pending[:args.limit]
        print("全部待运行", len(total_pending))
        if args.category:
            print(args.category, "待运行", len(category_pending))
        print("本批用例", ", ".join(case["id"] for case in selected) or "无", flush=True)
        if args.plan:
            return 0

        for name in ("run_online.py", "run_batch.py"):
            if not (DIRECTORY / name).is_file():
                raise ValueError(f"缺少已有脚本 {name}。")

        online_status = 0
        if selected:
            online_status = run_script("run_online.py", [case["id"] for case in selected])

        # 重新读取磁盘，保留中途已写入的结果，包括自动检查失败的结果。
        runs = read_saved_runs()
        print("全部剩余待运行", len(pending_cases(cases, runs)), flush=True)
        if not runs:
            return online_status
        pairs = [f"{case_id}={request_id}" for case_id, request_id in runs.items()]
        return max(online_status, run_script("run_batch.py", pairs))
    except (OSError, ValueError) as error:
        parser.error(str(error))


if __name__ == "__main__":
    raise SystemExit(main())
