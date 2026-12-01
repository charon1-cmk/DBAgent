"""Archive V0.9 source and reports before the database experiment."""

import argparse
import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile


ROOT = Path(__file__).resolve().parents[1]
REQUIRED_WINDOWS = (
    "rag_v09/retrieval.py", "graph_v06/rag_agent_v09.py", "api_v09/main.py",
    "rag_v09/results/holdout/comparison.json", "rag_v09/results/holdout/comparison.csv",
    "rag_v09/results/holdout/grounding_deepseek.json", "logs/traces_v09.jsonl",
)
DIRECTORIES = ("rag_v09", "rag_v05", "graph_v06", "api_v09", "api_v08", "tracing_v08")
EXTENSIONS = {".py", ".md", ".txt", ".json", ".csv"}


def snapshot(root, output, *, workspace_reference=False):
    missing = [name for name in REQUIRED_WINDOWS if not (root / name).is_file()]
    if missing and not workspace_reference:
        raise FileNotFoundError("缺少 Windows V0.9 验收文件 " + ", ".join(missing))
    if not (root / "rag_v09/retrieval.py").is_file():
        raise FileNotFoundError("找不到 V0.9 检索模块。")

    files = {
        path
        for name in DIRECTORIES
        for path in (root / name).rglob("*")
        if path.is_file() and path.suffix in EXTENSIONS
        and not any(part.startswith((".", "holdout-")) for part in path.relative_to(root).parts)
    }
    trace = root / "logs/traces_v09.jsonl"
    if trace.is_file():
        files.add(trace)

    output.parent.mkdir(parents=True, exist_ok=True)
    with output.open("xb") as stream:
        try:
            with ZipFile(stream, "w", compression=ZIP_DEFLATED) as archive:
                digests = {}
                for path in sorted(files):
                    relative = path.relative_to(root).as_posix()
                    data = path.read_bytes()
                    digests[relative] = hashlib.sha256(data).hexdigest()
                    archive.writestr(relative, data)
                for path in files:
                    relative = path.relative_to(root).as_posix()
                    if hashlib.sha256(path.read_bytes()).hexdigest() != digests[relative]:
                        raise RuntimeError(f"快照期间源文件发生变化：{relative}")
                manifest = {
                    "capture": "workspace_reference" if workspace_reference else "windows_project",
                    "captured_at_utc": datetime.now(timezone.utc).isoformat(),
                    "missing_windows_artifacts": missing,
                    "sha256": digests,
                }
                archive.writestr("snapshot_manifest.json", json.dumps(manifest, indent=2) + "\n")
        except BaseException:
            stream.close()
            output.unlink()
            raise

    print(f"V0.9 快照 {output}，共 {len(files)} 个文件")


def main():
    parser = argparse.ArgumentParser(description="备份 V0.9 代码与评测结果")
    parser.add_argument("--output", type=Path)
    parser.add_argument("--workspace-reference", action="store_true", help="保存现有工作区参考文件")
    args = parser.parse_args()
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
    output = args.output or ROOT / "snapshots" / f"dbagent_v09_{stamp}.zip"
    try:
        snapshot(ROOT, output, workspace_reference=args.workspace_reference)
    except (OSError, RuntimeError) as error:
        parser.exit(1, f"{error}\n")


if __name__ == "__main__":
    main()
