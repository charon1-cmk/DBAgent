import json
from collections import Counter
from pathlib import Path


DIRECTORY = Path(__file__).resolve().parent
MODEL_CHECK = (
    '    if "expected_model_calls" in case:\n'
    '        checks["model_calls_matched"] = model_calls == case["expected_model_calls"]\n'
)
EDGE_CHECKS = (
    '\n    if "expected_tool_calls" in case:\n'
    '        checks["tool_calls_matched"] = len(tools) == case["expected_tool_calls"]\n'
    '\n    if "expected_events" in case:\n'
    '        checks["expected_events_matched"] = all(\n'
    '            any(matches_call(event, expected) for event in events)\n'
    '            for expected in case["expected_events"]\n'
    '        )\n'
)
RUNS_START = "        runs = {}\n"
OFFLINE_GUARD = (
    '        offline = [case_id for case_id in ids if cases[case_id].get("execution") == "offline"]\n'
    '        if offline:\n'
    '            raise ValueError(f"这些用例应使用离线测试脚本：{\', \'.join(offline)}")\n\n'
)


def update_once(source, old, new, filename):
    if new in source:
        return source
    if source.count(old) != 1:
        raise ValueError(f"找不到 {filename} 的唯一接入位置，请先核对当前版本。")
    return source.replace(old, new, 1)


def write_text(path, text):
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(text, encoding="utf-8")
    temporary.replace(path)


def main():
    checker = DIRECTORY / "check_trace.py"
    runner = DIRECTORY / "run_online.py"
    case_file = DIRECTORY / "cases.json"
    try:
        old_checker = checker.read_text(encoding="utf-8-sig")
        old_runner = runner.read_text(encoding="utf-8-sig")
        new_checker = update_once(old_checker, MODEL_CHECK, MODEL_CHECK + EDGE_CHECKS, checker.name)
        new_runner = update_once(old_runner, RUNS_START, OFFLINE_GUARD + RUNS_START, runner.name)
        compile(new_checker, str(checker), "exec")
        compile(new_runner, str(runner), "exec")

        cases = json.loads(case_file.read_text(encoding="utf-8-sig"))
        final_cases = json.loads((DIRECTORY / "final_cases.json").read_text(encoding="utf-8-sig"))
        ids = {case["id"] for case in cases}
        additions = [case for case in final_cases if case["id"] not in ids]

        if new_checker != old_checker:
            write_text(checker, new_checker)
        if new_runner != old_runner:
            write_text(runner, new_runner)
        if additions:
            cases.extend(additions)
            write_text(case_file, json.dumps(cases, ensure_ascii=False, indent=2) + "\n")
    except (OSError, ValueError, SyntaxError) as error:
        raise SystemExit(f"导入未完成：{error}") from error

    counts = Counter(case["category"] for case in cases)
    print("本次新增", len(additions))
    print("题集总数", len(cases))
    print("分类", dict(sorted(counts.items())))


if __name__ == "__main__":
    main()
